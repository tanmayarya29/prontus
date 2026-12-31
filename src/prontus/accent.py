# ruff: noqa: E501
"""What the models make of this owner's way of speaking, learned and put right.

A speech model mishears the same person in the same way: "van note" for OneNote, "samraj" for summarize. Whenever it is known what was really
said, because a sentence was read out from the card or a better ear confirmed it, the two are laid side by side and the difference is
kept in accent.json, on this Mac. After it has happened twice, or once while reading aloud, it is put right without asking anybody."""

from __future__ import annotations

import difflib
import json
import re
import threading
from pathlib import Path

from rapidfuzz import fuzz

from prontus.careful import _name
from prontus.memory import _atomic_write

MOST = 300


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’.][^\W_]+)*", text)


class Accent:
    def __init__(self, path: Path | None = None):
        self._path, self._lock = path, threading.Lock()
        self._pairs: dict[str, dict[str, int]] = {}
        try:
            kept = json.loads(path.read_text(encoding="utf-8")) if path is not None else {}
            self._pairs = {str(h): {str(m): int(n) for m, n in ms.items()} for h, ms in kept.items() if isinstance(ms, dict)}
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def learn(self, heard: str, meant: str, sure: bool = False) -> list[tuple[str, str]]:
        """Compares the two word by word. Only what sounds alike counts: anything else was a different sentence."""
        a, b = _words(heard), _words(meant)
        low_a, low_b = [w.lower() for w in a], [w.lower() for w in b]
        if not a or not b or low_a == low_b or fuzz.ratio("".join(low_a), "".join(low_b)) < 55:
            return []
        found = []
        for tag, i, j, k, m in difflib.SequenceMatcher(None, low_a, low_b, autojunk=False).get_opcodes():
            if tag != "replace":
                continue
            blocks = [(i + n, i + n + 1, k + n, k + n + 1) for n in range(j - i)] if j - i == m - k else [(i, j, k, m)] if j - i <= 4 and m - k <= 3 else []
            for i, j, k, m in blocks:  # noqa: B020, PLW2901
                wrong, right = " ".join(low_a[i:j]), " ".join(b[k:m])
                if fuzz.ratio(wrong.replace(" ", ""), right.lower().replace(" ", "")) >= 50 and self._may(low_a[i:j]):
                    found.append((wrong, right))
        with self._lock:
            for wrong, right in found:
                ways = self._pairs.setdefault(wrong, {})
                ways[right] = ways.get(right, 0) + (2 if sure else 1)
            while len(self._pairs) > MOST:
                self._pairs.pop(min(self._pairs, key=lambda h: sum(self._pairs[h].values())))
        if found:
            self._save()
        return found

    @staticmethod
    def _may(words: list[str]) -> bool:
        """A word people really use is never rewritten on its own: "do" stays "do"."""
        return len("".join(words)) >= 4 and (any(_name(w) for w in words) or len(words) >= 3)

    def fix(self, text: str) -> str:
        with self._lock:
            known = [(h, max(ms, key=ms.get)) for h, ms in self._pairs.items() if max(ms.values()) >= 2 and max(ms.values()) >= 0.7 * sum(ms.values())]
        for wrong, right in sorted(known, key=lambda p: -len(p[0])):
            words = r"\W+".join(map(re.escape, wrong.split()))
            text = re.sub(rf"(?<!\w){words}(?!\w)", lambda m, right=right: right, text, flags=re.I)
        return text

    def forget(self) -> None:
        with self._lock:
            self._pairs = {}
        if self._path is not None:
            self._path.unlink(missing_ok=True)

    def _save(self) -> None:
        if self._path is not None:
            _atomic_write(self._path, json.dumps(self._pairs, ensure_ascii=False, indent=1))
