"""Multi-branch task context graph and same-tab site-family routing.

Keeps separate bounded context branches per app/site task (e.g. YouTube/Creator Studio,
GitHub, Cursor, Gmail) so switching tasks neither bleeds unrelated context nor loses
the branch you were just on. Pure Python, zero AppKit, secrets masked.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from prontus.goal import _clean_note
from prontus.reflex import BROWSERS

MAX_BRANCHES = 8
MAX_STEPS = 6
MAX_NOTES = 4

# Canonical host -> site family (subdomains share the same browser tab/context branch).
_SITE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("youtube", re.compile(r"(?:^|\.)youtube\.com$|^youtu\.be$", re.I)),
    ("github", re.compile(r"(?:^|\.)github\.com$", re.I)),
    ("gmail", re.compile(r"^mail\.google\.com$", re.I)),
    ("google-docs", re.compile(r"^docs\.google\.com$", re.I)),
    ("google-sheets", re.compile(r"^sheets\.google\.com$", re.I)),
    ("google-drive", re.compile(r"^drive\.google\.com$", re.I)),
    ("google-calendar", re.compile(r"^calendar\.google\.com$", re.I)),
    ("notion", re.compile(r"(?:^|\.)notion\.(?:so|site)$", re.I)),
    ("figma", re.compile(r"(?:^|\.)figma\.com$", re.I)),
    ("x", re.compile(r"(?:^|\.)(?:x|twitter)\.com$", re.I)),
    ("linkedin", re.compile(r"(?:^|\.)linkedin\.com$", re.I)),
    ("reddit", re.compile(r"(?:^|\.)reddit\.com$", re.I)),
    ("amazon", re.compile(r"(?:^|\.)amazon\.(?:in|com|co\.uk)$", re.I)),
    ("netflix", re.compile(r"(?:^|\.)netflix\.com$", re.I)),
    ("spotify", re.compile(r"(?:^|\.)spotify\.com$", re.I)),
    ("slack", re.compile(r"(?:^|\.)slack\.com$", re.I)),
    ("chatgpt", re.compile(r"(?:^|\.)chatgpt\.com$", re.I)),
    ("claude", re.compile(r"(?:^|\.)claude\.ai$", re.I)),
)

_TITLE_FAMILIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("youtube", re.compile(r"\b(?:youtube|creator studio|yt studio)\b", re.I)),
    ("github", re.compile(r"\bgithub\b", re.I)),
    ("gmail", re.compile(r"\b(?:gmail|mail\.google)\b", re.I)),
    ("google-docs", re.compile(r"\bgoogle docs\b", re.I)),
    ("google-sheets", re.compile(r"\bgoogle sheets\b", re.I)),
    ("google-drive", re.compile(r"\bgoogle drive\b", re.I)),
    ("google-calendar", re.compile(r"\bgoogle calendar\b", re.I)),
    ("notion", re.compile(r"\bnotion\b", re.I)),
    ("figma", re.compile(r"\bfigma\b", re.I)),
    ("x", re.compile(r"(?:^|\s[-|–]\s)(?:x|twitter)\b|\bon x\b", re.I)),
    ("linkedin", re.compile(r"\blinkedin\b", re.I)),
    ("reddit", re.compile(r"\breddit\b", re.I)),
    ("amazon", re.compile(r"\bamazon\b", re.I)),
    ("netflix", re.compile(r"\bnetflix\b", re.I)),
    ("spotify", re.compile(r"\bspotify\b", re.I)),
    ("slack", re.compile(r"\bslack\b", re.I)),
    ("chatgpt", re.compile(r"\bchatgpt\b", re.I)),
    ("claude", re.compile(r"\bclaude\b", re.I)),
)

_TITLE_PARTS = re.compile(r"\s+[-–—|·/]\s+")
_NEW_TAB = re.compile(r"\b(?:new tab|another tab|separate tab|naye tab|new window)\b", re.I)
_SAME_TAB = re.compile(r"\b(?:same tab|this tab|current tab|isi tab)\b", re.I)
_CROSS_REF = re.compile(
    r"\b(?:that|those|earlier|previous|other tab|other app|paste (?:it|that)|send (?:it|that)|"
    r"from (?:youtube|github|gmail|slack|notes|cursor|chrome|safari|before)|wahi|pehle)\b",
    re.I,
)
_TASKS_Q = re.compile(
    r"(?:what (?:tasks|tabs|branches|contexts)(?: are)?(?: open| active)?|"
    r"open tasks|active tasks|list tasks|kaunse tasks|kya kya khula hai)",
    re.I,
)


def site_family(text: str) -> str:
    """Return canonical site family for a URL or browser window title, or ''."""
    raw = (text or "").strip()
    if not raw:
        return ""
    if "://" in raw or raw.startswith("www."):
        host = urlsplit(raw if "://" in raw else f"https://{raw}").hostname or ""
        for family, pattern in _SITE_PATTERNS:
            if pattern.search(host):
                return family
        return host.removeprefix("www.").lower() if host else ""
    for family, pattern in _TITLE_FAMILIES:
        if pattern.search(raw):
            return family
    return ""


def same_site_tab(app: str, title: str, target_url: str) -> bool:
    """True when `target_url` belongs to the same site family already open in the front browser tab."""
    if app.lower() not in BROWSERS:
        return False
    target = site_family(target_url)
    if not target:
        return False
    # Only what the tab shows now, and only the site's own name at the end: a document about GitHub is not GitHub.
    parts = [p for p in _TITLE_PARTS.split(title.strip()) if p and p.lower() not in BROWSERS]
    current = site_family(parts[-1]) if parts else ""
    return bool(current and current == target)


def wants_new_tab(request: str) -> bool:
    return bool(_NEW_TAB.search(request))


def wants_same_tab(request: str) -> bool:
    return bool(_SAME_TAB.search(request))


def asks_open_tasks(request: str) -> bool:
    return bool(_TASKS_Q.fullmatch(request.strip(" .!?।")))


def should_use_same_tab(request: str, app: str, title: str, target_url: str) -> bool:
    """Decide whether a URL step should reuse the active browser tab instead of opening a new tab."""
    if app.lower() not in BROWSERS or wants_new_tab(request):
        return False
    if wants_same_tab(request):
        return True
    return same_site_tab(app, title, target_url)


@dataclass
class ContextBranch:
    id: str
    app: str
    site: str = ""
    title: str = ""
    url: str = ""
    parent_id: str = ""
    goal_text: str = ""
    notes: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    last_at: float = field(default_factory=time.monotonic)

    @property
    def label(self) -> str:
        return self.site or self.app or self.id

    def touch(self, title: str = "", url: str = "") -> None:
        if title:
            self.title = _clean_note(title, 80)
        if url:
            self.url = _clean_note(url, 200)
        self.last_at = time.monotonic()

    def add_step(self, text: str) -> None:
        item = _clean_note(text, 100)
        if not item:
            return
        self.steps.append(item)
        if len(self.steps) > MAX_STEPS:
            del self.steps[:-MAX_STEPS]

    def add_note(self, text: str) -> None:
        item = _clean_note(text, 140)
        if not item:
            return
        if item in self.notes:
            self.notes.remove(item)
        self.notes.append(item)
        if len(self.notes) > MAX_NOTES:
            del self.notes[:-MAX_NOTES]

    def summary(self) -> str:
        bits = [f"{self.label}"]
        if self.title and self.title.lower() != self.label.lower():
            bits.append(f"({self.title[:50]})")
        if self.notes:
            bits.append("last: " + self.notes[-1][:80])
        elif self.steps:
            bits.append("did: " + self.steps[-1][:80])
        return " ".join(bits)


class ContextGraph:
    """Bounded LRU graph of parallel task contexts keyed by app or browser site family."""

    def __init__(self, max_branches: int = MAX_BRANCHES) -> None:
        self._max = max_branches
        self.branches: dict[str, ContextBranch] = {}
        self.active_id: str = ""

    def _key_for(self, app: str, title: str, url: str = "") -> tuple[str, str]:
        if url and (fam := site_family(url)):
            return f"site:{fam}", fam
        if app.lower() in BROWSERS:
            fam = site_family(title)
            if fam:
                return f"site:{fam}", fam
        return f"app:{app or 'Mac'}", ""

    @property
    def active(self) -> ContextBranch | None:
        return self.branches.get(self.active_id)

    def route(self, request: str, app: str, title: str = "", target_url: str = "") -> tuple[ContextBranch, str]:
        """Classify request into 'same_tab', 'continue', 'switch', or 'branch' and update active node."""
        prev = self.active
        key, fam = self._key_for(app, title, target_url)
        if key in self.branches and target_url and app.lower() in BROWSERS and same_site_tab(app, title, target_url):
            mode = "same_tab"
        elif key == self.active_id and key in self.branches:
            mode = "continue"
        elif key in self.branches:
            mode = "switch"
        else:
            mode = "branch"

        if key in self.branches:
            branch = self.branches[key]
            branch.touch(title=title, url=target_url)
        else:
            branch = ContextBranch(
                id=key,
                app=app,
                site=fam,
                title=_clean_note(title, 80),
                url=_clean_note(target_url, 200),
                parent_id=prev.id if prev is not None else "",
                goal_text=_clean_note(request, 120),
            )
            self.branches[key] = branch
            if prev is not None and prev.id != key:
                if key not in prev.related:
                    prev.related = [*prev.related[-3:], key]
                if prev.id not in branch.related:
                    branch.related = [*branch.related[-3:], prev.id]
            self._trim()

        if mode in {"continue", "same_tab"} and request.strip():
            branch.goal_text = _clean_note(request, 120)
        self.active_id = key
        return branch, mode

    def _trim(self) -> None:
        while len(self.branches) > self._max:
            oldest = min(
                (bid for bid in self.branches if bid != self.active_id),
                key=lambda bid: self.branches[bid].last_at,
                default=None,
            )
            if oldest is None:
                break
            del self.branches[oldest]

    def record(self, steps: list, reply: str, app: str, title: str = "") -> None:
        url = next((s.text for s in reversed(steps) if getattr(s, "kind", "") == "url" and s.text), "")
        if url or app:
            branch, _ = self.route("", app, title, target_url=url)
        else:
            branch = self.active
        if branch is None:
            return
        for s in steps:
            if getattr(s, "kind", "") != "wait":
                branch.add_step(s.describe())
        if reply:
            branch.add_note(reply)
        branch.touch(title=title, url=url)

    def context_lines(self, request: str, app: str, title: str = "") -> list[str]:
        """Tight branch-scoped context for the planner; shares sibling summaries only when referenced."""
        branch = self.active
        if branch is None:
            return []
        key, _ = self._key_for(app, title)
        if key != branch.id and key in self.branches:
            branch = self.branches[key]
        lines = [f"Context branch [{branch.label}]: {branch.summary()}"]
        if branch.steps:
            lines.append(f"  branch steps: {'; '.join(branch.steps[-4:])}")
        if _CROSS_REF.search(request):
            siblings = [
                b.summary()
                for bid, b in sorted(self.branches.items(), key=lambda kv: kv[1].last_at, reverse=True)
                if bid != branch.id
            ][:3]
            if siblings:
                lines.append("  other active branches: " + " | ".join(siblings))
        return lines

    def overview(self) -> str:
        """One-line summary of open task branches for side status queries."""
        if not self.branches:
            return "No active task branches yet."
        ordered = sorted(self.branches.values(), key=lambda b: b.last_at, reverse=True)
        labels = [f"{b.label} (active)" if b.id == self.active_id else b.label for b in ordered[:5]]
        return "Tasks: " + ", ".join(labels) + "."
