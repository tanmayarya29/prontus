"""Tier 2: a request a model has already solved is replayed without the model.

Only plans that are safe to repeat blindly are kept. If the right steps depended on what happened to be on
screen (a reply to a particular email, "the latest invoice"), the plan is not stored.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path

from prontus.hindi import changes
from prontus.reflex import clean
from prontus.types import TARGETED, Step

# No checkboxes or radio buttons: clicking one again undoes it.
STABLE_ROLES = {"button", "menuitem", "menu", "tab", "field", "popup"}
MOVING_WORDS = re.compile(
    r"\b(this|that|these|those|it|here|today|tonight|tomorrow|yesterday|now|latest|last|newest|recent|next|current|"
    r"first|second|third|unread|new(?:est)? (?:email|message)s?|"            # depends on when it is said
    r"toggle|turn|switch|enable|disable|mute|unmute|pause|play|"              # doing it twice undoes it
    r"reply|answer|summari[sz]e|count|many|much|tell|check|read|is|are|what|which|who|why|how)\b", re.I)  # wants an answer


class Recall:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        if str(path) != ":memory:":
            os.chmod(path, 0o600)
        self._db.execute("create table if not exists plans (request text, app text, steps text, uses integer default 0,"
                         " misses integer default 0, saved real, primary key (request, app))")
        self._db.commit()

    @staticmethod
    def _key(request: str) -> str:
        # Punctuation stays: "put -5" and "put 5" are different requests.
        return re.sub(r"\s+", " ", clean(request)).casefold()

    def get(self, request: str, app: str) -> list[Step] | None:
        with self._lock:
            row = self._db.execute("select steps from plans where request=? and app in (?, '*') order by app='*'",
                                   (self._key(request), app)).fetchone()
        return [Step(**s) for s in json.loads(row[0])] if row else None

    @staticmethod
    def replayable(request: str, steps: list[Step]) -> bool:
        if not steps or len(steps) > 25 or MOVING_WORDS.search(request) or changes(request):
            return False
        said = request.casefold()
        for s in steps:
            if s.x is not None or s.kind in {"point", "draw", "run"} or s.risky:
                return False
            if s.kind == "type" and s.text.casefold() not in said:
                return False
            if s.kind in TARGETED and (not s.label or s.role not in STABLE_ROLES):
                return False
        return True

    def put(self, request: str, app: str, steps: list[Step]) -> bool:
        if not self.replayable(request, steps):
            return False
        # A plan that starts by opening something works from any app.
        scope = "*" if steps[0].kind in {"open", "url"} else app
        body = json.dumps([asdict(s.with_(id=None, keys="") if s.kind == "url" else s.with_(id=None)) for s in steps])
        with self._lock:
            self._db.execute("insert or replace into plans (request, app, steps, saved) values (?,?,?,?)",
                             (self._key(request), scope, body, time.time()))
            self._db.commit()
        return True

    def worked(self, request: str, app: str) -> None:
        self._mark("update plans set uses=uses+1, misses=0", request, app)

    def used(self, request: str, app: str) -> None:
        """Increment uses without clearing prior implicit misses until the owner moves on."""
        self._mark("update plans set uses=uses+1", request, app)

    def reset_misses(self, request: str, app: str) -> None:
        """Clear prior implicit misses once the owner moved on without cancelling or undoing."""
        self._mark("update plans set misses=0", request, app)

    def missed(self, request: str, app: str) -> None:
        """Apps change. Two misses in a row and the plan is forgotten."""
        self._mark("update plans set misses=misses+1", request, app)
        with self._lock:
            self._db.execute("delete from plans where misses>=2")
            self._db.commit()

    def implicit_miss(self, request: str, app: str) -> bool:
        """Record an implicit miss (cancel or immediate undo) when a matching plan exists.

        Returns True if a plan row matched (and may have been evicted at misses >= 2).
        Never logs request text.
        """
        key = self._key(request)
        with self._lock:
            row = self._db.execute(
                "select 1 from plans where request=? and app in (?, '*') limit 1",
                (key, app),
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "update plans set misses=misses+1 where request=? and app in (?, '*')",
                (key, app),
            )
            self._db.execute("delete from plans where misses>=2")
            self._db.commit()
        return True

    def _mark(self, sql: str, request: str, app: str) -> None:
        with self._lock:
            self._db.execute(sql + " where request=? and app in (?, '*')", (self._key(request), app))
            self._db.commit()

    def all(self) -> list[tuple[str, str, int, int]]:
        with self._lock:
            rows = self._db.execute("select request, app, steps, uses from plans order by uses desc, request").fetchall()
        return [(r, a, len(json.loads(s)), u) for r, a, s, u in rows]

    def forget(self, request: str = "") -> int:
        with self._lock:
            cur = self._db.execute("delete from plans where request=?", (self._key(request),)) if request \
                else self._db.execute("delete from plans")
            self._db.commit()
        return cur.rowcount
