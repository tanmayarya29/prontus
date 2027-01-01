from __future__ import annotations

import sys

from prontus.backends.base import Backend


def make() -> Backend:
    if sys.platform == "darwin":
        from prontus.backends.mac import MacBackend

        return MacBackend()
    if sys.platform == "win32":
        from prontus.backends.windows import WindowsBackend

        return WindowsBackend()
    if sys.platform.startswith("linux"):
        from prontus.backends.linux import LinuxBackend

        return LinuxBackend()
    raise SystemExit("Prontus controls macOS, Windows and Linux. On this system you can run: prontus bench, or the tests.")
