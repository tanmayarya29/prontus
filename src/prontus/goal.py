# ruff: noqa: E501 (word lists read best as plain lines)
"""What the owner is after, kept until it is reached.

Opening a search is not playing a song. After each step this module says what is still missing, looking at the screen and
not at what was tried. What the owner says next ("something calmer", "go ahead") changes the same goal instead of starting again.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from prontus.hindi import negated
from prontus.types import Element, Snapshot, Step

OPEN_FOR = 600.0  # after ten quiet minutes it is a new conversation

_PLAY = re.compile(r"\b(?:play|listen to|watch|put on|chala(?:o|na|iye)|chala ?(?:do|de)|baja(?:o|na|iye)|baja ?(?:do|de)|suna(?:o|na)|suna ?(?:do|de)|"
                   r"laga ?(?:o|do|de))\b|चलाओ|बजाओ|सुनाओ|चला दो|बजा दो|लगाओ|प्ले", re.I)
_NOT_MEDIA = re.compile(r"\b(?:timer|alarm|mode|wifi|bluetooth|password|lock)\b", re.I)
_WANTS_ANSWER = re.compile(r"^(?:please )?(?:what|how|when|who|which|where|is|are|will|does|do|did|can|tell me|check)\b|\b(?:weather|mausam|score|price|kitn[aei]|kya|kaisa|kaisi|kab|"
                           r"kaun|batao|bata do)\b|मौसम|कितन|क्या|बताओ", re.I)
# "Open", "search" and "show" are done once the page is there.
_JUST_SHOW = re.compile(r"^(?:please |can you |could you )?(?:open|go to|visit|search|google|look up|find|show|launch|take me to)\b|\b(?:khol\w*|dikha\w*|dhundo|dhundho|search kar\w*)\b|"
                        r"खोल|दिखाओ|ढूंढो|सर्च", re.I)
_AND_MORE = re.compile(r"\b(?:and|then|aur|phir|tell|which|compare|cheapest|best|batao|kaunsa|first|pehla|pehli)\b", re.I)
_GO_ON = re.compile(r"(?:(?:yes|yeah|yep|ok|okay|sure|haan|ha|han|theek hai|thik hai|please)[\s,.]*)*(?:go ahead|carry on|continue|keep going|go on|finish (?:it|that)|complete (?:it|that)|do (?:it|that)|"
                    r"proceed|yes(?: please)?|sure|haan|haan karo|kar ?do|karo|aage badho|pura karo|poora karo|yes do it)[\s.!]*", re.I)
_CHANGES = re.compile(r"^(?:no|not|nahi|nahin|na|instead|actually|rather|also|and|aur|but|lekin|another|different|something|anything|some other|koi aur|dusra|doosra|dusri|doosri|"
                      r"agla|next|previous|more|less|better|change|louder|quieter|isse|isko|wahi|same)\b|\b(?:instead|another one|something else|the other|one more|koi aur|dusra wala|doosra wala|badlo|badal do)\b", re.I)
# A command of its own starts a new goal, even after "also".
_OWN = re.compile(r"^(?:(?:also|and|aur|then|now|actually|no|nahi|ok|okay|please|instead)[\s,]+)*(?:open|close|send|draft|write|search|remind|message|create|email|mail|call|set|turn|take|go to|scroll|"
                  r"type|save|book|download|quit|show)\b|\b(?:khol\w*|likh\w*|bhej\w*|dhund\w*|band kar\w*)\b", re.I)
_OFFER = re.compile(r"\?\s*$|\b(?:if you (?:want|like)|want me to|should i|shall i|i can|do you want|chahiye|chahe|bataiye|batao|karun|kar doon|kar dun)\b", re.I)
_NOD = re.compile(r"(?:ok|okay|accha|acha|achha|theek hai|thik hai|theek|hmm+|right|alright|fine|good|haan|han|ha|yes|yeah|yep|sure)[\s.!,]*", re.I)
_LENGTH = re.compile(r"\b\d+ (?:hours?|minutes?|seconds?)\b(?:[, ]+\d+ (?:minutes?|seconds?))*", re.I)
_AD = re.compile(r"\b(?:sponsored|advertisement|ad ·|play short|shorts?)\b", re.I)
_VIDEO_SPLIT = re.compile(r" by | \| ")
_PLAYER_BTN = re.compile(r"(pause|play)(?: \(k\)| keyboard shortcut k|$)", re.I)
_SECRET_KV = re.compile(r"(\b(?:password|passcode|otp|cvv|pin|secret|api[ _-]?key|access[ _-]?token|auth[ _-]?token)\b\s*[:=]\s*)(\S+)", re.I)
_SECRET_TOKEN = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._~+/=-]{12,})\b", re.I)

_MAX_TRAIL = 8
_MAX_NOTES = 8
_MAX_DEAD = 8
_MAX_DID = 24


def _clean_note(text: str, limit: int = 160) -> str:
    """Compact single-line observation text, masking obvious secrets/tokens before keeping or persisting."""
    out = " ".join(str(text).split())
    if not out:
        return ""
    out = _SECRET_KV.sub(r"\1[redacted]", out)
    out = _SECRET_TOKEN.sub("[redacted]", out)
    return out[:limit]


@dataclass
class Goal:
    text: str
    changes: list[str] = field(default_factory=list)  # what the owner added since
    did: list[str] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)  # of a long request
    at: int = 0                                     # how many of them are finished
    kept: list[str] = field(default_factory=list)   # facts found on the way
    trail: list[str] = field(default_factory=list)  # app/window titles visited, oldest first
    notes: list[str] = field(default_factory=list)  # key observations: screen errors, failed clicks, tool outputs
    dead: list[str] = field(default_factory=list)   # already-tried actions that changed nothing or failed
    reply: str = ""
    reached: bool = False
    stopped: bool = False
    when: float = field(default_factory=time.monotonic)

    @property
    def open(self) -> bool:
        """Whether a plain "yes" can mean something: we offered or asked, or it is not finished and nobody stopped it."""
        return time.monotonic() - self.when < OPEN_FOR and not self.stopped and (bool(self.did or self.reply) and not self.reached or bool(_OFFER.search(self.reply)))

    @property
    def has_context(self) -> bool:
        """Whether this goal has accumulated enough state to show the compact ledger."""
        return bool(self.did or self.changes or self.parts or self.kept or self.notes or self.dead or len(self.trail) > 1)

    def visit(self, app: str, title: str = "") -> None:
        """Record where we are (app and optional short window title), deduplicating consecutive visits."""
        app = _clean_note(app, 40)
        if not app:
            return
        short_title = _clean_note(title, 40)
        spot = f"{app}: {short_title}" if short_title and short_title.lower() != app.lower() else app
        if self.trail and self.trail[-1] == spot:
            return
        self.trail.append(spot)
        if len(self.trail) > _MAX_TRAIL:
            del self.trail[:-_MAX_TRAIL]

    def observe(self, text: str) -> None:
        """Record a key observation (error, failed action, tool/read finding), sanitized and bounded."""
        item = _clean_note(text, 160)
        if not item:
            return
        if item in self.notes:
            self.notes.remove(item)
        self.notes.append(item)
        if len(self.notes) > _MAX_NOTES:
            del self.notes[:-_MAX_NOTES]

    def mark_dead(self, action: str) -> None:
        """Record an already-tried action that failed or changed nothing, so later rounds avoid repeating it."""
        item = _clean_note(action, 120)
        if not item:
            return
        if item in self.dead:
            return
        self.dead.append(item)
        if len(self.dead) > _MAX_DEAD:
            del self.dead[:-_MAX_DEAD]

    def progress(self) -> str:
        """ "2 of 5", for the caption."""
        return f"{min(self.at + 1, len(self.parts))} of {len(self.parts)}  ·  " if self.parts else ""

    def ledger(self) -> str:
        """Compact plain-language status summary for side questions while a task is running."""
        bits = [f"Working on: {_clean_note(self.text, 120)}"]
        if self.parts:
            done_n = min(self.at, len(self.parts))
            cur = self.parts[self.at] if self.at < len(self.parts) else "wrapping up"
            bits.append(f"Part {min(done_n + 1, len(self.parts))} of {len(self.parts)}: {cur}")
        if self.trail:
            bits.append(f"In: {self.trail[-1]}")
        if self.notes:
            bits.append(f"Last note: {self.notes[-1]}")
        elif self.did:
            bits.append(f"Last step: {self.did[-1]}")
        return ". ".join(bits) + "."

    def lines(self) -> list[str]:
        """For the model: compact structured ledger of goal, trail, plan, kept facts, observations and dead tries."""
        out = [f"Goal so far: {_clean_note(self.text, 300)}"]
        out += [f"  then the owner said: {_clean_note(c, 200)}" for c in self.changes[-4:]]
        if self.trail:
            out.append(f"  where: {' -> '.join(self.trail[-6:])}")
        if self.did:
            out.append(f"  done for it: {'; '.join(self.did[-6:])}")
        if self.parts:
            out.append("  plan: " + "; ".join(f"{n + 1}. {p} [{'finished' if n < self.at else 'now' if n == self.at else 'to do'}]" for n, p in enumerate(self.parts)))
        if self.kept:
            out.append(f"  you noted: {' | '.join(self.kept)[-1200:]}")
        if self.notes:
            out.append(f"  observations: {' | '.join(self.notes[-5:])[-600:]}")
        if self.dead:
            out.append(f"  already tried (avoid repeating): {'; '.join(self.dead[-5:])[-400:]}")
        if self.reply:
            out.append(f"  you last said: {_clean_note(self.reply, 300)}")
        state = "reached" if self.reached else "stopped" if self.stopped else "not reached yet"
        return [*out, f"  state: {state}"]


class Goals:
    """The goal at hand. One at a time, because the owner has one screen."""

    def __init__(self) -> None:
        self.now: Goal | None = None
        self.path: Path | None = None  # where an unfinished goal is kept, so that a restart does not lose it

    def keep(self) -> None:
        """What was asked, how far it got and what was noted, on this Mac only and readable by the owner alone."""
        if self.path is None or self.now is None:
            return
        g = self.now
        try:
            if g.reached or g.stopped:
                self.path.unlink(missing_ok=True)
                return
            payload = {
                "at": time.time(),
                "text": _clean_note(g.text, 500),
                "changes": [_clean_note(c, 240) for c in g.changes[-12:]],
                "did": [_clean_note(d, 140) for d in g.did[-_MAX_DID:]],
                "parts": [_clean_note(p, 100) for p in g.parts[:12]],
                "kept": [_clean_note(k, 300) for k in g.kept[-8:]],
                "trail": [_clean_note(t, 80) for t in g.trail[-_MAX_TRAIL:]],
                "notes": [_clean_note(n, 160) for n in g.notes[-_MAX_NOTES:]],
                "dead": [_clean_note(d, 120) for d in g.dead[-_MAX_DEAD:]],
                "reply": _clean_note(g.reply, 400),
                "part": g.at,
            }
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, data)
            finally:
                os.close(fd)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def back(self, path: Path) -> None:
        """After a start: the goal that was not finished, if it is from the last few hours. "Go on" takes it up again."""
        self.path = path
        try:
            d = json.loads(path.read_text())
            if time.time() - d["at"] < 6 * 3600 and d["text"]:
                self.now = Goal(
                    d["text"],
                    changes=list(d.get("changes", ())),
                    did=list(d.get("did", ())),
                    parts=list(d.get("parts", ())),
                    kept=list(d.get("kept", ())),
                    trail=list(d.get("trail", ())),
                    notes=list(d.get("notes", ())),
                    dead=list(d.get("dead", ())),
                    reply=str(d.get("reply") or "") or "I was in the middle of this.",
                )
                self.now.at, self.now.when = int(d.get("part", 0)), time.monotonic()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def hear(self, request: str) -> tuple[Goal, bool]:
        """The goal this request belongs to, and whether it carries on with the one before."""
        old = self.now
        fresh = old is not None and time.monotonic() - old.when < OPEN_FOR
        same = fresh and (goes_on(request) and old.open or not goes_on(request) and bool(_CHANGES.search(request.strip()))
                          and len(request.split()) <= 14 and not _OWN.search(request.strip()))
        if same:
            old.changes.append(request)
            if old.reached:
                old.parts, old.at = [], 0  # that plan was carried out
            old.when, old.reached, old.stopped = time.monotonic(), False, False
            return old, True
        self.now = Goal(request)
        return self.now, False

    def note(self, steps: list[Step], reply: str, reached: bool, stopped: bool = False) -> None:
        if self.now is not None:
            self.now.stopped = stopped
            self.now.did += [_clean_note(s.describe(), 120) for s in steps if s.kind != "wait"]
            if len(self.now.did) > _MAX_DID:
                del self.now.did[:-_MAX_DID]
            self.now.reply, self.now.reached, self.now.when = reply, reached, time.monotonic()
            self.keep()


def wish(goal: Goal, request: str) -> str:
    """What the last words come to. "Something calmer" only means something together with the goal; "also open Gmail" does not."""
    return request if _JUST_SHOW.search(request) or wants_playing(request) else " ".join([goal.text, *goal.changes])


def changes(request: str) -> bool:
    return bool(_CHANGES.search(request.strip())) and len(request.split()) <= 14


def goes_on(request: str) -> bool:
    return bool(_GO_ON.fullmatch(request.strip()) or _NOD.fullmatch(request.strip()))


def nods(request: str) -> bool:
    return bool(_NOD.fullmatch(request.strip()))


def wants_playing(request: str) -> bool:
    return bool(_PLAY.search(request)) and not _NOT_MEDIA.search(request) and not negated(request)


def searched_youtube(steps: list[Step]) -> str:
    """What was searched on YouTube by the last step, or nothing."""
    if not steps or steps[-1].kind != "url":
        return ""
    url = urlsplit(steps[-1].text)
    return (parse_qs(url.query).get("search_query") or [""])[0] if (url.hostname or "").endswith("youtube.com") else ""


def wants_answer(request: str, steps: list[Step]) -> bool:
    """A question that so far only opened a page. The owner asked for an answer, not for something to read."""
    return bool(steps) and steps[-1].kind == "url" and bool(urlsplit(steps[-1].text).query) and bool(_WANTS_ANSWER.search(request)) and not (
        _JUST_SHOW.search(request) and not _AND_MORE.search(request))


def opened_only(request: str, steps: list[Step]) -> bool:
    """The last step opened a page or an app, and the request asked for more than that."""
    return bool(steps) and steps[-1].kind == "url" and (not _JUST_SHOW.search(request) or bool(_AND_MORE.search(request)))


def videos(snap: Snapshot) -> list[Element]:
    """The real videos in a list: links that say how long they are, and are not adverts or Shorts. Each once."""
    seen: dict[str, Element] = {}
    for e in snap.elements:
        if e.role == "link" and e.enabled and len(e.label) > 12 and _LENGTH.search(e.label) and not _AD.search(e.label):
            seen.setdefault(e.label, e)
    return list(seen.values())


def first_video(snap: Snapshot) -> Element | None:
    return next(iter(videos(snap)), None)


_NTH = re.compile(r"(?:please )?(?:play|click(?: on)?|open|start|watch) (?:on )?(?:the )?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|top)(?: (?:video|one|song|result|wala))?(?: on youtube)?|"
                  r"(pehl[aie]|dusr[aie]|doosr[aie]|teesr[aie]|chauth[aie])(?: wal[aie])? (?:video|gaana|gana|song|wala)(?: (?:chala\w*|play|baja\w*|laga\w*|khol\w*)(?: (?:do|kar\w*))?(?: do)?)?", re.I)
_PLACE = {"first": 0, "1st": 0, "top": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1}


def which_video(request: str) -> int | None:
    """0 for "play the first video", 1 for "dusra gaana chalao"."""
    m = _NTH.fullmatch(request.strip(" .!?।"))
    if not m:
        return None
    return _PLACE[m[1].lower()] if m[1] else {"p": 0, "d": 1, "t": 2, "c": 3}[m[2][0].lower()]


def video_name(label: str) -> str:
    name = _LENGTH.sub("", label).strip(" ,-|")
    return _VIDEO_SPLIT.split(name)[0].strip()[:70] or "it"


def player(snap: Snapshot) -> tuple[str, Element | None]:
    """"playing", "paused" or "" when no player is on screen, with its button."""
    for e in snap.elements:
        if e.role == "button" and (m := _PLAYER_BTN.match(e.label.strip())):
            return ("playing" if m[1].lower() == "pause" else "paused"), e
    return "", None
