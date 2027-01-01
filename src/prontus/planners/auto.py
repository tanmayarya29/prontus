"""Uses the quick local model for most requests, and a stronger one when a request is hard or the first one gets stuck.

The switch is made by plain rules, not by another model, so it costs no time. The stronger model is only ever one the owner
has allowed, because it sees the text of the front window.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace

from prontus.hindi import is_hindi
from prontus.planners.base import Ask, End, Planner, PlannerError
from prontus.power import on_battery, tight
from prontus.types import Step

_HARD = re.compile(
    r"\b(write|draft|compose|rewrite|rephrase|reword|improve|summari[sz]e|summary|compare|explain|analy[sz]e|plan|organi[sz]e|research|"
    r"translate|debug|fix|review|reply|respond|answer|suggest|recommend|why|difference|figure out|each|every|all the|one by one|"
    r"likh ke|likhkar|samjha\w*|jawab|summary|tulna|kyun|kyu|kaise)\b|समझा|जवाब|क्यों|कैसे", re.I)
_RESET_RE = re.compile(r"resets? (?:at )?([\d:]+ ?[ap]m)")
_PERM_FAIL = re.compile(r"limit|no key|refused|not installed|signed in|not downloaded")
_HINDI_SCRIPT = re.compile(r"[\u0900-\u097f]")


# Measured on a 16 GB Mac: reading a busy window took the local model 4 to 6 seconds, and Claude about 2.
BUSY = 45
PATIENCE = 0.9  # seconds a model gets to begin before another one is asked as well
HARD = 4  # times longer on a hard request: the stronger one takes about 2.4 s to begin and is worth waiting for


class Auto:
    """`quick` is on this Mac, `strong` takes the hard requests, and `fast` are free online ones that answer in under a second
    until their daily limit is used up. For everything that is not hard, whichever has been quickest lately goes first.
    Any of them takes over when another cannot answer."""

    def __init__(self, quick: Planner, strong: Planner, on_switch: Callable[[str], None] = lambda name: None, fast: list[Planner] = (),
                 battery: Callable[[], bool] = lambda: on_battery() or tight()):
        self.quick, self.strong, self.on_switch, self.fast, self._battery = quick, strong, on_switch, list(fast), battery
        # Seconds to the first step, as measured on a 16 GB Mac. Real ones replace them as requests come in.
        self._wait = {id(quick): 1.6, id(strong): 2.4} | {id(p): 2.4 if p.name == "Claude Code" else 0.9 for p in self.fast}
        self.used = ""        # who answered last
        self.trouble: list[str] = []  # what went wrong with the models that did not answer, for the log
        self._out: dict[str, tuple[str, float]] = {}
        self._cancelled = 0
        self._resting = {}    # planners that just failed, and how many requests they sit out
        self._calls: dict[str, int] = {}
        self._wins: dict[str, int] = {}
        self._errors: dict[str, int] = {}

    @property
    def name(self) -> str:
        return " and ".join(dict.fromkeys([self.quick.name, *(p.name for p in self.fast), self.strong.name]))

    def resting(self) -> dict[str, str]:
        """The models that cannot answer at the moment, and why, for the page about models."""
        return {n: w for n, (w, at) in self._out.items() if w and time.monotonic() - at < 3600}

    def usage(self) -> dict:
        """Session call counts, latency, and active resting cooldowns for the quota HUD."""
        now = time.monotonic()
        resting = {
            n: {"why": w, "remaining_s": max(0, int(3600 - (now - at)))}
            for n, (w, at) in self._out.items()
            if w and now - at < 3600
        }
        all_planners = [self.quick, *self.fast, self.strong]
        by_name: dict[str, Planner] = {}
        for p in all_planners:
            by_name.setdefault(p.name, p)
        rows = []
        for name, planner in by_name.items():
            rest = resting.get(name)
            rows.append({
                "name": name,
                "calls": self._calls.get(name, 0),
                "wins": self._wins.get(name, 0),
                "errors": self._errors.get(name, 0),
                "avg_ms": int(self._wait[id(planner)] * 1000),
                "state": "resting" if rest else "ready",
                "why": rest["why"] if rest else "",
                "remaining_s": rest["remaining_s"] if rest else 0,
            })
        return {"used": self.used, "degraded": bool(resting), "resting": resting, "models": rows}

    def _why(self, what: str) -> str:
        until = _RESET_RE.search(what)
        return f"used up until {until[1]}" if until else "the key is refused" if "refused" in what else "used up for now" if "limit" in what else ""

    def left(self) -> str:
        """Why the model on this Mac is on its own right now, in a sentence for the owner. Empty while a stronger one answers."""
        if self.used != self.quick.name or len({t.split(":")[0] for t in self.trouble}) < len({p.name for p in (*self.fast, self.strong)} - {self.quick.name, "Openrouter"}):
            return ""
        why = []
        for t in dict.fromkeys(self.trouble):
            who, _, what = t.partition(": ")
            reason = self._why(what)
            if reason:
                why.append(f"{who}'s key is refused" if reason == "the key is refused" else f"{who} is {reason}")
        return ", ".join(dict.fromkeys(why))

    @property
    def sees(self) -> bool:
        return getattr(self.quick, "sees", False) or getattr(self.strong, "sees", True)

    @property
    def about(self) -> str:
        return getattr(self.quick, "about", "")

    @about.setter
    def about(self, text: str) -> None:
        for planner in (self.quick, *self.fast, self.strong):
            planner.about = text

    @staticmethod
    def hard(ask: Ask) -> bool:
        words = ask.request.split()
        return bool(
            ask.hard or len(words) > 18 or sum(bool(e.label) for e in ask.snap.elements) > BUSY or _HARD.search(ask.request) or any(d.startswith("FAILED") for d in ask.done) or len(ask.done) > 5
            or ask.image or (ask.snap.selection and len(ask.snap.selection) > 200)
            # Small models are weakest in Hindi, so only short Hinglish stays with them.
            or _HINDI_SCRIPT.search(ask.request) or (len(words) > 7 and is_hindi(ask.request)))

    def order(self, ask: Ask, slow: bool | None = None) -> list[Planner]:
        if self.hard(ask):
            return [self.strong, *sorted(self.fast, key=lambda p: p.name != "Claude Code"), self.quick]
        if slow is None:
            slow = self._battery()  # on battery, or with the memory full, the model on this Mac takes ten seconds and more
        return sorted([self.quick, *self.fast, self.strong], key=lambda p: self._wait[id(p)] + (30 if slow and p is self.quick else 0))

    def _took(self, planner: Planner, seconds: float) -> None:
        self._wait[id(planner)] = 0.6 * self._wait[id(planner)] + 0.4 * seconds

    def plan(self, ask: Ask) -> Iterator[Step | End]:
        """Asks the first model, and when it has not begun to answer after PATIENCE seconds, the next one as well. Whoever begins
        first is listened to and the others are dropped, so a slow or broken service costs seconds, not minutes."""
        slow = self._battery()
        order = self.order(ask, slow=slow)
        order.sort(key=lambda p: self._resting.get(id(p), 0) > 0)
        self._resting = {k: n - 1 for k, n in self._resting.items() if n > 1}
        order = [p for p in order if not (ask.image and not getattr(p, "sees", True))] or order[:1]
        box: queue.Queue = queue.Queue()
        over, asked, waiting, problem = threading.Event(), {}, list(order), None
        self.trouble = []

        def run(planner: Planner) -> None:
            items = None
            try:
                items = planner.plan(own[id(planner)])
                for item in items:
                    if over.is_set() and winner[0] is not planner:
                        return
                    box.put((planner, item))
                box.put((planner, None))
            except Exception as e:  # told to whoever is reading
                box.put((planner, e if isinstance(e, PlannerError) else PlannerError(f"{planner.name}: {type(e).__name__}: {e}")))
            finally:
                if items is not None:
                    getattr(items, "close", lambda: None)()

        def start() -> None:
            planner = waiting.pop(0)
            asked[id(planner)] = time.monotonic()
            self._calls[planner.name] = self._calls.get(planner.name, 0) + 1
            self.used = planner.name
            self.on_switch(planner.name)
            threading.Thread(target=run, args=(planner,), daemon=True, name=f"plan-{planner.name}").start()

        winner: list[Planner | None] = [None]
        own = {id(p): replace(ask, parts=[]) for p in order}  # each writes its plan into its own copy
        start()
        going, cancelled = {id(order[0])}, self._cancelled
        try:
            while going:
                # The model on this Mac is only asked beside another one when there is power for it.
                more = bool(waiting) and not (waiting[0] is self.quick and slow)
                try:
                    patience = PATIENCE * HARD if going == {id(self.strong)} and self.hard(ask) else PATIENCE
                    planner, item = box.get(timeout=patience if more and winner[0] is None else 120)
                except queue.Empty:
                    if winner[0] is not None or not more:
                        raise PlannerError("No answer from any model. Is the internet working?") from None
                    going.add(id(waiting[0]))
                    start()
                    continue
                if self._cancelled != cancelled:
                    raise PlannerError("Stopped.")  # hung up on, which is no reason to ask the next model
                if winner[0] not in {None, planner}:
                    continue
                if isinstance(item, PlannerError):
                    going.discard(id(planner))
                    self._errors[planner.name] = self._errors.get(planner.name, 0) + 1
                    self.trouble.append(f"{planner.name}: {item}"[:200])
                    self._out[planner.name] = self._why(str(item)), time.monotonic()
                    if winner[0] is planner:
                        raise item
                    problem = problem or item
                    self._resting[id(planner)] = 400 if "refused" in str(item) else 40 if _PERM_FAIL.search(str(item)) and planner is not self.strong else 5
                elif item is None:
                    if winner[0] is planner:
                        return
                    going.discard(id(planner))
                else:
                    last = not waiting and len(going) == 1
                    if winner[0] is None:
                        self._took(planner, time.monotonic() - asked[id(planner)])
                        # The quick model gave up without doing anything. That is what the strong one is for.
                        if isinstance(item, End) and not last and planner is not self.strong and _stuck(item) and not ask.hard:
                            going.discard(id(planner))
                        else:
                            winner[0], self.used = planner, planner.name
                            self._wins[planner.name] = self._wins.get(planner.name, 0) + 1
                            self._out.pop(planner.name, None)
                            over.set()
                            for other in order:
                                if other is not planner and id(other) in asked:  # it lost, so remember that it was slower than this
                                    getattr(other, "cancel", lambda: None)()
                                    self._took(other, max(self._wait[id(other)], time.monotonic() - asked[id(other)] + 1))
                    if winner[0] is planner:
                        ask.parts[:] = own[id(planner)].parts
                        yield item
                        continue
                if winner[0] is None and waiting and (not going or not (waiting[0] is self.quick and slow)):
                    going.add(id(waiting[0]))
                    start()
            raise problem or PlannerError("No model had an answer to that.")
        finally:
            over.set()

    def cancel(self) -> None:
        self._cancelled += 1
        for planner in (self.quick, *self.fast, self.strong):
            getattr(planner, "cancel", lambda: None)()

    def warm(self) -> None:
        ready = [self.strong, *([] if self._battery() else [self.quick])]
        if len(ready) <= 1:
            for planner in ready:
                planner.warm()
            return
        problems: list[PlannerError] = []
        lock = threading.Lock()

        def one(planner: Planner) -> None:
            try:
                planner.warm()
            except PlannerError as e:
                with lock:
                    problems.append(e)

        threads = [threading.Thread(target=one, args=(p,), daemon=True, name=f"warm-{p.name}") for p in ready]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
        if problems and len(problems) == len(ready):
            raise problems[0]

    def close(self) -> None:
        for planner in (self.quick, *self.fast, self.strong):
            planner.close()


def _stuck(end: End) -> bool:
    return end.status in {"ask", "look", "continue"} or not end.say
