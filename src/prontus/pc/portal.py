"""Keys on Wayland, through the desktop's RemoteDesktop portal. The desktop asks the owner the first time; we keep its
token so that it does not ask again. Wayland gives no way to click at a place without also sharing the screen, so clicks
there go through accessibility only.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from jeepney import DBusAddress, MatchRule, message_bus, new_method_call
from jeepney.io.blocking import open_dbus_connection

from prontus import config
from prontus.backends.base import ActionFailed
from prontus.pc.keynames import SYMS, keysym

_DESKTOP = DBusAddress(
    "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Desktop", "org.freedesktop.portal.RemoteDesktop"
)


class Portal:
    def __init__(self) -> None:
        self._connection = self._session = None

    def _request(self, method: str, signature: str, body: tuple, options: dict, seconds: float = 90) -> dict:
        """Portal calls answer later, with a signal on a path we can work out beforehand."""
        token = f"prontus{secrets.token_hex(4)}"
        sender = self._connection.unique_name.lstrip(":").replace(".", "_")
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request", member="Response", path=path)
        self._connection.send_and_get_reply(message_bus.AddMatch(rule))
        with self._connection.filter(rule) as queue:
            call = new_method_call(_DESKTOP, method, signature, (*body, {**options, "handle_token": ("s", token)}))
            self._connection.send_and_get_reply(call)
            code, results = self._connection.recv_until_filtered(queue, timeout=seconds).body
        if code != 0:
            raise ActionFailed("You did not allow Prontus to type, so I cannot. Ask again and choose Share")
        return results

    def _open(self) -> None:
        if self._session:
            return
        saved = Path(config.HOME) / "wayland.token"
        try:
            self._connection = open_dbus_connection(bus="SESSION")
            results = self._request(
                "CreateSession", "a{sv}", (), {"session_handle_token": ("s", f"prontus{secrets.token_hex(4)}")}
            )
            session = results["session_handle"][1]
            options = {"types": ("u", 1), "persist_mode": ("u", 2)}  # keyboard only, remembered until taken back
            if saved.exists():
                options["restore_token"] = ("s", saved.read_text(encoding="utf-8").strip())
            self._request("SelectDevices", "oa{sv}", (session,), options)
            started = self._request("Start", "osa{sv}", (session, ""), {})
        except (KeyError, OSError, TimeoutError) as e:
            raise ActionFailed("This Wayland desktop does not let apps type. An X11 session works") from e
        if "restore_token" in started:
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_text(started["restore_token"][1], encoding="utf-8")
            saved.chmod(0o600)
        self._session = session

    def _key(self, sym: int, down: bool) -> None:
        self._connection.send_and_get_reply(
            new_method_call(_DESKTOP, "NotifyKeyboardKeysym", "oa{sv}iu", (self._session, {}, sym, 1 if down else 0))
        )

    def keys(self, mods: list[str], last: str) -> None:
        self._open()
        held = [SYMS[m] for m in mods]
        sym = SYMS.get(last) or keysym(last)
        for k in held:
            self._key(k, True)
        self._key(sym, True)
        self._key(sym, False)
        for k in reversed(held):
            self._key(k, False)

    def letters(self, text: str) -> None:
        self._open()
        for ch in text:
            self._key(keysym(ch), True)
            self._key(keysym(ch), False)
