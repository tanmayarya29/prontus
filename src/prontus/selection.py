"""Fast zero-model actions on text currently selected in the front window.

Only fires when `AXSelectedText` is non-empty (and never on password/secure fields,
checked by the engine). Pure Python with no AppKit dependency so it tests anywhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

from prontus.reflex import SEARCH
from prontus.types import Step

_COUNTS = re.compile(
    r"(?:please )?(?:word count|count (?:the )?words|how many words(?: (?:are )?(?:here|in this|is this))?|"
    r"character count|char count|count (?:the )?(?:characters|chars)|"
    r"how many (?:characters|chars)(?: (?:are )?(?:here|in this|is this))?|"
    r"(?:is(?:me|mein) )?kitne (?:shabd|words?|letters?|characters?)(?: hain)?|shabd gino|word count batao)",
    re.I,
)
_TRANSLATE = re.compile(
    r"(?:please )?(?:translate(?: this(?: text| selection)?| selected text| selection)?(?: (?:to|into|in) (hindi|english))?|"
    r"(?:ise|isko|yeh|ye) (hindi|english) (?:mein|me) translate (?:karo|kar do|kardo))",
    re.I,
)
_SEARCH = re.compile(
    r"(?:please )?(?:(?:search|google)(?: for)? (?:this|selected text|this selection|this text)(?: on google)?|"
    r"look this up(?: on google)?|(?:ise|isko) (?:google|search) (?:karo|kar do|kardo))",
    re.I,
)
_SAVE_NOTE = re.compile(
    r"(?:please )?(?:(?:save|add|put|copy) (?:this|selected text|this selection) (?:to|in|into) notes|"
    r"note this down|(?:ise|isko) notes (?:mein|me) save (?:karo|kar do|kardo))",
    re.I,
)
_REMIND = re.compile(
    r"(?:please )?(?:remind me about this|(?:add|set) (?:a )?reminder for this|reminder for this|"
    r"iska reminder (?:laga do|set karo|bana do)|mujhe iska yaad dilana)",
    re.I,
)
_DEVANAGARI = re.compile(r"[\u0900-\u097f]")


@dataclass(frozen=True, slots=True)
class SelectionAction:
    steps: list[Step]
    message: str = ""
    tier: str = "reflex"


def parse(request: str, selection: str, *, hindi: bool = False) -> SelectionAction | None:
    """Turn a short request referencing selected text into steps or an instant local answer."""
    selected = selection.strip()
    if not selected:
        return None
    text = " ".join(request.split()).strip(" .!?।")
    if not text:
        return None
    if _COUNTS.fullmatch(text):
        words = len(selected.split())
        chars = len(selected)
        msg = (
            f"{words} shabd, {chars} characters."
            if hindi
            else f"{words} {'word' if words == 1 else 'words'}, {chars} {'character' if chars == 1 else 'characters'}."
        )
        return SelectionAction(steps=[], message=msg, tier="answer")
    if m := _TRANSLATE.fullmatch(text):
        lang = (m[1] or m[2] or "").lower()
        if lang == "hindi":
            tl = "hi"
        elif lang == "english" or _DEVANAGARI.search(selected):
            tl = "en"
        else:
            tl = "hi" if hindi else "en"
        url = f"https://translate.google.com/?sl=auto&tl={tl}&text={quote_plus(selected[:1500])}"
        return SelectionAction(steps=[Step("url", text=url)])
    if _SEARCH.fullmatch(text):
        return SelectionAction(steps=[Step("url", text=SEARCH["google"] + quote_plus(selected[:300]))])
    if _SAVE_NOTE.fullmatch(text):
        return SelectionAction(
            steps=[
                Step("open", text="Notes"),
                Step("press", keys="cmd+n"),
                Step("wait", seconds=0.4),
                Step("type", text=selected[:3000]),
            ]
        )
    if _REMIND.fullmatch(text):
        return SelectionAction(steps=[Step("remind", text=selected[:120])])
    return None
