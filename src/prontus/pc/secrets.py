"""Where keys for online models are kept on a PC. Windows seals them to the signed-in user (DPAPI). Linux uses the desktop's
keyring (secret-tool); without one they go in a file only the owner can read. Never on a command line.
"""

from __future__ import annotations

import getpass
import shutil
import subprocess
import sys
from pathlib import Path

from prontus import config


def _file(name: str) -> Path:
    if not name.replace("-", "").isalnum():
        raise ValueError("That is not a name for a key")
    return Path(config.HOME) / "keys" / name


def _dpapi(data: bytes, seal: bool) -> bytes | None:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    buffer = ctypes.create_string_buffer(data, len(data))
    given, got = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    call = ctypes.windll.crypt32.CryptProtectData if seal else ctypes.windll.crypt32.CryptUnprotectData
    if not call(ctypes.byref(given), None, None, None, None, 0x1, ctypes.byref(got)):
        return None
    try:
        return ctypes.string_at(got.data, got.size)
    finally:
        ctypes.windll.kernel32.LocalFree(got.data)


def save_key(name: str, key: str) -> bool:
    try:
        if sys.platform == "win32":
            sealed = _dpapi(key.encode(), True)
            if sealed is None:
                return False
        elif shutil.which("secret-tool"):
            done = subprocess.run(
                ["secret-tool", "store", "--label", f"Prontus {name}", "service", "prontus", "name", name],
                input=key.encode(),
                capture_output=True,
                timeout=60,
            )
            if done.returncode == 0:
                _file(name).unlink(missing_ok=True)
                return True
            sealed = key.encode()
        else:
            sealed = key.encode()
        path = _file(name)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.touch(mode=0o600)
        path.write_bytes(sealed)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def read_key(name: str) -> str | None:
    try:
        if sys.platform != "win32" and shutil.which("secret-tool"):
            done = subprocess.run(["secret-tool", "lookup", "service", "prontus", "name", name], capture_output=True, timeout=30)
            if done.returncode == 0 and done.stdout.strip():
                return done.stdout.decode().strip()
        data = _file(name).read_bytes()
        if sys.platform == "win32":
            data = _dpapi(data, False)
        return data.decode().strip() or None if data else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def ask_key(name: str) -> bool:
    key = getpass.getpass("Key: ").strip()
    return bool(key) and save_key(name, key)
