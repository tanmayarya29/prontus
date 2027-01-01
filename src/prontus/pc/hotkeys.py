"""The owner's own keys and mouse, so they can always take over: the shortcuts, Esc twice, and grabbing the mouse.

It listens and never blocks or records input. Our own input is told apart: Windows marks it, and on X11 the backend notes
when it last acted. Wayland lets no app listen, so there the Stop button is the way.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable

from prontus.pc.keys import split

_MOD_VKS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10}
_VKS = {
    "space": 0x20,
    ".": 0xBE,
    ",": 0xBC,
    "escape": 0x1B,
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}
_SYMS = {
    "space": 0x20,
    ".": 0x2E,
    ",": 0x2C,
    **{c: ord(c) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{n}": 0xFFBD + n for n in range(1, 13)},
}
ESCAPE = "escape"


def chord(keys: str) -> tuple[frozenset[str], str]:
    mods, last = split(keys)
    return frozenset("ctrl" if m == "cmd" else m for m in mods), last


class Takeover:
    """The part that decides, fed by whichever system hears the events."""

    def __init__(
        self,
        *,
        running: Callable[[], bool],
        on_stop: Callable[[], None],
        keys: dict[str, Callable[[], None]],
        pause_on_mouse: bool = True,
    ) -> None:
        self._running, self._on_stop, self._mouse = running, on_stop, pause_on_mouse
        self._keys = {chord(k): action for k, action in keys.items()}
        self._escape_at = self._moved_at = 0.0
        self._moved, self._last = 0.0, None

    def key(self, held: frozenset[str], key: str, now: float) -> None:
        if action := self._keys.get((held, key)):
            action()
        elif key == ESCAPE:
            if now - self._escape_at < 1:
                self._on_stop()
            self._escape_at = now

    def click(self) -> None:
        if self._mouse and self._running():
            self._on_stop()

    def move(self, x: float, y: float, now: float) -> None:
        last, self._last = self._last, (x, y)
        if not self._mouse or not self._running() or last is None:
            self._moved = 0.0
            return
        if now - self._moved_at > 0.5:
            self._moved = 0.0
        self._moved_at = now
        self._moved += abs(x - last[0]) + abs(y - last[1])
        if self._moved > 60:  # a bumped desk is not a takeover
            self._moved = 0.0
            self._on_stop()


def watch(takeover: Takeover, backend) -> bool:
    """Start listening on a thread of its own. False if this desktop does not let an app listen."""
    if sys.platform == "win32":
        threading.Thread(target=_windows, args=(takeover,), daemon=True, name="input-watch").start()
        return True
    if getattr(backend, "_wayland", False):
        return False
    threading.Thread(target=_x11, args=(takeover, backend), daemon=True, name="input-watch").start()
    return True


def _windows(takeover: Takeover) -> None:
    import ctypes
    from ctypes import wintypes

    from prontus.backends.desktop import MARK

    user32 = ctypes.WinDLL("user32", use_last_error=True)

    class Keyboard(ctypes.Structure):
        _fields_ = [
            ("vk", wintypes.DWORD),
            ("scan", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("extra", ctypes.c_size_t),
        ]

    class Mouse(ctypes.Structure):
        _fields_ = [
            ("x", wintypes.LONG),
            ("y", wintypes.LONG),
            ("data", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("extra", ctypes.c_size_t),
        ]

    names = {code: name for name, code in _VKS.items()}
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallNextHookEx.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallNextHookEx.restype = ctypes.c_ssize_t
    user32.SetWindowsHookExW.argtypes = (ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD)
    user32.SetWindowsHookExW.restype = wintypes.HANDLE
    down: set[int] = set()

    def keyboard(code: int, message: int, data: int) -> int:
        try:
            if code == 0:
                event = ctypes.cast(data, ctypes.POINTER(Keyboard)).contents
                if event.extra != MARK:
                    if message in (0x100, 0x104):
                        if event.vk not in down and event.vk in names:  # a key held down counts once
                            held = frozenset(m for m, vk in _MOD_VKS.items() if user32.GetAsyncKeyState(vk) & 0x8000)
                            takeover.key(held, names[event.vk], time.monotonic())
                        down.add(event.vk)
                    else:
                        down.discard(event.vk)
        except Exception:  # an error here must never break the owner's input
            pass
        return user32.CallNextHookEx(None, code, message, data)

    def mouse(code: int, message: int, data: int) -> int:
        try:
            if code == 0:
                event = ctypes.cast(data, ctypes.POINTER(Mouse)).contents
                if event.extra != MARK and not event.flags & 1:
                    if message == 0x200:
                        takeover.move(event.x, event.y, time.monotonic())
                    elif message in (0x201, 0x204):
                        takeover.click()
        except Exception:
            pass
        return user32.CallNextHookEx(None, code, message, data)

    hooks = proc_type(keyboard), proc_type(mouse)  # kept alive as long as this thread runs
    user32.SetWindowsHookExW(13, hooks[0], None, 0)
    user32.SetWindowsHookExW(14, hooks[1], None, 0)
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))


def _x11(takeover: Takeover, backend) -> None:
    from Xlib import X, display
    from Xlib.ext import record
    from Xlib.protocol import rq

    listen, talk = display.Display(), display.Display()
    if not listen.has_extension("RECORD"):
        print("This X server cannot report the keyboard, so Esc twice and shortcuts are off.", flush=True)
        return
    names = {sym: name for name, sym in _SYMS.items()} | {0xFF1B: ESCAPE}

    def got(reply) -> None:
        try:
            data = reply.data
            if reply.category != record.FromServer or reply.client_swapped or not data or data[0] < 2:
                return
            while data:
                event, data = rq.EventField(None).parse_binary_value(data, listen.display, None, None)
                if time.monotonic() - getattr(backend, "acted_at", 0.0) < 0.3:
                    continue  # our own input
                if event.type == X.KeyPress:
                    name = names.get(talk.keycode_to_keysym(event.detail, 0))
                    if name:
                        held = frozenset(
                            m
                            for m, bit in (("ctrl", X.ControlMask), ("alt", X.Mod1Mask), ("shift", X.ShiftMask))
                            if event.state & bit
                        )
                        takeover.key(held, name, time.monotonic())
                elif event.type == X.ButtonPress and event.detail in (1, 3):
                    takeover.click()
                elif event.type == X.MotionNotify:
                    takeover.move(event.root_x, event.root_y, time.monotonic())
        except Exception:
            pass

    context = listen.record_create_context(
        0,
        [record.AllClients],
        [
            {
                "core_requests": (0, 0),
                "core_replies": (0, 0),
                "ext_requests": (0, 0, 0, 0),
                "ext_replies": (0, 0, 0, 0),
                "delivered_events": (0, 0),
                "device_events": (X.KeyPress, X.MotionNotify),
                "errors": (0, 0),
                "client_started": False,
                "client_died": False,
            }
        ],
    )
    listen.record_enable_context(context, got)
