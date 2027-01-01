"""What the owner asked, and how it went. On this Mac only, readable by them only, and off if they want it off."""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter
from pathlib import Path

from prontus.memory import _SECRET, _atomic_write
from prontus.types import Result

MOST = 500
_PRIVATE = _SECRET


class History:
    def __init__(self, path: Path | None = None, on: bool = True):
        self.path, self.on, self._lock = path, on, threading.Lock()
        self.rows: list[dict] = []
        if path and path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-MOST:]:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("said"):
                        self.rows.append(row)
                except ValueError:
                    continue

    def add(self, said: str, result: Result, by: str = "", app: str = "") -> None:
        if not self.on or _PRIVATE.search(said):
            return
        hide = result.private and not result.ok or result.message and _PRIVATE.search(result.message)
        reply = "[redacted]" if hide else result.message[:500]
        row = {"at": int(time.time()), "said": said[:500], "ok": result.ok, "reply": reply, "tier": result.tier, "by": by, "app": app,
               "ms": round(result.ms_total), "steps": [s.kind if result.private else s.describe()[:120] for s in result.steps[:20]]}
        with self._lock:
            self.rows = [*self.rows, row][-MOST:]
            if not self.path:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                if self.path.stat().st_size > 2_000_000:
                    self._rewrite()
            except OSError:
                pass

    def _rewrite(self) -> None:
        _atomic_write(self.path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows))

    def rate(self, said: str, good: bool) -> None:
        with self._lock:
            row = next((r for r in reversed(self.rows) if r["said"].lower() == said.lower()), None)
            if row is not None:
                row["good"] = good
                if self.path:
                    self._rewrite()

    def clear(self) -> None:
        with self._lock:
            self.rows = []
            if self.path and self.path.exists():
                self._rewrite()

    def favourites(self, most: int = 6) -> list[str]:
        """What works and is asked often, so it can be offered as a button."""
        counted = Counter(r["said"].strip().lower() for r in self.rows if r["ok"] and r.get("good") is not False and r["tier"] not in {"answer", "memory"} and len(r["said"]) < 60)
        return [said for said, n in counted.most_common(most) if n > 1]
