"""The next thing the owner usually asks, offered before they ask it. No model, so it costs nothing and works offline.

It only ever offers. What is offered is run only when they accept it, and then it goes the way any request of
theirs goes. Only things that open an app or an address are offered, and only counts are kept, under a fingerprint of the two
requests rather than their words.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from prontus.history import History
from prontus.memory import _atomic_write

SOON = 300  # seconds within which one request counts as following another
TIMES = 3  # how often it has to have happened
SHARE = 0.5  # and out of everything that followed, this much
ENOUGH = 2  # ignored this often in a row, it is not offered again until they ask for it themselves


def plain(said: str) -> str:
    return said.strip(" .!?।,").lower()


class NextStep:
    def __init__(self, history: History, harmless: Callable[[str], bool], path: Path | None = None):
        """`harmless` says whether a request does nothing but open something."""
        self.history, self.harmless, self.path = history, harmless, path
        self.offered = ""  # what is on show now
        self._key = ""
        try:
            loaded = json.loads(path.read_text(encoding="utf-8")) if path and path.exists() else {}
        except (OSError, ValueError):
            loaded = {}
        self.ignored: dict[str, int] = loaded if isinstance(loaded, dict) else {}

    def after(self, said: str) -> str:
        """What to offer now that `said` is done, or "" to stay quiet."""
        self.offered = self._key = ""
        if not self.history.on:
            return ""
        now, rows = plain(said), self.history.rows
        followed = Counter()
        wording = {}
        for before, then in zip(rows, rows[1:], strict=False):
            if plain(before["said"]) != now or then.get("at", 0) - before.get("at", 0) > SOON:
                continue
            key = plain(then["said"])
            followed[key] += 1
            if then.get("ok") and then.get("good") is not False and then.get("tier") == "reflex":
                wording[key] = then["said"].strip(" .!?।,")
        if not followed:
            return ""
        best, times = followed.most_common(1)[0]
        if best == now or best not in wording or times < TIMES or times < SHARE * sum(followed.values()):
            return ""
        key = hashlib.sha256(f"{now}\n{best}".encode()).hexdigest()[:16]
        if self.ignored.get(key, 0) >= ENOUGH or not self.harmless(wording[best]):
            return ""
        self.offered, self._key = wording[best], key
        return self.offered

    def heard(self, said: str) -> None:
        """Something was asked. If it is what was offered they wanted it, and if it is not they passed it by."""
        if self.offered:
            self._answer(plain(said) == plain(self.offered))

    def passed(self) -> None:
        """It went away without being taken."""
        if self.offered:
            self._answer(False)

    def _answer(self, taken: bool) -> None:
        if taken:
            self.ignored.pop(self._key, None)
        else:
            self.ignored[self._key] = self.ignored.get(self._key, 0) + 1
        self.offered = self._key = ""
        if self.path:
            try:
                _atomic_write(self.path, json.dumps(self.ignored))
            except OSError:
                pass
