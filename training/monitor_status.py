"""Read-only status snapshot for a continuous local training run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN_DIR = ROOT / "training" / "continuous" / "local"
LOG_BY_STAGE = {
    0: ("generation", "generate.log"),
    1: ("training", "train.log"),
    2: ("checks", "checks.log"),
    3: ("arena", "arena.log"),
    4: ("decision", None),
    5: ("archive", None),
    6: ("commit", None),
}
MAX_OUTPUT_CHARS = 4000


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def sha256(path: Path):
    try:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def process_snapshot(script_path: Path):
    """Find Python processes running this driver; use CIM to avoid broad tasklist matches."""
    if os.name != "nt":
        return {"query": "unsupported_non_windows", "matches": []}

    # The current runner uses a relative script argument. Accept that exact path form
    # as well as an absolute path, while still querying only Python processes.
    full = str(script_path).replace("'", "''")
    rel = "training\\continuous.py"
    ps = (
        "$target = '" + full + "'; "
        "$relative = '" + rel + "'; "
        "$items = Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -and "
        "( $_.CommandLine.IndexOf($target, [StringComparison]::OrdinalIgnoreCase) -ge 0 -or "
        "$_.CommandLine -match '(?i)(^|\\s|[\\\\/])training[\\\\/]continuous\\.py(\\s|$)' ) } | "
        "Select-Object @{n='pid';e={$_.ProcessId}}, name, "
        "@{n='command';e={$_.CommandLine.Substring(0, [Math]::Min(500, $_.CommandLine.Length))}}; "
        "ConvertTo-Json -Compress -Depth 3 $items"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, timeout=8, check=False,
        )
        if result.returncode != 0:
            return {"query": "error", "matches": [], "error": result.stderr.strip()[:300]}
        raw = result.stdout.strip()
        matches = json.loads(raw) if raw else []
        if isinstance(matches, dict):
            matches = [matches]
        return {"query": "powershell_cim", "matches": matches}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        return {"query": "error", "matches": [], "error": str(error)[:300]}


def tail_log(path: Path):
    if not path or not path.is_file():
        return None
    try:
        stat = path.stat()
        # Seek from the end so a large or growing log is never loaded in full.
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end = stream.tell()
            stream.seek(max(0, end - 12000), os.SEEK_SET)
            data = stream.read().decode("utf-8", errors="replace")
        lines = data.splitlines()[-10:]
        return {"path": str(path), "mtime": __import__("datetime").datetime.fromtimestamp(
                    stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                "last_lines": lines}
    except OSError as error:
        return {"path": str(path), "error": str(error)[:200]}


def latest_archive(run_dir: Path):
    archive_root = run_dir / "archives"
    try:
        manifests = sorted(archive_root.glob("cycle-*/manifest.json"), reverse=True)
    except OSError:
        manifests = []
    for manifest in manifests:
        value = read_json(manifest)
        if value is not None:
            return {"path": str(manifest), "manifest": value}
    return None


def build_status(run_dir: Path):
    run_dir = run_dir.resolve()
    state_path = run_dir / "state.json"
    state = read_json(state_path) or {}
    active = state.get("active") if isinstance(state.get("active"), dict) else None
    active_cycle = active.get("cycle") if active else None
    stage_num = active.get("stage", 0) if active else None

    phase_log = None
    if active:
        phase_name, log_name = LOG_BY_STAGE.get(stage_num, ("unknown", None))
        # stage records the last finished phase, so the current phase is stage + 1.
        phase_name, log_name = LOG_BY_STAGE.get(stage_num, ("unknown", None))
        if stage_num in (0, 1, 2, 3):
            phase_log = tail_log(run_dir / f"cycle-{active_cycle:06d}" / log_name)
        else:
            phase_log = {"phase": phase_name, "path": None, "last_lines": []}

    incumbent_path = Path(state["incumbent"]) if state.get("incumbent") else None
    incumbent_hash = state.get("incumbent_sha256")
    if incumbent_path and not incumbent_hash:
        incumbent_hash = sha256(incumbent_path)

    completed = state.get("completed", 0)
    decision_path = run_dir / f"cycle-{completed:06d}" / "decision.json" if completed else None
    decision = read_json(decision_path) if decision_path else None
    free = shutil.disk_usage(run_dir if run_dir.exists() else run_dir.parent).free
    return {
        "completed_cycles": completed,
        "active_cycle": active_cycle,
        "active_stage": stage_num,
        "active_phase": LOG_BY_STAGE.get(stage_num, ("unknown", None))[0] if active else None,
        "incumbent": {"path": str(incumbent_path) if incumbent_path else None,
                      "sha256": incumbent_hash},
        "stop_exists": (run_dir / "STOP").exists(),
        "current_phase_log": phase_log,
        "latest_completed_decision": {"path": str(decision_path), "decision": decision}
            if decision is not None else None,
        "latest_archive": latest_archive(run_dir),
        "processes": process_snapshot(ROOT / "training" / "continuous.py"),
        "disk_free_bytes": free,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    args = parser.parse_args()
    try:
        output = json.dumps(build_status(args.run_dir), ensure_ascii=False, separators=(",", ":"))
        if len(output) > MAX_OUTPUT_CHARS:
            # Preserve the required summary while bounding diagnostic log content.
            status = json.loads(output)
            log = status.get("current_phase_log")
            if log and log.get("last_lines"):
                log["last_lines"] = [line[:350] for line in log["last_lines"]]
            output = json.dumps(status, ensure_ascii=False, separators=(",", ":"))
        print(output[:MAX_OUTPUT_CHARS])
    except Exception as error:
        print(json.dumps({"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
