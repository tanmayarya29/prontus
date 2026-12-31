# ruff: noqa: E501
"""Keeps an eye on the screen all the time, on this Mac and for nobody else.

Skydive watches because its video never stops, and pays for every minute of it. Most of what that is good for needs no model: knowing what came
up a moment ago and is gone, and noticing when something is finished. So one small grey picture a second is compared with the last one. Only when
something changed and came to rest are the new words read, by the Mac's own text recognition. They stay in memory for ten minutes, never on the
disk, and reach a model only when the owner asks about what was there. Password apps, private windows and a locked or idle Mac are not looked at."""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from prontus import safety
from prontus.sight import Frame, around, moved_over, spots

KEEP, IDLE = 600.0, 90.0
_PRIVATE = re.compile(r"\b(?:private|incognito|inprivate|privé|tor browser)\b", re.I)
BACK = re.compile(r"\b(?:just (?:now|happened|popped|said|saw|showed|came|there|had)|what (?:happened|was (?:that|it|there|on))|what did (?:it|that|this|the)|disappear\w*|went away|vanish\w*|gone|missed|earlier|"
                  r"(?:a )?(?:moment|minute|second|while)s? ago|before (?:that|this)|previous (?:screen|page|tab|window)|last (?:page|screen|message|error)|pop ?-?up|notification|"
                  r"kya hua|kya tha|kya aaya|kya likha tha|abhi (?:kya|jo)|gayab|chala gaya|pehle (?:kya|wala|wali)|jo (?:aaya|tha|thi))\b", re.I)


@dataclass
class Moment:
    at: float
    app: str
    title: str
    new: list[str] = field(default_factory=list)


class Witness:
    """`grab` gives the front window as (Frame, app, title) or None, `read` the words in a part of it, `rests` says when not to look."""

    def __init__(self, grab: Callable[[], tuple[Frame, str, str] | None], read: Callable[[Frame, tuple | None], list[str]], rests: Callable[[], bool], slow: Callable[[], bool] = bool):
        self._grab, self._read, self._rests, self._slow = grab, read, rests, slow
        self.moments: deque[Moment] = deque(maxlen=60)
        self._last: tuple[Frame, str, str] | None = None   # the look before this one
        self._known: tuple[Frame, str, str] | None = None  # the last one whose words were read
        self._words: set[str] = set()
        self._lock, self._over, self._read_at = threading.Lock(), threading.Event(), -1e9
        self._gen = 0
        self._alive = False
        self.lookouts: list[Lookout] = []

    def start(self) -> None:
        with self._lock:
            if self._alive:
                return
            self._over.clear()
            self._alive = True
        threading.Thread(target=self._run, daemon=True, name="witness").start()

    def stop(self) -> None:
        self._over.set()
        with self._lock:
            self._gen += 1
            self._alive = False
            self.moments.clear()
            self._last = self._known = None
            self._words.clear()
            self._read_at = -1e9

    def _run(self) -> None:
        try:
            while not self._over.wait(3.0 if self._slow() else 1.0):
                with self._lock:
                    current = list(self.lookouts)
                for one in current:
                    try:
                        finished = one.look(time.monotonic())
                    except Exception:  # a closed window or OCR hiccup must not stop the witness thread
                        finished = False
                    if finished:
                        with self._lock:
                            if one in self.lookouts:
                                self.lookouts.remove(one)
                if self._rests():
                    with self._lock:
                        self._last = None
                    continue
                try:
                    self.see(self._grab(), time.monotonic())
                except Exception:  # a window that closes, or one that may not be seen
                    with self._lock:
                        self._last = None
        finally:
            with self._lock:
                self._alive = False

    def see(self, now: tuple[Frame, str, str] | None, at: float) -> None:
        if now is None or now[1].lower() in safety.FORBIDDEN_APPS or _PRIVATE.search(f"{now[1]} {now[2]}"):
            with self._lock:
                self._last = None
            return
        with self._lock:
            if self._over.is_set():
                return
            gen, before, self._last = self._gen, self._last, now
            known, read_at = self._known, self._read_at
        frame, app, title = now
        if before is None or before[1:] != now[1:] or before[0].window != frame.window or moved_over(before[0].grid, frame.grid, 2):
            return  # still moving; it is read once it stands still
        same = known is not None and known[1:] == now[1:] and known[0].window == frame.window
        if at - read_at < (10 if self._slow() else 3):
            return
        changed = spots(known[0].grid, frame.grid) if same else None
        if changed is not None and len(changed) < 3:
            return
        words = self._read(frame, around(changed) if changed else None)
        with self._lock:
            if self._over.is_set() or self._gen != gen:
                return
            self._known, self._read_at = now, at
            if not same:
                self._words = set()
            new = [w for w in words if len(w) > 2 and w not in self._words]
            self._words |= set(words)
            if new:
                self.moments.append(Moment(at, app, title, new[:40]))

    def recent(self, request: str, app: str, shown: str, now: float | None = None) -> list[str]:
        """For the model: what was there and is not any more. Other apps only when the owner asks about something that was there."""
        now, back = now or time.monotonic(), bool(BACK.search(request))
        if not back:
            return []
        shown, out, room = shown.lower(), [], 1800
        with self._lock:
            seen = [m for m in self.moments if now - m.at < KEEP]
        for m in reversed(seen):
            gone = [w for w in m.new if w.lower() not in shown]
            if not gone:
                continue
            line = f"{_ago(now - m.at)} in {m.app}{f' ({m.title[:60]})' if m.title else ''}: {' | '.join(gone)}"[:600]
            if room - len(line) < 0 or len(out) >= 8:
                break
            room -= len(line)
            out.append(line)
        return out


