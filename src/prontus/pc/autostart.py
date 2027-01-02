"""Start with the computer: a Run entry on Windows, an autostart file on Linux. Only for this user, and easy to take back."""

from __future__ import annotations

import os
import sys
from pathlib import Path

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> list[str]:
    if app := os.environ.get("PRONTUS_APP_EXE"):  # started by the native Windows app, so that is what starts again
        return [app]
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")  # no console window
    return [str(quiet if quiet.exists() else python), "-m", "prontus", "up"]


def _desktop_file() -> Path:
    return Path.home() / ".config/autostart/prontus.desktop"


def starts_at_login() -> bool:
    if sys.platform != "win32":
        return _desktop_file().exists()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            winreg.QueryValueEx(key, "Prontus")
        return True
    except OSError:
        return False


def start_at_login(on: bool) -> None:
    if sys.platform == "win32":
        import subprocess
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, "Prontus", 0, winreg.REG_SZ, subprocess.list2cmdline(command()))
            else:
                try:
                    winreg.DeleteValue(key, "Prontus")
                except FileNotFoundError:
                    pass
        return
    path = _desktop_file()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    run = " ".join('"' + part.replace("\\", "\\\\").replace('"', '\\"') + '"' for part in command())
    path.write_text(f"[Desktop Entry]\nType=Application\nName=Prontus\nExec={run}\nTerminal=false\n", encoding="utf-8")
