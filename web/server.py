#!/usr/bin/env python3
"""Loopback-only browser API for the Toguz Korgool engine."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import mimetypes
from pathlib import Path
import subprocess
import sys
from threading import Lock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "research" / "experiments"))
import reference  # independent, literal-sowing rules oracle

ENGINE_LOCK = Lock()
ENGINE: subprocess.Popen[str] | None = None
STATIC = {"/": "index.html", "/index.html": "index.html",
          "/style.css": "style.css", "/app.js": "app.js"}


class APIError(Exception):
    pass


def integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def state_from_json(value: object) -> reference.State:
    if not isinstance(value, dict):
        raise APIError("state must be an object")
    pits, scores, tuzes, side = (value.get(k) for k in ("pits", "scores", "tuzes", "side"))
    if not isinstance(pits, list) or len(pits) != 18 or not all(integer(x) and x >= 0 for x in pits):
        raise APIError("pits must contain 18 nonnegative integers")
    if not isinstance(scores, list) or len(scores) != 2 or not all(integer(x) and x >= 0 for x in scores):
        raise APIError("scores must contain two nonnegative integers")
    if not isinstance(tuzes, list) or len(tuzes) != 2 or not all(integer(x) and -1 <= x <= 7 for x in tuzes):
        raise APIError("tuzes must contain two indexes from -1 through 7")
    if not integer(side) or side not in (0, 1):
        raise APIError("side must be 0 or 1")
    if sum(pits) + sum(scores) != 162:
        raise APIError("pits and scores must account for exactly 162 stones")
    if tuzes[0] >= 0 and tuzes[0] == tuzes[1]:
        raise APIError("the two tuzes cannot occupy the same pit index")
    for owner, local_index in enumerate(tuzes):
        if local_index >= 0 and pits[(1 - owner) * 9 + local_index] != 0:
            raise APIError("a tuz pit must be empty")
    s = reference.State(tuple(pits), tuple(scores), tuple(tuzes), side)
    try:
        reference.validate(s)
    except (AssertionError, TypeError) as e:
        raise APIError("invalid position: " + str(e)) from e
    return s


def public_position(s: reference.State) -> dict:
    outcome = reference.terminal(s)
    legal = [] if outcome is not None else list(reference.legal(s))
    display_scores = list(s.scores)
    # If play ends because the player to move has no legal pit, sweep their row.
    if outcome is not None and s.scores[0] < 82 and s.scores[1] < 82 and not reference.legal(s):
        display_scores[0] += sum(s.pits[:9])
        display_scores[1] += sum(s.pits[9:])
    return {"state": asdict(s), "legal": legal,
            "terminal": outcome, "display_scores": display_scores}


def engine_analyze(s: reference.State, time_ms: int) -> dict:
    global ENGINE
    with ENGINE_LOCK:
        if ENGINE is None or ENGINE.poll() is not None:
            ENGINE = subprocess.Popen(
                [str(ROOT / "bin" / "toguz.exe"), "serve", "--model",
                 str(ROOT / "models" / "value-v1.json"), "--blend", "1",
                 "--depth", "30"], cwd=ROOT, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="utf-8", bufsize=1)
        assert ENGINE.stdin is not None and ENGINE.stdout is not None
        ENGINE.stdin.write(json.dumps({"state": asdict(s), "time_ms": time_ms}, separators=(",", ":")) + "\n")
        ENGINE.stdin.flush()
        line = ENGINE.stdout.readline()
        if not line:
            raise APIError("analysis engine stopped unexpectedly")
        result = json.loads(line)
        if not isinstance(result, dict) or "error" in result:
            raise APIError("analysis failed: " + str(result.get("error", "invalid engine response")))
        return result


class Handler(BaseHTTPRequestHandler):
    server_version = "ToguzLocal/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print("[web] " + (fmt % args), file=sys.stderr)

    def _local_host(self, host: str) -> bool:
        hostname = host.rsplit(":", 1)[0].strip("[]").lower()
        return hostname in ("127.0.0.1", "localhost", "[::1]")

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        raw_length = self.headers.get("Content-Length", "")
        if not raw_length.isdigit() or int(raw_length) > 65536:
            raise APIError("request body must be at most 64 KB")
        if self.headers.get_content_type() != "application/json":
            raise APIError("Content-Type must be application/json")
        try:
            payload = json.loads(self.rfile.read(int(raw_length)).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise APIError("invalid JSON body") from e
        if not isinstance(payload, dict):
            raise APIError("request body must be an object")
        return payload

    def _post_allowed(self) -> bool:
        host = self.headers.get("Host", "")
        if not self._local_host(host):
            self._json(403, {"error": "local requests only"})
            return False
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme not in ("http", "https") or parsed.netloc.lower() != host.lower() or not self._local_host(parsed.netloc):
                self._json(403, {"error": "same-origin requests only"})
                return False
        return True

    def do_GET(self) -> None:
        if not self._local_host(self.headers.get("Host", "")):
            self._json(403, {"error": "local requests only"})
            return
        path = urlsplit(self.path).path
        if path == "/api/new":
            self._json(200, public_position(reference.initial()))
            return
        name = STATIC.get(path)
        if name is None:
            self._json(404, {"error": "not found"})
            return
        data = (WEB / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if not self._post_allowed():
            return
        path = urlsplit(self.path).path
        try:
            payload = self._body()
            s = state_from_json(payload.get("state"))
            if path == "/api/validate":
                result = public_position(s)
            elif path == "/api/move":
                if reference.terminal(s) is not None:
                    raise APIError("cannot move from a terminal position")
                move = payload.get("move")
                if not integer(move) or move not in reference.legal(s):
                    raise APIError("move must be a legal global pit index")
                result = public_position(reference.move(s, move))
            elif path == "/api/analyze":
                if reference.terminal(s) is not None:
                    raise APIError("cannot analyze a terminal position")
                time_ms = payload.get("time_ms", 1000)
                if not integer(time_ms) or not 1 <= time_ms <= 10000:
                    raise APIError("time_ms must be an integer from 1 through 10000")
                analysis = engine_analyze(s, time_ms)
                best = analysis.get("global_move")
                if not integer(best) or best not in reference.legal(s):
                    raise APIError("engine returned an invalid move")
                result = {"analysis": analysis, "position": public_position(reference.move(s, best))}
            else:
                self._json(404, {"error": "not found"})
                return
            self._json(200, result)
        except APIError as e:
            self._json(400, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            print("[web] request failed: " + repr(e), file=sys.stderr)
            self._json(500, {"error": "internal server error"})


class LocalHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", choices=("127.0.0.1",))
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--open", action="store_true", help="open the game in the default browser")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be from 1 through 65535")
    with LocalHTTPServer((args.host, args.port), Handler) as server:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"Toguz Korgool browser game: {url}\nPress Ctrl+C to stop.", flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        try:
            server.serve_forever()
        finally:
            if ENGINE is not None and ENGINE.poll() is None:
                ENGINE.terminate()
                try:
                    ENGINE.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    ENGINE.kill()


if __name__ == "__main__":
    main()