def _ago(seconds: float) -> str:
    return f"{max(1, round(seconds))} s ago" if seconds < 90 else f"{round(seconds / 60)} min ago"


# ---- "tell me when the download is finished"

_WHEN = re.compile(r"(?:please |ok(?:ay)? |can you |just )*(?:tell|let|ping|alert|notify|inform) me (?:know )?(?:when|once|as soon as) (?P<a>.+)|"
                   r"(?:jab|jaise hi) (?:bhi )?(?P<b>.+?)[ ,]*(?:to |toh |tab )?(?:mujhe |mereko )?(?:bata\w*|bolna|bol dena|inform kar\w*)(?: dena)?", re.I)
_EVENT = re.compile(r"\b(?:done|finish\w*|complet\w*|ready|load(?:s|ed)|download\w*|upload\w*|over|stops?|stopped|ends?|ended|appears?|comes?|came|arrives?|repl(?:y|ies|ied)|answers?|changes?|changed|fails?|failed|"
                    r"install\w*|built|builds?|pass(?:es|ed)?|render\w*|export\w*|deploy\w*|says|shows|khatam|poora|pura|ho jaye?|ho jaaye?|aa ?jaye?|aaye?|aa jaaye?)\b", re.I)
_DONE = re.compile(r"\b(?:done|finished|completed?|success(?:ful(?:ly)?)?|succeeded|ready|passed|installed|downloaded|uploaded|exported|deployed|saved|100 ?%|all set|up to date)\b", re.I)
_BAD = re.compile(r"\b(?:failed|failure|error|cancell?ed|timed out|could not|couldn't|exception|denied)\b", re.I)
_COMES = re.compile(r"\b(?:appears?|comes?|arrives?|repl(?:y|ies)|answers?|changes?|message|mail|aa ?jaye?|aaye?)\b", re.I)
_SAYS = re.compile(r"\b(?:says|shows|reads)\s+[\"“'`]?(.+?)[\"”'`]?[.!]*$", re.I)


def asked_when(request: str) -> str | None:
    m = _WHEN.fullmatch(request.strip(" .!?।"))
    what = (m["a"] or m["b"]) if m else None
    if not what or re.match(r"(?:is|are|was|were|do|does|did|will|to|i should|should)\b", what, re.I) or not _EVENT.search(what):
        return None
    return what.strip()


class Lookout:
    """Watches one window for one thing, also while it is behind others, and says so once."""

    def __init__(self, what: str, app: str, grab: Callable[[], Frame | None], read: Callable[[Frame, tuple | None], list[str]], tell: Callable[[str], None], now: float):
        self.what, self.app, self._grab, self._read, self._tell = what, app, grab, read, tell
        self._began, self._last, self._base = now, None, None
        self._words: set[str] | None = None
        self._moved: deque[float] = deque(maxlen=12)
        self._lost, self._dirty = 0, False
        says = _SAYS.search(what)
        self._says = says[1].lower() if says else ""
        self._comes = bool(_COMES.search(what))

    def look(self, now: float) -> bool:
        """True when it is over."""
        try:
            frame = self._grab()
        except Exception:
            frame = None
        if frame is None:
            self._lost += 1
            if self._lost > 8:
                self._tell(f"The {self.app} window is gone, so I stopped watching it")
                return True
            return False
        self._lost = 0
        if now - self._began > 4 * 3600:
            self._tell(f"I watched {self.app} for four hours and saw nothing of it")
            return True
        before, self._last = self._last, frame
        if self._words is None:
            self._words = {w.lower() for w in self._read(frame, None)}
            return False
        moving = before is not None and (before.window != frame.window or moved_over(before.grid, frame.grid, 1))
        if moving:
            self._moved.append(now)
            self._dirty = True
        if self._dirty and not moving:
            self._dirty = False
            lines = self._read(frame, None)
            new = [w for w in lines if w.lower() not in self._words]
            self._words |= {w.lower() for w in lines}
            if found := self.judge(new):
                self._tell(found)
                return True
        # A log or a progress bar that was busy and has been still for a while is most likely through.
        if not self._says and not self._comes and len(self._moved) >= 5 and now - self._moved[-1] > 25:
            self._tell(f"{self.app} has stopped moving, so it is probably done: {self.what}")
            return True
        return False

    def judge(self, new: list[str]) -> str:
        for line in new:
            if self._says:
                if self._says in line.lower():
                    return f"{self.app} now says: {line[:140]}"
            elif _BAD.search(line):
                return f"Something went wrong in {self.app}: {line[:140]}"
            elif _DONE.search(line):
                return f"It is done. {self.app} says: {line[:140]}"
        if self._comes and not self._says and any(len(w) > 3 for w in new):
            return f"New in {self.app}: {' | '.join(w for w in new if len(w) > 3)[:200]}"
        return ""
