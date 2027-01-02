# ruff: noqa: E501 (word lists read best as plain lines)
"""Stop, no and yes, however they are said, in English, Hindi and Hinglish. Asked before anything else, everywhere the same."""

from __future__ import annotations

import re

from prontus.hindi import SPELL, WORDS
from prontus.hinglish import HINDI

_SOFT = {"please", "plz", "pls", "arre", "are", "oye", "bhai", "yaar", "yar", "now", "it", "that", "this", "just", "ok", "okay", "hey", "abhi", "zara", "the", "everything", "sab",
         "i", "said", "karo", "kar", "do", "jao", "ja", "right", "there", "na", "ab"}
_STOP = {"stop", "ruko", "ruk", "rukja", "rukjao", "bas", "cancel", "abort", "wait", "halt", "enough", "roko", "rok"}
_NO = re.compile(r"\b(?:no|nope|nah|nahi|mat|don'?t|dont|do not|never|cancel|stop|not now|rehne|chhodo|ruko|bas)\b", re.I)
_YES = re.compile(r"(?:yes|yeah|yep|sure|haan|han|ha|ok|okay|do it|go ahead|proceed|send it|bhej do|kar ?do|haan karo|bilkul|theek hai)(?:[ ,]+(?:please|karo|kar do|do it|go ahead|sure|send it|bhej do))*", re.I)


def words(text: str) -> list[str]:
    out = [t.strip(".,!?;।\"'").lower() for t in text.split()]
    return [SPELL.get(w, w) for w in (WORDS.get(w) or HINDI.get(w, w) for w in out) if w]


def is_stop(text: str) -> bool:
    """"please stop", "ruko ruko", "band karo". Not "stop the video", which is about the video."""
    said = words(text)
    if not said or len(said) > 7:
        return False
    if " ".join(said) in {"band karo", "band kar do", "bas karo"}:
        return True
    left = [w for w in said if w not in _SOFT]
    return bool(left) and all(w in _STOP for w in left)


def is_no(text: str) -> bool:
    """While a question is open, any hint of a no is a no."""
    return bool(_NO.search(" ".join(words(text))))


_DEEDS = (r"delete|remove|erase|trash|discard|hata|mita|hatao|mitao|clear|replace|empty|uninstall", r"pay|buy|order|purchase|checkout|subscribe|book|khareed|khareedo|transfer|donate",
          r"shut|shutdown|restart|log ?out")
_WITH = r"it|this|that|them|all|everything|the|file|files|now|please|do|de|karo|kar|down|for|up|out|yes|haan"
_AGREE = r"yes|yeah|yep|haan|han|ha|sure|ok|okay|please|go|ahead|and|bilkul"


def is_yes_to(text: str, deed: str) -> bool:
    """A yes that says what it is for: "yes, delete it", "haan pay karo", or only the command, "delete it". For money and deletion a
    bare "yes" is not enough, and neither is a question or a sentence that only happens to have the word in it."""
    said = " ".join(words(text))
    about = " ".join(words(deed)) + " " + deed.lower()
    return "?" not in text and any(re.fullmatch(rf"(?:(?:{_AGREE}) )*(?:{k})(?: (?:{_WITH}|{k}))*", said) and re.search(rf"\b(?:{k})", about) for k in _DEEDS)


def is_yes(text: str) -> bool:
    return bool(_YES.fullmatch(" ".join(words(text)).strip())) and not is_no(text)


# Sharing the screen, see live.py
_IT = r"(?:my |the |this |your |meri |mera |apni |apna |ye |yeh )?"
SHARE = re.compile(rf"(?:please |can you |let me |let'?s |i want to |main )*(?:(?:start |begin |turn on |chalu karo )?(?:screen ?shar(?:e|ing)|sharing {_IT}screen)(?: mode)?(?: (?:start|on|shuru|chalu)?(?: ?(?:karo|kar do|kare|kardo))?)?|"
                   rf"share {_IT}(?:screen|window)(?: with (?:you|me|prontus|gemini))?|{_IT}screen (?:share|dekho aur baat) ?(?:karo|kar do|karna|karte hain|kare)?|"
                   rf"(?:look at|watch|see) {_IT}screen (?:and|while) (?:talk|we talk|i work|help me)(?: (?:to|with) me)?|(?:start |go )(?:a )?live(?: mode)?|live mode(?: on)?|watch me work)"
                   r"(?: (?:now|please|na|abhi))*[\s.!?]*", re.I)
