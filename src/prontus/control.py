"""How `prontus ask`, `show` and `stop` reach the running app: a socket only this macOS user can open.

Whatever comes in counts as written by a program, not by the owner, because a script could be behind it. Sending requests this
way is off until the owner allows it, since it lends the app's permissions to every program they run.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path

LIMIT = 8192


def path(home: Path) -> Path:
    return home / "app.sock"


def call(home: Path, message: dict, timeout: float = 150) -> dict | None:
    """The app's answer, or None if it is not running."""
    if sys.platform == "win32":
        from prontus.pc import pipe

        return pipe.call(home, message, timeout)
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        try:
            s.connect(str(path(home)))
        except OSError:
            return None
        try:
            s.sendall(json.dumps(message).encode() + b"\n")
            answer = s.makefile("rb").readline(1 << 16)
        except OSError:
            return {"ok": False, "message": "The app did not answer in time."}
    try:
        return json.loads(answer)
    except ValueError:
        return {"ok": False, "message": "The app closed before it answered."}


def _answer(line: bytes, handle: Callable[[dict], dict]) -> dict:
    try:
        message = json.loads(line) if len(line) <= LIMIT else None
        return handle(message) if isinstance(message, dict) else {"ok": False, "message": "Bad request."}
    except (ValueError, OSError):
        return {"ok": False, "message": "Bad request."}
    except Exception as e:  # one bad request must not close the door for the next
        return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def serve(home: Path, handle: Callable[[dict], dict]):
    if sys.platform == "win32":
        from prontus.pc import pipe

        return pipe.serve(home, lambda line: _answer(line, handle))
    home.mkdir(parents=True, exist_ok=True)
    where = path(home)
    where.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    before = os.umask(0o177)
    try:
        server.bind(str(where))
    finally:
        os.umask(before)
    server.listen(8)

    def one(client: socket.socket) -> None:
        with client:
            client.settimeout(5)
            try:
                answer = _answer(client.makefile("rb").readline(LIMIT + 1), handle)
            except OSError:
                answer = {"ok": False, "message": "Bad request."}
            try:
                client.sendall(json.dumps(answer).encode() + b"\n")
            except OSError:
                pass

    def loop() -> None:
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(client,), daemon=True).start()

    threading.Thread(target=loop, daemon=True, name="control").start()
    return server
