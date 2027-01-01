"""The question before something that cannot be taken back. A native dialog; anything but a clear "Yes" is a no.

The title ends in an unseen mark, and the backends never touch a window that has it, so a model cannot answer for the owner.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

from prontus.pc import OWN
from prontus.types import Step

SECONDS = 45
_OKCANCEL, _WARNING, _SECOND_IS_DEFAULT, _TOPMOST, _FOREGROUND = 0x1, 0x30, 0x100, 0x40000, 0x10000
_IDOK = 1


def dialog(reason: str, step: Step, name: str = "Prontus") -> bool:
    return ask(f"{step.describe()}?\n\nI am asking because {reason}."[:1200], name)


def ask(question: str, name: str = "Prontus") -> bool:
    try:
        if sys.platform == "win32":
            return _windows(question, name + OWN)
        return _linux(question, name + OWN)
    except (OSError, subprocess.TimeoutExpired, AttributeError):
        return False


def _windows(question: str, name: str) -> bool:
    import ctypes

    # OK and Cancel, because Yes and No answer to the Y key, which somebody may be typing right then. Cancel is the default.
    flags = _OKCANCEL | _WARNING | _SECOND_IS_DEFAULT | _TOPMOST | _FOREGROUND
    text = f"{question}\n\nOK does it. Cancel stops it."
    # MessageBoxTimeoutW is not in the public headers but has been in user32 since XP; 32000 means nobody answered.
    return ctypes.windll.user32.MessageBoxTimeoutW(None, text, name, flags, 0, SECONDS * 1000) == _IDOK


def _linux(question: str, name: str) -> bool:
    if not shutil.which("zenity"):  # kdialog has no way to make "no" the default
        return _tk(question, name)
    cmd = [
        "zenity",
        "--question",
        f"--title={name}",
        f"--text={question}",
        "--no-markup",
        "--default-cancel",
        "--ok-label=Do it",
        "--cancel-label=Don't",
        f"--timeout={SECONDS}",
        "--width=420",
    ]
    return subprocess.run(cmd, capture_output=True, timeout=SECONDS + 5).returncode == 0


def _tk(question: str, name: str) -> bool:
    """In a process of its own, because Tk wants the main thread."""
    code = (
        "import sys,tkinter as tk,tkinter.messagebox as m;r=tk.Tk();r.title(sys.argv[1]);"
        "r.withdraw();r.attributes('-topmost',True);"
        f"r.after({SECONDS * 1000},lambda:sys.exit(1));"
        "sys.exit(0 if m.askyesno(sys.argv[1],sys.argv[2],default='no',icon='warning') else 1)"
    )
    command = [sys.executable, "-c", code, name, question]
    return subprocess.run(command, capture_output=True, timeout=SECONDS + 5).returncode == 0


def alert(text: str, name: str = "Prontus") -> None:
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBeep(0x40)
            ctypes.windll.user32.MessageBoxW(None, text, name, 0x40 | _TOPMOST | _FOREGROUND)
        elif shutil.which("zenity"):
            subprocess.run(["zenity", "--info", f"--title={name}", f"--text={text}", "--no-markup"], capture_output=True)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", name, text], capture_output=True)
        else:
            print(f"{name}: {text}")
    except OSError:
        pass
