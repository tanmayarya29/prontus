"""Tier 1: turn everyday commands into steps with no model, in well under a millisecond.

A reflex must be *certain*. Anything it cannot fully account for returns None and goes to the next tier,
because a fast wrong click costs far more than a slow right one.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import quote_plus

from rapidfuzz import fuzz, process

from prontus import match, scene, system
from prontus.pc.keys import native
from prontus.types import Element, Snapshot, Step

BROWSERS = {"safari", "google chrome", "arc", "firefox", "brave browser", "microsoft edge", "chromium", "opera",
            "vivaldi", "zen", "dia", "comet", "chatgpt atlas"}

_SAID_ANYWAY = {"ok", "okay", "yes", "no", "next", "done", "continue", "sure", "allow", "accept", "agree", "back", "haan", "nahi", "right", "good", "fine", "please"}
SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "github": "https://github.com", "linkedin": "https://www.linkedin.com", "reddit": "https://www.reddit.com",
    "twitter": "https://x.com", "x": "https://x.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "google docs": "https://docs.google.com", "google drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com", "google sheets": "https://sheets.google.com",
    "google maps": "https://www.google.com/maps", "stack overflow": "https://stackoverflow.com",
    "leetcode": "https://leetcode.com", "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "netflix": "https://www.netflix.com", "flipkart": "https://www.flipkart.com", "wikipedia": "https://en.wikipedia.org",
    "spotify": "https://open.spotify.com", "notion": "https://www.notion.so", "gemini": "https://gemini.google.com",
    "perplexity": "https://www.perplexity.ai", "google photos": "https://photos.google.com", "google meet": "https://meet.google.com",
    "hotstar": "https://www.hotstar.com", "irctc": "https://www.irctc.co.in", "swiggy": "https://www.swiggy.com", "zomato": "https://www.zomato.com", "amazon": "https://www.amazon.in", "whatsapp web": "https://web.whatsapp.com",
    "youtube studio": "https://studio.youtube.com", "creator studio": "https://studio.youtube.com", "yt studio": "https://studio.youtube.com",
    "youtube subscriptions": "https://www.youtube.com/feed/subscriptions", "youtube history": "https://www.youtube.com/feed/history",
    "watch later": "https://www.youtube.com/playlist?list=WL",
    "github pulls": "https://github.com/pulls", "pull requests": "https://github.com/pulls", "my prs": "https://github.com/pulls",
    "github issues": "https://github.com/issues", "my issues": "https://github.com/issues",
    "github notifications": "https://github.com/notifications",
    "gmail inbox": "https://mail.google.com/mail/u/0/#inbox", "gmail drafts": "https://mail.google.com/mail/u/0/#drafts",
    "gmail sent": "https://mail.google.com/mail/u/0/#sent",
}
CONTEXT_PAGES = {
    "youtube": {
        "studio": "https://studio.youtube.com",
        "my channel": "https://studio.youtube.com",
        "channel": "https://studio.youtube.com",
        "analytics": "https://studio.youtube.com",
        "upload video": "https://studio.youtube.com",
        "subscriptions": "https://www.youtube.com/feed/subscriptions",
        "history": "https://www.youtube.com/feed/history",
        "watch history": "https://www.youtube.com/feed/history",
        "library": "https://www.youtube.com/feed/library",
    },
    "github": {
        "issues": "https://github.com/issues",
        "notifications": "https://github.com/notifications",
        "pulls": "https://github.com/pulls",
    },
    "gmail": {
        "inbox": "https://mail.google.com/mail/u/0/#inbox",
        "drafts": "https://mail.google.com/mail/u/0/#drafts",
        "sent": "https://mail.google.com/mail/u/0/#sent",
        "sent mail": "https://mail.google.com/mail/u/0/#sent",
    },
}
SEARCH = {
    "google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
    "github": "https://github.com/search?q=", "amazon": "https://www.amazon.in/s?k=",
    "flipkart": "https://www.flipkart.com/search?q=", "reddit": "https://www.reddit.com/search/?q=",
    "linkedin": "https://www.linkedin.com/search/results/all/?keywords=", "netflix": "https://www.netflix.com/search?q=",
    "google images": "https://www.google.com/search?tbm=isch&q=", "twitter": "https://x.com/search?q=",
    "stack overflow": "https://stackoverflow.com/search?q=", "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "maps": "https://www.google.com/maps/search/", "google maps": "https://www.google.com/maps/search/",
}
HOTKEYS = {
    r"copy( (that|this|it))?": "cmd+c", r"paste( (that|this|it))?": "cmd+v", r"cut( (that|this|it))?": "cmd+x",
    r"undo( (that|this|it))?": "cmd+z", r"redo( (that|this|it))?": "cmd+shift+z", r"select (all|everything)": "cmd+a",
    r"save( (that|this|it|the file|file))?": "cmd+s", r"print( (that|this|it))?": "cmd+p",
    r"(open |show )?find( bar)?": "cmd+f", r"(open )?(a )?new window": "cmd+n",
    r"close (this |the )?(window|tab)": "cmd+w", r"minimi[sz]e( (this|the|it))?( window)?": "cmd+m",
    r"hide (this|the|it)( app| window)?": "cmd+h", r"(toggle |go |make it |enter )?full ?screen": "cmd+ctrl+f",
    r"zoom in": "cmd+=", r"zoom out": "cmd+-", r"(actual size|reset zoom)": "cmd+0",
    r"(open )?spotlight": "cmd+space", r"(show|go to)( me)?( the| my)? desktop": "fn+f11", r"(show|see)( me)?( all)?( the| my)?( open)? windows": "ctrl+up",
    r"(quit|exit)( (this|the|it))?( app| application)?": "cmd+q", r"(force quit|force quit an app)": "cmd+alt+escape", r"(open |show )?emojis?( picker)?": "cmd+ctrl+space", r"(press |hit )?(enter|return)": "return", r"(press |hit )?escape": "escape",
    r"switch (app|apps|application)": "cmd+tab", r"(open )?(the )?app settings|(open )?(the )?preferences": "cmd+,",
}
BROWSER_HOTKEYS = {
    r"(open )?(a )?new tab": "cmd+t", r"(re ?open|restore)( the)?( last| closed)*( tab)": "cmd+shift+t",
    r"(go )?back": "cmd+[", r"(go )?forward": "cmd+]", r"(reload|refresh)( (the |this )?page)?": "cmd+r",
    r"next tab": "ctrl+tab", r"(previous|prev|last) tab": "ctrl+shift+tab",
    r"(focus |go to )?(the )?(address|url) bar": "cmd+l", r"(show |open )?(the |my )?(browsing )?history": "cmd+y",
    r"(open )?(a )?(new )?(incognito|private)( window| tab| mode)?": "cmd+shift+n", r"bookmark( (this|it))?( page)?": "cmd+d",
    r"(open )?(the )?last tab": "cmd+9", r"(open )?(the )?first tab": "cmd+1",
}
KEY_ALIASES = {
    "command": "cmd", "control": "ctrl", "option": "alt", "opt": "alt", "enter": "return", "esc": "escape",
    "backspace": "delete", "spacebar": "space", "page up": "pageup", "page down": "pagedown",
    "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right",
}
MODIFIERS = {"cmd", "ctrl", "alt", "shift", "fn"}
NAMED_KEYS = {"return", "tab", "space", "delete", "escape", "up", "down", "left", "right", "home", "end", "pageup",
              "pagedown", "forwarddelete", *(f"f{n}" for n in range(1, 13))}
NUMBERS = {"once": 1, "one": 1, "twice": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10}
SITE_ALIASES = {"insta": "instagram", "fb": "facebook", "yt": "youtube", "wiki": "wikipedia", "gpt": "chatgpt", "chat gpt": "chatgpt", "maps": "google maps",
                "drive": "google drive", "docs": "google docs", "sheets": "google sheets", "gmaps": "google maps", "amazon.in": "amazon"}
APP_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code", "system preferences": "system settings",
               "zoom": "zoom.us", "teams": "microsoft teams", "outlook": "microsoft outlook", "edge": "microsoft edge", "crome": "google chrome",
               "word": "microsoft word", "excel": "microsoft excel", "powerpoint": "microsoft powerpoint"}

_LEAD = re.compile(
    r"^(?:(?:please|could you|can you|would you|will you|now|just|okay|ok|so|um|uh|hmm|well|actually|maybe|kindly|quickly|"
    r"i want (?:you )?to|i need (?:you )?to|go ahead and|let'?s)[ ,]+)+", re.I)
_TAIL = re.compile(r"(?:[ ,]+(?:please|for me|thanks|thank you|now|right now|quickly|real quick|once|will you|can you))+$", re.I)
_DOMAIN = re.compile(r"^(?:https?://)?(?:[\w-]+\.)+(?:com|org|net|io|ai|dev|app|in|co|edu|gov|me|xyz|tech|info)(?:/\S*)?$", re.I)
_SPLIT = re.compile(r"\s*(?:,\s*(?:and\s+)?then\s+|\s+and\s+then\s+|\s+then\s+|\s*;\s*|,\s+and\s+|,\s+|\s+and\s+)", re.I)


# "type hello then tell me what it says" holds a second request, so it is not all dictation.
_SECOND_REQUEST = re.compile(
    r"(?:,|;|\band\b|\bthen\b)\s+(?:then\s+)?(?:please\s+)?(?:click|press|hit|tap|open|scroll|tell|show|send|save|close|delete|remove|"
    r"undo|redo|copy|paste|select|go|search|find|submit|switch|reply|buy|play|add|make|create|read|download|move|use)\b", re.I)


_DICTATION = re.compile(r"(?:^|(?:,|;|\band\b|\bthen\b)\s+(?:then\s+)?)(type|dictate)(?: in| out)?(?::\s*|\s+)(.+)$", re.I | re.S)
_CLICKS = {"button", "link", "tab", "checkbox", "menuitem", "radio", "popup", "row", "cell", "image"}


# "type an apology to Ravi" asks for one to be written. The words themselves are not the apology.
_TO_WRITE = re.compile(r"^an? (?:[\w'-]+ ){0,3}?(?:e-?mail|mail|apology|reply|letter|poem|story|essay|note|message|paragraph|caption|joke) (?:to (?!self\b|all\b)|about|saying|asking|telling)\b", re.I)
# Something of theirs, or on this Mac: not a song to look up.
_NOT_A_SONG = re.compile(r"(?:my|a|an)\b|the (?:recording|voice|memo|audio|file|game)\b", re.I)


def clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip().strip(".!").strip()
    previous = None
    while previous != text:
        previous = text
        text = _TAIL.sub("", _LEAD.sub("", text)).strip()
    return text


def parse_keys(spoken: str) -> str | None:
    """'command shift t' -> 'cmd+shift+t'. None if any word is not a key."""
    spoken = spoken.lower().strip()
    for alias in ("page up", "page down", "up arrow", "down arrow", "left arrow", "right arrow"):
        spoken = spoken.replace(alias, KEY_ALIASES[alias])
    parts = [p for p in re.split(r"[\s+]+|(?<=\w)-(?=\w)", spoken) if p and p not in {"the", "key", "plus", "and"}]
    keys = [KEY_ALIASES.get(p, p) for p in parts]
    if not keys:
        return None
    *mods, last = keys
    if any(m not in MODIFIERS for m in mods) or last in MODIFIERS:
        return None
    if last not in NAMED_KEYS and len(last) != 1:
        return None
    # One spelling per shortcut, so the safety gate cannot be passed by saying "shift command d".
    return "+".join([*(m for m in ("cmd", "ctrl", "alt", "shift", "fn") if m in mods), last])


def _here(snap: Snapshot) -> str:
    """The site in front, if it is one with a search of its own. "Search for Tum Hi Ho" on YouTube means on YouTube."""
    if snap.app.lower() in {"youtube", "netflix"}:
        return snap.app.lower()
    title = snap.title.lower()
    if snap.app.lower() not in BROWSERS or "google search" in title:
        return ""
    return next((s for s in ("youtube", "amazon", "flipkart", "netflix", "github", "reddit", "wikipedia")
                 if re.search(rf"(?:^|[-|:–] ?|\) ){s}(?:$|\.| [-|–])|^{s}\b", title)), "")


class Reflex:
    def __init__(self, apps: list[str], meant: Callable[[str], str | None] = lambda spoken: None):
        self._meant = meant  # "my browser" -> "Google Chrome"
        self._apps = {match.norm(a): a for a in apps}

    def app_named(self, spoken: str) -> str | None:
        name = re.sub(r"^(the|my) | (app|application)$", "", match.norm(spoken))
        name = name if name in self._apps else APP_ALIASES.get(name, name)
        if name in self._apps:
            return self._apps[name]
        # "chrome" -> "Google Chrome": the last words of one app only. First words mislead: "time" is not Time Machine.
        if kind := self._meant(name):
            return kind
        contains = [a for n, a in self._apps.items() if n.endswith(" " + name)]
        if len(contains) == 1 and len(name) >= 3:
            return contains[0]
        best = process.extractOne(name, self._apps.keys(), scorer=fuzz.ratio, score_cutoff=88)
        return self._apps[best[0]] if best and len(name) >= 4 else None

    @staticmethod
    def _aimed(name: str, places: set[str], snap: Snapshot) -> Step | None:
        """The control of that name at the place they said, such as "the download button on the right"."""
        window = scene.frame(snap)
        if window is None:
            return None
        same = [e for e in snap.elements if e.enabled and e.label and e.role in _CLICKS and fuzz.ratio(e.label.lower(), name.lower()) >= 88]
        hit = scene.pick(same, places, window)
        return Step("click", label=hit.label, role=hit.role, id=hit.id) if hit else None

    def parse(self, text: str, snap: Snapshot, menu: list[Element] | None = None) -> list[Step] | None:
        """Steps for the whole request, or None. Never a partial answer."""
        masked, quotes = _mask_quotes(_LEAD.sub("", text.strip()))
        if m := _DICTATION.search(masked):
            return self._dictation(m, quotes, snap, menu)
        text = clean(text)
        if not text:
            return None
        masked, quotes = _mask_quotes(text)
        pieces = [p for p in _SPLIT.split(masked) if p and p.strip()]
        if len(pieces) > 1:
            steps: list[Step] = []
            opened = ""
            for piece in pieces:
                # Later pieces run in the app an earlier piece opened, whose controls we cannot see yet.
                view = Snapshot(app=opened) if opened else snap
                one = self._one(clean(_unmask(piece, quotes)), view, [] if opened else (menu or []), bool(opened), True)
                if one is None and steps and steps[-1].kind == "open" and (app := self.app_named(clean(_unmask(piece, quotes)))):
                    one = [Step("open", text=app)]  # "open Notes and Calendar"
                if one is None:
                    break
                steps += one
                if one[-1].kind == "open":
                    opened = one[-1].text
                elif one[-1].kind == "url":
                    opened = "safari"
            else:
                return steps
        return self._one(text, snap, menu or [], False)

    def _dictation(self, m: re.Match, quotes: list[str], snap: Snapshot, menu: list[Element] | None) -> list[Step] | None:
        """Everything after "type" is the speaker's own text. Only a key press at the very end, or anything after a
        closing quote, is a command again."""
        steps = self.parse(_unmask(m.string[: m.start()], quotes), snap, menu) if m.start() else []
        if steps is None:
            return None
        if steps and steps[-1].kind in {"open", "url"}:  # what follows happens there, not on the screen we can see
            snap, menu = Snapshot(steps[-1].text if steps[-1].kind == "open" else "safari"), None
        rest, after = m[2], []
        if quoted := re.match(r"^\x00(\d+)\x00(.*)$", rest, re.S):
            tail = re.sub(r"^\s*(?:,|and|then|\s)+", "", quoted[2]).strip(" .")
            if tail and (after := self.parse(_unmask(tail, quotes), snap, menu)) is None:
                return None
            return [*steps, Step("type", text=_unquote(quotes[int(quoted[1])])), *after]
        if _TO_WRITE.match(rest):
            return None
        ends_in_key = re.compile(r"^(.+?)(?:,|\s)\s*(?:and then|then|and)?\s*(?:press|hit) ((?:the )?[\w +-]+?)\.?$", re.I | re.S)
        while tail := ends_in_key.match(rest):
            keys = parse_keys(tail[2])
            if not keys:
                break
            rest, after = tail[1].rstrip(" ,"), [Step("press", keys=native(keys)), *after]
        if _SECOND_REQUEST.search(rest):
            return None
        return [*steps, Step("type", text=_unmask(rest, quotes)), *after]

    def _one(self, text: str, snap: Snapshot, menu: list[Element], later: bool,
             compound: bool = False) -> list[Step] | None:
        low = text.lower()
        browser = snap.app.lower() in BROWSERS

        if m := re.match(r"^write [\"“'](.+)[\"”']$", text, re.I | re.S):
            return [Step("type", text=m[1])]

        if command := system.parse(low):
            return [Step("system", text=command)]
        for pattern, keys in HOTKEYS.items():
            if re.fullmatch(pattern, low):
                return [Step("press", keys=native(keys))]
        if browser:
            for pattern, keys in BROWSER_HOTKEYS.items():
                if re.fullmatch(pattern, low):
                    return [Step("press", keys=native(keys))]

        if (m := re.fullmatch(r"(?:press|hit|push)(?: the)? (.+?)(?: (once|twice|\w+) times?| (twice))?", low)) and (
            keys := parse_keys(m[1])
        ):
            count = m[2] or m[3] or "once"
            times = int(count) if count.isdigit() else NUMBERS.get(count, 0)
            return [Step("press", keys=native(keys))] * times if 1 <= times <= 30 else None

        if m := re.fullmatch(r"(?:keep )?scroll(?:ing)?(?: (up|down|left|right))?(?: (?:to )?(?:the )?(top|bottom))?"
                             r"(?: (a (?:little|bit)(?: more| bit)?|a lot|more|again|slightly|\d+))?", low):
            if m[2]:
                return [Step("press", keys="cmd+up" if m[2] == "top" else "cmd+down")]
            size = m[3] or ""
            amount = int(size) if size.isdigit() else 2 if "little" in size or "bit" in size or size == "slightly" else (
                20 if "lot" in size else 6)
            return [Step("scroll", direction=m[1] or "down", amount=min(amount, 50))]
        if m := re.fullmatch(r"go to (?:the )?(top|bottom)(?: of (?:the |this )?page)?", low):
            return [Step("press", keys="cmd+up" if m[1] == "top" else "cmd+down")]

        if low.startswith("play ") and match.norm(low[5:]) in self._apps:
            return None  # "play chess" is the game on this Mac

        if search := self._search(text, low, browser, _here(snap) if not later else ""):
            return search

        if m := re.fullmatch(r"(open|launch|start|switch to|go to|bring up|show me|visit|show|get me|take me to|run)(?: up)? (.+)", text, re.I):
            verb, name = m[1].lower(), m[2].strip()
            low_name = match.norm(name)
            if low_name in {"settings", "the settings"} and "system settings" in self._apps:
                return [Step("open", text=self._apps["system settings"])]
            if low_name not in self._apps:
                low_name = SITE_ALIASES.get(low_name, low_name)
            if low_name.endswith(".app") and (app := self.app_named(low_name[:-4])):
                return [Step("open", text=app)]
            if _DOMAIN.match(name):
                return [Step("url", text=name if "://" in name else f"https://{name}")]
            # An exact app name wins, then a well-known site, then a close app name: "google" is not Google Chrome.
            if low_name in SITES and low_name not in self._apps and verb != "run":
                return [Step("url", text=SITES[low_name])]
            if browser and not later and verb != "run":
                site = _here(snap)
                if not site and "gmail" in snap.title.lower():
                    site = "gmail"
                if site and (sub_url := CONTEXT_PAGES.get(site, {}).get(low_name)):
                    return [Step("url", text=sub_url)]
            app = self.app_named(name) if verb not in {"show me", "show", "get me"} else None
            if app and browser and verb == "go to" and not later:
                # On a web page, "go to contacts" more likely means its Contacts link. Look at the page first.
                if not snap.elements:
                    return None
                if hit := self._target(name, snap, []):
                    return [hit]
            if app is None and verb == "take me to":
                return None
            if app:
                return [Step("open", text=app)]
            if verb == "open" and not later and (hit := self._target(name, snap, menu)):
                return [hit]

        if (m := re.fullmatch(r"(?:quit|exit|close|kill) (?:the )?(.+?)(?: app)?", text, re.I)) and (app := self.app_named(m[1])):
            here = snap.app == app
            return [*([] if here else [Step("open", text=app)]), Step("press", keys="cmd+q")]
        if (m := re.fullmatch(r"(?:write|type|note|add|put) (.+) (?:in|into|to|on) (?:my |the |a )?(.+?)(?: app)?", text, re.I | re.S)) and (
                app := self.app_named(m[2])) and not re.search(r"\b(this|that|it|about|short|poem|email|letter|essay|list|summary|price)\b", m[1], re.I):
            fresh = [Step("press", keys="cmd+n"), Step("wait", seconds=0.4)] if app in {"Notes", "Reminders", "TextEdit"} else []
            return [Step("open", text=app), *fresh, Step("type", text=_unquote(m[1]))]
        if re.fullmatch(r"(?:clear|empty) (?:the |this )?(?:field|text|box|text box)", low) and snap.focused and snap.focused.role == "field":
            return [Step("press", keys="cmd+a"), Step("press", keys="delete")]
        if re.fullmatch(r"empty (?:the |my )?(?:trash|bin)", low) and "Finder" in self._apps.values():
            return [Step("open", text="Finder"), Step("press", keys="cmd+shift+delete")]

        if m := re.fullmatch(r"(double[ -]?click|right[ -]?click|click|tap|press|select|choose|hit)(?: on)? (.+)", text, re.I):
            verb = m[1].lower().replace("-", " ")
            kind = "double_click" if verb.startswith("double") else "right_click" if verb.startswith("right") else "click"
            if later:
                # Resolved by name once the app has opened; the engine waits for it to appear.
                return [Step(kind, label=m[2])] if verb not in {"press", "hit"} else None
            if (aimed := scene.aim(m[2])) and (hit := self._aimed(*aimed, snap)):
                return [hit.with_(kind=kind)]
            return [hit.with_(kind=kind)] if (hit := self._target(m[2], snap, menu)) else None

        asks_where = r"(?:show me |point (?:to|at) |highlight |find |where(?:'s| is) )(?:where )?(?:the )?(.+?)(?: is)?\??"
        if m := re.fullmatch(asks_where, text, re.I):
            hit = None if later else self._target(m[1], snap, [])
            return [hit.with_(kind="point")] if hit else None

        # A bare control name ("Save", "Export as PDF") counts only when it is an exact label and the whole request.
        # Inside a compound it could be the tail of dictated text: "type hello, world".
        # "ok", "yes" and "next" are said all day without meaning a button.
        if not later and not compound and len(low.split()) <= 5 and (snap.dialog or low not in _SAID_ANYWAY):
            hit = self._target(text, snap, menu)
            if hit and match.norm(hit.label) == match.norm(text):
                return [hit]
        return None

    @staticmethod
    def _search(text: str, low: str, browser: bool, here: str = "") -> list[Step] | None:
        if _SECOND_REQUEST.search(_mask_quotes(text)[0]):
            return None
        engines = "|".join(sorted(SEARCH, key=len, reverse=True))
        if m := re.fullmatch(rf"search ({engines}) for (.+)", text, re.I):
            return [Step("url", text=SEARCH[m[1].lower()] + quote_plus(_unquote(m[2])))]
        if m := re.fullmatch(rf"(?:search|look up|find|google)(?: for)? (.+) (?:on|in) ({engines})", text, re.I):
            return [Step("url", text=SEARCH[m[2].lower()] + quote_plus(_unquote(m[1])))]
        vague = r"\b(music|song|songs|video|this|that|it|next|previous|with|my playlist|one|first|second|third|last|another|other|else|something|anything|on (?!youtube)\w+)\b"
        if (m := re.fullmatch(r"play (?!(?:(?:on|in|from) )?you ?tube$)(.+?)(?: (?:song|video))?(?: on youtube)?", text, re.I)) and not re.search(vague, m[1], re.I) and not _NOT_A_SONG.match(m[1]):
            return [Step("url", text=SEARCH["youtube"] + quote_plus(_unquote(m[1])))]
        if m := re.fullmatch(r"(?:play|put on|listen to) (?:me )?(?:some |a |an )?((?!(?:this|that|the|it|other|another|something|anything|different|first|second|last|next|previous|my|our|some|music|song|songs|video)\b)[\w' ]+? (?:music|songs?|playlist|mix|beats|video))(?: (?:on|from|in) youtube)?", low):
            return [Step("url", text=SEARCH["youtube"] + quote_plus(m[1]))]
        if m := re.fullmatch(r"(?:what(?:'s| is) the |how(?:'s| is) the |check the )?weather(?: like)?(?: (?:today|tomorrow|now))?(?: (?:in|at|for) (.+))?", low):
            return [Step("url", text=SEARCH["google"] + quote_plus(f"weather {m[1] or ''}".strip()))]
        if m := re.fullmatch(r"(?:search|look|find)(?: me| for)? (?:for )?((?:cheap |best |good )?(?:flights?|hotels?|trains?|restaurants?|recipes?|jobs?|tickets?) .+)", text, re.I):
            return [Step("url", text=SEARCH["google"] + quote_plus(m[1]))]
        if low in SITES:
            return [Step("url", text=SITES[low])]
        if m := re.fullmatch(r"(?:google|search (?:the )?(?:web|internet|online) for) (.+)", text, re.I):
            return [Step("url", text=SEARCH["google"] + quote_plus(_unquote(m[1])))]
        if (browser or here) and (m := re.fullmatch(r"(?:search(?: for)?|look up|find) (.+)" if here else r"(?:search for|look up) (.+)", text, re.I)):
            return [Step("url", text=SEARCH[here or "google"] + quote_plus(_unquote(m[1])))]
        return None

    @staticmethod
    def _target(phrase: str, snap: Snapshot, menu: list[Element]) -> Step | None:
        # What is on the page comes before the buttons of the browser around it: "click on Asha" is the profile on Netflix.
        page = [e for e in snap.elements if e.page] if snap.app.lower() in BROWSERS else []
        element, reason = match.find(phrase, page) if page else (None, "missing")
        if element is None and reason == "missing":
            element, reason = match.find(phrase, snap.elements)
        if element is None and reason == "missing" and menu:
            element, reason = match.find(phrase, menu)
        if element is None:
            return None
        return Step("click", label=element.label, role=element.role)


def _mask_quotes(text: str) -> tuple[str, list[str]]:
    quotes: list[str] = []

    def keep(m: re.Match) -> str:
        quotes.append(m[0])
        return f"\x00{len(quotes) - 1}\x00"

    return re.sub(r"\"[^\"]*\"|“[^”]*”", keep, text), quotes


def _unmask(text: str, quotes: list[str]) -> str:
    return re.sub(r"\x00(\d+)\x00", lambda m: quotes[int(m[1])], text)


def _unquote(text: str) -> str:
    text = text.strip()
    return text[1:-1] if len(text) > 1 and text[0] in "\"“'" and text[-1] in "\"”'" else text
