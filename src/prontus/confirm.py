"""Ask the owner in a way that software driving the Mac cannot answer for them."""

from __future__ import annotations

import subprocess
import sys

from prontus.app import APP
from prontus.types import Step

_SCRIPT = """on run argv
  set theIcon to caution
  try
    set theIcon to (POSIX file (item 3 of argv)) as alias
  end try
  display dialog (item 1 of argv) with title (item 2 of argv) buttons {"Don't", "Do it"} default button 1 cancel button 1 ¬
    with icon theIcon giving up after 45
  if gave up of result then error number -128
end run"""


def dialog(reason: str, step: Step, name: str = "Prontus") -> bool:
    if sys.platform != "darwin":
        from prontus.pc import dialog as pc

        return pc.dialog(reason, step, name)
    question = f"{step.describe()}?\n\nI am asking because {reason}."
    try:
        return subprocess.run(["/usr/bin/osascript", "-e", _SCRIPT, question[:1200], name,
                               str(APP / "Contents/Resources/icon.icns")], capture_output=True,
                              timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
