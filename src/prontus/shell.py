"""Run a terminal command for the owner. Off until they turn it on, and every command that can change something is shown first."""

from __future__ import annotations

import os
import re
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

SECONDS, MOST = 90, 4000
# Whole commands that only look, with nothing that could chain, redirect or substitute.
LOOKS = re.compile(r"pwd|date|uptime|whoami|sw_vers|df -h|ls(?: -[a-zA-Z]{1,6})?(?: [\w./~-]+)?|ollama list|brew list")
NEVER = re.compile(r"(?:^|[;&|(\s])(?:sudo|su|doas|pkexec|runas|gsudo)\b")


def run(command: str, stopped: Callable[[], bool]) -> tuple[bool, str]:
    """No typing into it, no terminal, a time limit, and the whole process group ends on Stop."""
    if sys.platform == "win32":
        return False, "Terminal commands are not on Windows yet."
    env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k)}
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")])
    shell = "/bin/zsh" if os.path.exists("/bin/zsh") else "/bin/sh"
    proc = subprocess.Popen([shell, "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, cwd=Path.home(), env=env, start_new_session=True)
    end, why, out, lost = time.monotonic() + SECONDS, "", bytearray(), 0
    os.set_blocking(proc.stdout.fileno(), False)
    while True:
        ready = select.select([proc.stdout], [], [], 0.1)[0]
        chunk = (proc.stdout.read(65536) or b"") if ready else b""
        # Keep both ends of a long output, and never more than that in memory.
        out += chunk
        if len(out) > 4 * MOST * 4:
            lost += len(out) - 4 * MOST * 4
            del out[MOST * 8: len(out) - MOST * 8]
        if ready and not chunk and proc.poll() is not None:
            break
        if not ready and proc.poll() is not None:
            break
        late = time.monotonic() > end
        why = "Stopped" if stopped() else f"Still running after {SECONDS} seconds, so I ended it" if late else ""
        if why:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            break
    proc.stdout.close()
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", bytes(out).decode("utf-8", "replace")).strip()
    if len(text) > MOST:
        text = f"{text[:MOST // 2]}\n[{len(text) - MOST + lost} more characters]\n{text[-MOST // 2:]}"
    if why:
        return False, f"{text}\n{why}".strip()
    return proc.returncode == 0, text or ("Done." if proc.returncode == 0 else f"It ended with code {proc.returncode}.")
