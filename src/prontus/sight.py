"""Keeps an eye on the window while a task runs, on this Mac.

Several times a second the front window is taken as a very small grey picture and compared with the one before. That costs next to nothing
and says three things the list of controls does not: when something begins to change after a click, when it has finished changing, and what
came up for a moment and went away again, such as "Could not save". Only such a message is read, with Apple's text recognition.
Pictures stay in memory, only while a task is running, and none of them leaves the Mac.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from prontus.types import Rect

WIDE, HIGH = 96, 60   # the small picture
STEP = 7              # how much greyer or lighter one spot has to get to count, of 255
MOVING = 5            # a spot that changed in so many pictures in a row is a film or a spinner, and is not waited for


@dataclass(slots=True)
class Frame:
    grid: bytes          # WIDE x HIGH grey spots, from the top left
    window: Rect
    image: Any = None    # the full picture, to read from
    at: float = 0.0


def spots(a: bytes, b: bytes) -> set[int]:
    if a == b:
        return set()
    if len(a) != len(b):
        return set(range(len(b)))
    step = STEP
    return {n for n, (x, y) in enumerate(zip(a, b, strict=True)) if x - y > step or y - x > step}


def moved_over(a: bytes, b: bytes, limit: int) -> bool:
    """True if more than `limit` spots differ between `a` and `b`. Stops early for battery savings."""
    if a == b:
        return False
    if len(a) != len(b):
        return len(b) > limit
    step, count = STEP, 0
    for x, y in zip(a, b, strict=True):
        if x - y > step or y - x > step:
            count += 1
            if count > limit:
                return True
    return False


def around(cells: set[int]) -> tuple[float, float, float, float]:
    """The part of the picture with these spots, from 0 to 1 and with a little room, as x, y, width and height from the top left."""
    columns, rows = [n % WIDE for n in cells], [n // WIDE for n in cells]
    left, right = max(0, min(columns) - 2), min(WIDE, max(columns) + 3)
    top, bottom = max(0, min(rows) - 1), min(HIGH, max(rows) + 2)
    return left / WIDE, top / HIGH, (right - left) / WIDE, (bottom - top) / HIGH


WIDEST = 1280  # the longest side of a picture that is sent; more is made smaller at the other end anyway


@dataclass(slots=True)
class View:
    """The front window, as it is sent."""
    jpeg: bytes
    scale: float                     # points on the screen for each dot of the picture
    origin: tuple[float, float]
    size: tuple[int, int]            # of the picture
    mark: bytes = b""                # small and grey, to tell whether anything changed
    app: str = ""


class Watcher:
    def __init__(self, grab: Callable[[], Frame | None], read: Callable[[Frame, tuple], list[str]], every: float = 0.1):
        self._grab, self._read, self._every = grab, read, every
        self._lock, self._over = threading.Lock(), threading.Event()
        self._last: Frame | None = None
        self._heat: dict[int, int] = {}
        self._changed = self._calm_since = 0.0
        self._first: Frame | None = None     # how it looked when the steps began
        self._stills: list[Frame] = []       # how it looked each time it came to rest after that
        self.alive = False
        self._thread: threading.Thread | None = None
        self.looks, self.spent = 0, 0.0      # how often it looked, and how long that took altogether

    def start(self) -> Watcher:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._over.clear()
            self.alive = True
            self._thread = threading.Thread(target=self._run, daemon=True, name="sight")
            thread = self._thread
        thread.start()
        return self

    def stop(self) -> None:
        self._over.set()
        with self._lock:
            self.alive = False
            self._thread = None
            self._last = self._first = None
            self._stills = []
            self._heat.clear()
            self._changed = self._calm_since = 0.0

    def _run(self) -> None:
        failed = 0
        while not self._over.is_set():
            began = time.monotonic()
            try:
                frame = self._grab()
            except Exception:  # a window that is just closing
                frame = None
            failed = 0 if frame else failed + 1
            if failed > 20:
                break
            if frame is not None:
                self.see(frame, time.monotonic())
            spent = time.monotonic() - began
            self.looks, self.spent = self.looks + 1, self.spent + spent
            self._over.wait(max(self._every, spent))  # never more than half of the time
        self.alive = False

    def see(self, frame: Frame, now: float) -> None:
        with self._lock:
            if self._over.is_set():
                return
            frame.at, before, self._last = now, self._last, frame
            if before is None or before.window != frame.window:
                self._heat, self._changed = {}, now
                return
            new = spots(before.grid, frame.grid)
            if not new and not self._heat:
                if self._changed and now - self._changed >= 0.2 and (not self._stills or self._stills[-1].at < self._changed):
                    self._stills = [*self._stills[-5:], frame]
                return
            heat = self._heat
            self._heat = {n: min(heat.get(n, 0) + 1, 3 * MOVING) if n in new else heat[n] - 1
                          for n in (new | heat.keys() if new else heat) if n in new or heat[n] > 1}
            if any(self._heat[n] < MOVING for n in new):
                self._changed = now
            elif self._changed and now - self._changed >= 0.2 and (not self._stills or self._stills[-1].at < self._changed):
                self._stills = [*self._stills[-5:], frame]  # it has come to rest

    def mark(self) -> None:
        """Steps are about to be carried out."""
        with self._lock:
            self._first, self._stills = self._last, []
            self._calm_since = time.monotonic()

    def settled(self, limit: float, sleep: Callable[[float], None], first: float = 0.35, calm: float = 0.2) -> bool:
        """Wait until what a click set off is over: up to `first` seconds for it to begin, and then until nothing has moved for `calm`
        seconds. True if something did change."""
        began, moved = time.monotonic(), False
        while self.alive and (now := time.monotonic()) - began < limit:
            moved = moved or self._changed >= began - 0.05
            if moved and now - self._changed >= calm or not moved and now - began >= first:
                break
            sleep(0.02)
        return moved

    def flashed(self, known: Callable[[str], bool]) -> list[str]:
        """Words that came up since mark() and are gone again. `known` says which words are still to be seen."""
        with self._lock:
            first, last, stills = self._first, self._last, list(self._stills)
        out: list[str] = []
        if first is None or last is None or first.window != last.window:
            return out
        for still in stills[:-1] if stills and stills[-1].grid == last.grid else stills:
            gone = spots(still.grid, last.grid) & spots(still.grid, first.grid)
            if still.window != last.window or not 12 <= len(gone) <= WIDE * HIGH // 4:
                continue  # nothing, or a whole other page
            try:
                found = self._read(still, around(gone))
            except Exception:
                found = ()
            for words in found:
                if len(words) > 3 and words not in out and not known(words):
                    out.append(words)
        return out[:4]
