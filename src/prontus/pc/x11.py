"""Input on X11, through the XTest extension: what a keyboard and a mouse would send."""

from __future__ import annotations

import threading
import time

from Xlib import X, display
from Xlib.ext import xtest

from prontus.backends.base import ActionFailed
from prontus.pc.keynames import SYMS, keysym

class X11:
    def __init__(self) -> None:
        try:
            self.d = display.Display()
        except Exception as e:
            raise ActionFailed("I cannot reach the X display") from e
        self.root = self.d.screen().root
        self.lock = threading.RLock()
        self.acted_at = 0.0  # when we last sent input, so that it is not taken for the owner's

    # ---- looking

    def _property(self, window, name: str):
        found = window.get_full_property(self.d.intern_atom(name), X.AnyPropertyType)
        return found.value if found else None

    def active(self) -> tuple[int, int, str]:
        """The window in front: its number, its process and its title."""
        with self.lock:
            value = self._property(self.root, "_NET_ACTIVE_WINDOW")
            if value is None or not len(value) or not value[0]:
                return 0, 0, ""
            window = self.d.create_resource_object("window", value[0])
            pid = self._property(window, "_NET_WM_PID")
            title = self._property(window, "_NET_WM_NAME") or window.get_wm_name() or ""
            title = title.decode("utf-8", "replace") if isinstance(title, bytes) else str(title)
            return int(value[0]), int(pid[0]) if pid is not None and len(pid) else 0, " ".join(title.split())[:300]

    def screen(self) -> tuple[float, float]:
        s = self.d.screen()
        return float(s.width_in_pixels), float(s.height_in_pixels)

    # ---- acting

    def _code(self, sym: int) -> tuple[int, bool]:
        """The key that makes this symbol, and whether Shift must be held for it."""
        for code, index in self.d.keysym_to_keycodes(sym):
            if index in (0, 1):
                return code, index == 1
        return 0, False

    def _fake(self, kind: int, detail: int = 0, **where) -> None:
        self.acted_at = time.monotonic()
        xtest.fake_input(self.d, kind, detail, **where)

    def keys(self, mods: list[str], last: str) -> None:
        with self.lock:
            sym = SYMS.get(last) or keysym(last)
            code, shift = self._code(sym)
            if not code:
                if mods:
                    raise ActionFailed(f"This keyboard has no key {last!r}")
                self.letters(last)
                return
            held = [self._code(SYMS[m])[0] for m in ([*mods, "shift"] if shift and "shift" not in mods else mods)]
            for k in held:
                self._fake(X.KeyPress, k)
            self._fake(X.KeyPress, code)
            self._fake(X.KeyRelease, code)
            for k in reversed(held):
                self._fake(X.KeyRelease, k)
            self.d.sync()

    def letters(self, text: str) -> None:
        """Any letter in any script: a key nobody uses is given that letter for a moment."""
        with self.lock:
            low, high = self.d.display.info.min_keycode, self.d.display.info.max_keycode
            mapping = self.d.get_keyboard_mapping(low, high - low + 1)
            spare = next((low + i for i in range(len(mapping) - 1, -1, -1) if not any(mapping[i])), 0)
            used = False
            try:
                for ch in text:
                    sym = keysym(ch)
                    code, shift = self._code(sym)
                    if not code:
                        if not spare:
                            raise ActionFailed(f"I cannot type {ch!r} on this keyboard")
                        self.d.change_keyboard_mapping(spare, [(sym,) * len(mapping[0])])
                        self.d.sync()
                        time.sleep(0.01)  # apps read the new keyboard before the key arrives
                        code, shift, used = spare, False, True
                    held = self._code(SYMS["shift"])[0] if shift else 0
                    if held:
                        self._fake(X.KeyPress, held)
                    self._fake(X.KeyPress, code)
                    self._fake(X.KeyRelease, code)
                    if held:
                        self._fake(X.KeyRelease, held)
                    self.d.sync()
            finally:
                if used:
                    time.sleep(0.05)
                    self.d.change_keyboard_mapping(spare, [(0,) * len(mapping[0])])
                    self.d.sync()

    def move(self, x: float, y: float) -> None:
        with self.lock:
            self._fake(X.MotionNotify, x=int(x), y=int(y))
            self.d.sync()

    def button(self, number: int, down: bool) -> None:
        with self.lock:
            self._fake(X.ButtonPress if down else X.ButtonRelease, number)
            self.d.sync()

