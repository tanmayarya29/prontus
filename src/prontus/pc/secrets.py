"""Where keys for online models are kept on a PC. Windows seals them to the signed-in user (DPAPI). Linux uses the desktop's
keyring (secret-tool). Never in a plain file and never on a command line.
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
    """Never as plain text: on Linux without a keyring this says no, and the key can be given in the environment."""
    try:
        path = _file(name)
        if sys.platform == "win32":
            sealed = _dpapi(key.encode(), True)
            if sealed is None:
                return False
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(sealed)
            return True
        if not shutil.which("secret-tool"):
            return False
        done = subprocess.run(
            ["secret-tool", "store", "--label", f"Prontus {name}", "service", "prontus", "name", name],
            input=key.encode(),
            capture_output=True,
            timeout=60,
        )
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def read_key(name: str) -> str | None:
    try:
        path = _file(name)
        if sys.platform == "win32":
            data = _dpapi(path.read_bytes(), False)
            return data.decode().strip() or None if data else None
        if not shutil.which("secret-tool"):
            return None
        done = subprocess.run(["secret-tool", "lookup", "service", "prontus", "name", name], capture_output=True, timeout=30)
        return done.stdout.decode().strip() or None if done.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def ask_key(name: str) -> bool:
    key = getpass.getpass("Key: ").strip()
    return bool(key) and save_key(name, key)
