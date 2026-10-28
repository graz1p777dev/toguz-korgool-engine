"""Bounded concurrent dataset regression, including worker teardown and JSONL QA.

Example: python tests/search_parallel_stress.py --engine build-search-v03/toguz.exe
  --model training/continuous/local/cycle-000004/candidate.json
  --report results/search-parallel-stress.json --work-dir work/parallel-stress
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "experiments"))
import reference as ref


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_dataset(path, games, seed, depth):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    by_game = {game: [] for game in range(games)}
    for row in rows:
        assert row["seed"] == seed and row["depth"] == depth, row
        assert row["game_id"] in by_game, row
        state = row["state"]
        position = ref.State(tuple(state["pits"]), tuple(state["scores"]), tuple(state["tuzes"]), state["side"])
        ref.validate(position)
        assert ref.terminal(position) is None, row
        assert isinstance(row["target"], int) and abs(row["target"]) <= 1000000, row
        assert row["game_status"] in ("terminal", "truncated"), row
        if row["game_status"] == "terminal":
            assert row["outcome"] in (-1, 0, 1), row
        else:
            assert row["outcome"] is None, row
        by_game[row["game_id"]].append(row)
    for game_rows in by_game.values():
        assert game_rows and [row["ply"] for row in game_rows] == list(range(len(game_rows)))
        assert len(game_rows) <= 500
        assert len({row["game_status"] for row in game_rows}) == 1
        assert ref.State(tuple(game_rows[0]["state"]["pits"]), tuple(game_rows[0]["state"]["scores"]), tuple(game_rows[0]["state"]["tuzes"]), game_rows[0]["state"]["side"]) == ref.initial()
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", action="append", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--games", type=int, default=32)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20575288)
    parser.add_argument("--workers", type=int, nargs="+", default=[2, 8, 16])
    args = parser.parse_args()
    assert 1 <= args.runs <= 1000 and args.games >= 1 and 1 <= args.depth <= 100
    assert all(1 <= count <= 64 for count in args.workers)
    work = Path(args.work_dir).resolve()
    work.mkdir(parents=True, exist_ok=True)
    model = Path(args.model).resolve()
    report_path = Path(args.report).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {"status": "running", "model": str(model), "model_sha256": digest(model), "runs": [], "engines": [], "arguments": vars(args)}
    started = time.perf_counter()
    expected = {}
    try:
        for engine_id, source in enumerate(args.engine):
            engine = Path(source).resolve()
            report["engines"].append({"path": str(engine), "sha256": digest(engine)})
            for tt in (True, False):
                for workers in args.workers:
                    for repeat in range(args.runs):
                        seed = args.seed + repeat
                        output = work / f"engine-{engine_id}-tt{int(tt)}-w{workers}-run{repeat}.jsonl"
                        command = [str(engine), "dataset", "--games", str(args.games), "--workers", str(workers), "--depth", str(args.depth), "--seed", str(seed), "--sample-every", "1", "--model", str(model), "--blend", "1", "--output", str(output)]
                        if not tt:
                            command.append("--no-tt")
                        run = subprocess.run(command, capture_output=True, text=True, timeout=120)
                        assert run.returncode == 0, {"command": command, "code": run.returncode, "stderr": run.stderr}
                        assert f"Saved {args.games} games" in run.stderr, run.stderr
                        row_count = validate_dataset(output, args.games, seed, args.depth)
                        checksum = digest(output)
                        key = (engine_id, tt, seed)
                        assert expected.setdefault(key, checksum) == checksum, "Dataset differs with worker count"
                        report["runs"].append({"engine": engine_id, "tt": tt, "workers": workers, "seed": seed, "games": args.games, "rows": row_count, "sha256": checksum, "exit_code": run.returncode})
            print(f"Validated {engine}: {2 * len(args.workers) * args.runs} process launches", flush=True)
        report["status"] = "passed"
    except BaseException as error:
        report["status"] = "failed"
        report["error"] = repr(error)
        raise
    finally:
        report["elapsed_seconds"] = time.perf_counter() - started
        report["summary"] = {"process_launches": len(report["runs"]), "games": sum(row["games"] for row in report["runs"]), "rows": sum(row["rows"] for row in report["runs"]), "worker_count_determinism": "checked per engine, TT mode and seed"}
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"]))


if __name__ == "__main__":
    main()
