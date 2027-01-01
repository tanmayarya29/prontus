"""`control` on Windows, which has no private Unix sockets: a named pipe, and a secret that only the owner's files hold.

Both ends prove they know the secret before a word is read, so neither another user's program nor a pipe set up in our
place is listened to. Only JSON travels; nothing is ever unpickled.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import secrets
import sys
import threading
from collections.abc import Callable
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener, answer_challenge, deliver_challenge
from pathlib import Path

LIMIT = 8192


def address(home: Path) -> str:
    mark = hashlib.sha256(f"{getpass.getuser()}|{home}".encode()).hexdigest()[:24]
    return rf"\\.\pipe\prontus-{mark}" if sys.platform == "win32" else str(home / "app.sock")


def _secret(home: Path, make: bool = False) -> bytes | None:
    path = home / "app.key"
    if make:
        home.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(secrets.token_bytes(32))
    try:
        return path.read_bytes() or None
    except OSError:
        return None


def call(home: Path, message: dict, timeout: float = 150) -> dict | None:
    """The app's answer, or None if it is not running."""
    key = _secret(home)
    if key is None:
        return None
    try:
        with Client(address(home), authkey=key) as conn:
            conn.send_bytes(json.dumps(message).encode())
            if not conn.poll(timeout):
                return {"ok": False, "message": "The app did not answer in time."}
            return json.loads(conn.recv_bytes(1 << 16))
    except (OSError, EOFError, ValueError, AuthenticationError):
        return None


class _Server:
    def __init__(self, listener: Listener) -> None:
        self.listener, self.closed = listener, False

    def close(self) -> None:
        self.closed = True
        self.listener.close()


def serve(home: Path, answer: Callable[[bytes], dict]) -> _Server:
    key = _secret(home, make=True)
    where = address(home)
    if sys.platform != "win32":
        Path(where).unlink(missing_ok=True)
    server = _Server(Listener(where))

    def one(conn) -> None:
        with conn:
            try:
                deliver_challenge(conn, key)
                answer_challenge(conn, key)
                if not conn.poll(5):
                    return
                conn.send_bytes(json.dumps(answer(conn.recv_bytes(LIMIT))).encode())
            except (OSError, EOFError, AuthenticationError):
                pass

    def loop() -> None:
        while not server.closed:
            try:
                conn = server.listener.accept()
            except (OSError, EOFError):
                if server.closed:
                    return
                continue
            threading.Thread(target=one, args=(conn,), daemon=True).start()

    threading.Thread(target=loop, daemon=True, name="control").start()
    return server
