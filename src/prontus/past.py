"""How the request of now hangs together with what was asked before.

The last few minutes are remembered word for word by the engine. This is for everything older: which earlier requests were about the same
thing, what was done then, and whether it worked. "Like yesterday" and "the usual" can only be understood that way, and a way that went
right in an app before is better advice than any guide. Works on the history that is kept on this Mac; no history, no past.
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter

from prontus.hindi import WORDS

_BACK = re.compile(r"\b(?:yesterday|earlier|before|last (?:time|night|week)|previous(?:ly)?|the usual|as usual|like (?:always|last)|again|that (?:one|mail|page|video|song|file) from|we (?:did|were)|"
                   r"i (?:asked|told)|resume|continue with|go back to|kal wal\w*|pehle|pichhl\w*|pichl\w*|phir se|dobara|hamesha|roz)\b|कल|पहले|फिर से", re.I)
_EMPTY = frozenset("""the a an and or of to in on at for with from by is are was be it this that my me i you your please can could do does did now then
open go click show find search tell what which how when where who one all some new make give get put take want need karo kar do de ka ki ke ko se mein me hai ho par pe
aur ek wala wali yeh woh kya""".split())  # noqa: SIM905
_WORD = re.compile(r"[^\W_]+")
RECENT = 300.0  # younger than this the engine still has it word for word


def words(text: str) -> set[str]:
    found = _WORD.findall(text.casefold())
    plain = {str(WORDS.get(w, w)).lower() for w in found} | set(found)
    out = {w for p in plain for w in p.split() if len(w) > 2 and w not in _EMPTY}
    return out | {w[:-1] for w in out if len(w) > 4 and w.endswith("s")}


def looks_back(request: str) -> bool:
    return bool(_BACK.search(request))


def _ago(seconds: float) -> str:
    if seconds < 5400:
        return f"{max(1, round(seconds / 60))} minutes ago"
    if seconds < 86400:
        return f"{round(seconds / 3600)} hours ago"
    days = round(seconds / 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def related(rows: list[dict], request: str, app: str = "", most: int = 3, now: float | None = None) -> list[dict]:
    """The earlier requests that have to do with this one, best first."""
    now, wanted, back = time.time() if now is None else now, words(request), looks_back(request)
    old = [r for r in rows if now - r.get("at", 0) > RECENT and r.get("tier") not in {"memory", "none"} and (r.get("steps") or r.get("reply"))]
    if not old or not wanted and not back:
        return []
    bags = [words(r["said"]) for r in old]
    common = Counter(w for bag in bags for w in bag)
    weight = {w: math.log(1 + len(old) / common[w]) if w in common else 0.0 for w in wanted}
    # A word never used before says little against it: the same thing is seldom asked in the same words.
    full = sum(weight[w] or 0.3 * math.log(1 + len(old)) for w in wanted) or 1.0
    scored = []
    for n, (row, bag) in enumerate(zip(old, bags, strict=True)):
        same = sum(weight[w] for w in wanted & bag) / full
        if same < (0.2 if back else 0.45) and not (back and not wanted & set(common) and n >= len(old) - 3):
            continue
        fresh = 1 / (1 + (now - row["at"]) / 604800)
        scored.append((same + 0.25 * (bool(app) and row.get("app") == app) + 0.2 * fresh + 0.15 * (row.get("good") is True), n, row, bag))
    out: list[dict] = []
    seen_bags: list[set[str]] = []
    for _, _, row, bag in sorted(scored, key=lambda s: (-s[0], -s[1])):
        if all(bag != prev for prev in seen_bags):  # the same request many times is one thing
            out.append(row)
            seen_bags.append(bag)
            if len(out) >= most:
                break
    return out


def lines(rows: list[dict], request: str, app: str = "", now: float | None = None) -> list[str]:
    """For the model: what was asked before that belongs to this, and how it went."""
    now, out = time.time() if now is None else now, []
    for r in related(rows, request, app, 3 if looks_back(request) else 2, now):
        wrong = r.get("good") is False or not r.get("ok")
        did = "; ".join(r.get("steps", [])[:6])
        told = f"{_ago(now - r['at'])}{', in ' + r['app'] if r.get('app') else ''} they asked: “{r['said'][:140]}”."
        told += f" You did: {did}." if did else f" You answered: {r['reply'][:160]}"
        out.append(told + (" That was not right, so do it another way." if wrong else " That worked." if did else ""))
    return out