UNSHARE = re.compile(rf"(?:please |ok(?:ay)? |ab )*(?:(?:stop|end|turn off|close|quit|band karo|bandh karo) (?:the |my )?(?:(?:screen ?)?shar(?:e|ing)(?: {_IT}screen)?|live(?: mode)?|watching(?: me| {_IT}screen)?)|"
                     r"(?:screen ?)?shar(?:e|ing) (?:band|bandh|off|stop|khatam)(?: (?:karo|kar do|kardo|kariye))?|live mode off)(?: (?:now|please|na|abhi|ab))*[\s.!]*", re.I)


_SHARES = re.compile(r"\b(?:share|sharing|shair|shear|sher|shere|chair)\b", re.I)
_SCREEN = re.compile(r"\b(?:screen|skreen|scream|screens|screan|window|desktop)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:screen ?shots?|whatsapp|zoom|meet|teams|slack|file|photo|pic|link|location|record\w*|don'?t|do not|never|mat|nahi|stop|band|bandh|end|off|close|quit|khatam|how|what|why|when|kaise|kya|kyun)\b", re.I)


def wants_share(text: str) -> bool:
    """"Share my screen", however it came through the microphone, and nothing else: not a screenshot, and not to somebody."""
    text = text.strip()
    if SHARE.fullmatch(text):
        return True
    if len(text.split()) > 8 or _ELSEWHERE.search(text):
        return False
    return bool(_SHARES.search(text) and _SCREEN.search(text) or re.fullmatch(r"(?:please |can you |ok(?:ay)? )*(?:start|begin|turn on|chalu karo) (?:the )?(?:screen )?shar(?:e|ing)[\s.!?]*", text, re.I))


def wants_whole(text: str) -> bool:
    return bool(re.search(r"\b(?:whole|entire|full|complete|poori|puri|pura|poora|sari|saari)\b", text, re.I))


CLEARS = re.compile(r"(?:please |ok(?:ay)? |ab )*(?:(?:clear|remove|hide|erase|wipe|delete|hata ?o|hata do|mita do|saaf karo) (?:(?:the|that|this|those|these|all|your|my|ye|yeh|wo|woh|sab|sari|saari) )*"
                    r"(?:arrows?|drawings?|marks?|circles?|pointers?|notes on (?:the |my )?screen|annotations?|overlays?|lines on (?:the |my )?screen|nishaan|teer)|(?:(?:ye|yeh|wo|woh|sab|sari|saari) )*(?:arrows?|drawings?|marks?|nishaan|teer) (?:hata ?o|hata do|mita do|saaf karo))"
                    r"(?: (?:from|on|off) (?:the |my )?screen)?(?: (?:now|please|na))*[\s.!?]*", re.I)


def ends_share(text: str) -> bool:
    text = text.strip()
    return bool(UNSHARE.fullmatch(text) or len(text.split()) <= 7 and re.search(r"\b(?:stop|end|close|band|bandh|off|khatam|quit)\b", text, re.I)
                and re.search(r"\b(?:screen ?)?shar(?:e|ing)\b", text, re.I) and not re.search(r"\b(?:don'?t|do not|mat|never)\b", text, re.I))


# How replies come: spoken as well, or only written
_PLEASE = r"(?: (?:please|now|from now on|by default|always|na|ab|abhi se))*[\s.!?]*"
SILENT = re.compile(r"(?:please |ok(?:ay)? |ab )*(?:(?:turn off|switch off|disable|stop|mute) (?:the |your )?(?:reply |response |replies |responses |voice |audio |speaking |talking |sound )*(?:audio|voice|repl(?:y|ies)|responses?|speaking|talking|speech)(?: (?:aloud|out loud))?|"
                    r"(?:only |just )?(?:reply|answer|respond|write)(?: to me)?(?: only| just)? (?:in|with|by) text(?: only)?|text only|(?:don'?t|do not) (?:speak|talk|read)(?: (?:your |the )?(?:replies|answers|responses))?(?: aloud| out loud)?|"
                    r"(?:bolna|awaaz|voice|audio) (?:band karo|band kar do|mat karo)|(?:sirf |bas )?(?:likh ke|likhkar|text (?:me|mein)) (?:batao|bolo|jawab do)|bolo mat|mat bolo)" + _PLEASE, re.I)
ALOUD = re.compile(r"(?:please |ok(?:ay)? |ab )*(?:(?:speak|say|read) (?:your |the )?(?:replies|answers|responses|it)(?: (?:aloud|out loud|to me))?|(?:reply|answer|respond|talk)(?: to me)? (?:with (?:your )?voice|aloud|out loud|by voice)|"
                   r"(?:turn on|switch on|enable) (?:the |your )?(?:reply |response |voice )*(?:audio|voice|replies|responses?|speech)|bol ?(?:ke|kar) (?:batao|jawab do)|(?:awaaz|voice) (?:chalu|on) karo)" + _PLEASE, re.I)
