"""The main window's answers on a PC. Only what differs from the Mac is written here.

`setup` also points the few Mac-only helpers at their PC twins. It is done from here, not inside those files, to keep
the change small.
"""

from __future__ import annotations

import os
import subprocess
import sys

from prontus import desk, models
from prontus.desk import Desk
from prontus.pc import autostart, secrets


def _open(what: str) -> None:
    """Only ever given our own folders, our settings file or a page we name ourselves."""
    try:
        if sys.platform == "win32":
            os.startfile(what)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", what], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        raise ValueError("I could not open that.") from e


def setup() -> None:
    desk._open = _open
    models.read_key, models.save_key, models.ask_key = secrets.read_key, secrets.save_key, secrets.ask_key


class PcDesk(Desk):
    def _ready(self) -> list[dict]:
        """No permissions to switch on here: only what has to be downloaded."""
        rows = {row["id"]: row for row in self._mac_ready()}
        model, ear = rows["model"], rows["voice"]
        model["why"] = model["why"].replace("this Mac", "this PC")
        ear["why"] = ear["why"].replace("this Mac", "this PC")
        return [model, ear]  # knowing your voice is not built for a PC yet

    def _mac_ready(self) -> list[dict]:
        return Desk._ready(self)

    # `pc` tells the shared page to leave out what only the Mac does, so no switch looks like it works when it does not.
    def do_state(self) -> dict:
        return {**super().do_state(), "pc": True}

    def do_models(self) -> dict:
        return {**super().do_models(), "live_models": []}

    def do_settings(self) -> dict:
        return {**super().do_settings(), "pc": True, "login": autostart.starts_at_login(),
                "live_options": {"provider": False, "model": False, "local_models": []}}

    def do_set(self, name: str, value: object) -> dict:
        if name == "login":
            autostart.start_at_login(value is True)
            return self.do_settings()
        return super().do_set(name, value)

    def do_permission(self, which: str) -> dict:
        return {}
