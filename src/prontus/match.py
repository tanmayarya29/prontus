"""Find the control somebody means by a few spoken words."""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from prontus.types import Element

ROLE_WORDS = {
    "button": {"button"},
    "link": {"link"},
    "tab": {"tab"},
    "checkbox": {"checkbox", "check box", "toggle", "switch"},
    "field": {"field", "box", "text field", "search field", "input"},
    "menuitem": {"menu item", "option"},
    "menu": {"menu"},
}
CLICKABLE = {"button", "link", "tab", "checkbox", "field", "menuitem", "menu", "radio", "popup", "row", "cell", "slider"}
MIN_SCORE = 86.0
MARGIN = 4.0


def norm(text: str) -> str:
    text = text.lower().replace("&", " and ").replace("…", " ").replace("...", " ")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s+#.\u0900-\u097f]", " ", text)).strip(" .")


def split_role(phrase: str) -> tuple[str, str]:
    """'the save button' -> ('save', 'button')."""
    phrase = re.sub(r"^(on |the |a |an |to )+", "", norm(phrase))
    for role, words in ROLE_WORDS.items():
        for word in sorted(words, key=len, reverse=True):
            if phrase.endswith(" " + word):
                return phrase[: -len(word) - 1].strip(), role
    return phrase, ""


OPPOSITES = [set(pair.split()) for pair in (
    "on off", "show hide", "enable disable", "lock unlock", "mute unmute", "next previous", "open close", "up down",
    "left right", "yes no", "in out", "add remove", "start stop", "accept decline", "allow block")]
_PREFIX = re.compile(r"^(un|de|dis|re|in|non)(?=\w{3})")


def opposed(wanted: str, label: str) -> bool:
    """Close spelling can mean the opposite: Subscribe and Unsubscribe, Like and Liked, Invoice 1042 and 1043."""
    said, there = set(wanted.split()), set(label.split())
    if {w for w in said if any(c.isdigit() for c in w)} - there:
        return True
    if "all" in there and "all" not in said:
        return True
    if any(w in there and w not in said for w in ("permanently", "forever", "later")):
        return True
    if "save" in said and "as" in there and "as" not in said:
        return True
    for pair in OPPOSITES:
        if said & pair and there & pair and not said & there & pair:
            return True
    for w in said - there:
        for t in there - said:
            if _PREFIX.sub("", t) == w or _PREFIX.sub("", w) == t:
                return True
            short, long = sorted((w, t), key=len)
            last = short[-1]
            if long.startswith(short[:-1]) and long[len(short) - 1:] in {"ed", "ing", last + "d", last + "ed", last + "ing"}:
                return True
    return False


def score(wanted: str, label: str) -> float:
    label = norm(label)
    if not wanted or not label:
        return 0.0
    if wanted == label:
        return 100.0
    if opposed(wanted, label):
        return 0.0
    whole = fuzz.ratio(wanted, label)
    # "Save" should find "Save (cmd S)", but a short word buried in a paragraph is not a match.
    if re.search(rf"(^|\s){re.escape(wanted)}(\s|$)", label):
        share = len(wanted) / len(label)
        whole = max(whole, 84 + 12 * share + (3 if label.startswith(wanted) else 0))
    return min(whole, 99.0)


def find(phrase: str, elements: list[Element], role: str = "") -> tuple[Element | None, str]:
    """Return (element, reason). A reason of 'ambiguous' means two different controls fit equally well."""
    wanted, spoken_role = split_role(phrase)
    # Try the full phrase too: a control can really be called "New Tab" or "Search Box".
    full = re.sub(r"^(on |the |a |an |to )+", "", norm(phrase))
    role = role or spoken_role
    scored: list[tuple[float, Element]] = []
    for e in elements:
        if not e.enabled or not e.label or e.role not in CLICKABLE:
            continue
        s = max(score(full, e.label), score(wanted, e.label) - (0.5 if wanted != full else 0))
        if role and e.role == role:
            s += 3
        elif role:
            s -= 6
        if e.role in {"button", "menuitem", "tab"}:
            s += 0.5
        if s >= MIN_SCORE:
            scored.append((s, e))
    if not scored and (not role or role == "text"):
        # OCR-read buttons/labels arrive as role="text"; allow exact/near-exact unique hits as fallback.
        for e in elements:
            if not e.enabled or not e.label or e.role != "text" or e.rect is None or len(e.label) > 50:
                continue
            s = max(score(full, e.label), score(wanted, e.label) - (0.5 if wanted != full else 0))
            if s >= 94.0:
                scored.append((s, e))
    if not scored:
        return None, "missing"
    scored.sort(key=lambda pair: -pair[0])
    best_score, best = scored[0]
    for s, other in scored[1:]:
        if best_score - s >= MARGIN:
            break
        if not _same_target(best, other):
            return None, "ambiguous"
    return best, "ok"


def _same_target(a: Element, b: Element) -> bool:
    """A link and the text inside it are one target; two 'Reply' buttons are not."""
    if a.rect is None or b.rect is None:
        return a.handle is not None and a.handle is b.handle
    (ax, ay), (bx, by) = a.rect.center, b.rect.center
    inside_a = a.rect.x <= bx <= a.rect.x + a.rect.w and a.rect.y <= by <= a.rect.y + a.rect.h
    inside_b = b.rect.x <= ax <= b.rect.x + b.rect.w and b.rect.y <= ay <= b.rect.y + b.rect.h
    return inside_a and inside_b
