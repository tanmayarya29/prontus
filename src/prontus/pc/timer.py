"""`python -m prontus.pc.timer <when>`: wait until then, then say so. It checks the clock, so sleeping does not make it late."""

from __future__ import annotations

import sys
import time


def main() -> int:
    end = int(sys.argv[1])
    while time.time() < end:
        time.sleep(min(1.0, max(0.0, end - time.time())))
    from prontus.pc import dialog

    dialog.alert("Time is up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
