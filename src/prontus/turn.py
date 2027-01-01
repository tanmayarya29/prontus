# ruff: noqa: E501 (word lists read best as plain lines)
"""What a stretch of speech means for the talk that is going on.

That somebody has stopped speaking says little: "hmm" is complete and asks for nothing, and "no, not that" says enough before it is
finished. So two things are kept apart, as in the turn-taking models of 2026 (HiThink Turn, arXiv 2609.34096): whether more is coming, and
what the words want, given whether a task is running. It is worked out from the words in well under a millisecond, in English, Hindi and
both mixed, so it can be asked for every new word."""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import Enum

from rapidfuzz import fuzz


class Turn(Enum):
    NOISE = "noise"      # "umm"
    CHAT = "chat"        # talk that asks us for nothing
    NOD = "nod"          # "haan", "ok": go on as you are
    HOLD = "hold"        # "wait": stand still, but keep everything
    CHANGE = "change"    # "no, the blue one"
    MORE = "more"        # "and in bold", "with my resume"
    NEXT = "next"        # a request of its own, for afterwards
    REPLACE = "replace"  # "leave it, open Notes"
    SAME = "same"        # said again, because nothing seemed to happen


_FILL = r"(?:u+h+m*|u+m+|h+m+|e+r+m*|a+h+|mm+|you know|i think|kya kehte hain|kya bolte hain|हम्म|उम)"
_FILLERS = re.compile(rf"(?:^|(?<=[\s,])){_FILL}(?=[\s,.…]|$)[\s,.…]*", re.I)
_TRAILS = re.compile(rf"(?:\b{_FILL}|\b(?:matlab|basically|so|toh|woh|wo|aur woh|like|let me (?:see|think)|ek (?:sec|second|min|minute)|one sec|kya naam hai)|\.\.\.|…|,)\s*$", re.I)

_VERBS = (r"open|close|start|stop|quit|launch|go|scroll|click|tap|press|select|choose|type|write|search|find|look up|google|play|pause|turn|switch|set|make|create|send|reply|message|mail|email|call|remind|add|"
          r"save|copy|paste|move|rename|delete|remove|undo|take|book|schedule|draft|fill|submit|download|upload|install|draw|sketch|paint|translate|summari[sz]e|read|record|share|check|compare|put|change|"
          r"insert|bold|highlight|format|sort|filter|run|build|fix|edit|apply|log|sign|order|buy|show|minimi[sz]e|maximi[sz]e|zoom|refresh|reload|increase|decrease|mute|unmute|prepare|plan|attach|print|export|update|finish|do")
_POLITE = r"(?:(?:please|can you|could you|would you|will you|just|now|and|then|also|ok|okay|zara|bhai|yaar|aur|phir|i want you to|i need you to|mujhe|mere liye|haan|yes|yeah|so|let'?s)[\s,]+)*"
_ACTS = re.compile(rf"{_POLITE}(?:{_VERBS})\b", re.I)
_HINDI_ACTS = re.compile(r"\b(?:kholo|khol ?(?:do|dena|na)|kar ?(?:do|dena|dijiye)|karo|karna|likho|likh ?do|likhna|chalao|chala ?do|bajao|baja ?do|bhejo|bhej ?(?:do|dena)|dhundo|dhundh ?do|badhao|badha ?do|ghatao|lagao|laga ?do|banao|bana ?(?:do|dena)|"
                         r"hatao|hata ?do|bharo|bhar ?do|jao|dikhao|padho|roko|dalo|daal ?do|daalo|chuno|dabao|rakho|rakh ?do|badlo|badal ?do|mitao)\b(?:[\s,]*(?:na|yaar|please|bhai|abhi|jaldi))?[.!?।]?$", re.I)
_QUESTION = re.compile(rf"{_POLITE}(?:what|when|where|who|why|how|which|whose|is|are|am|was|were|does|did|do (?:i|you|we|they)|can i|should i|tell me|explain|describe|kya|kaun|kab|kahan|kaise|kyu|kyun|kitn[aei]|batao)\b", re.I)

_WAIT = re.compile(r"(?:(?:no|nahi|arre|oh|ok|okay|please|hey)[\s,]*)*(?:wait(?: wait)*(?: a (?:sec|second|minute|moment|bit))?|hold on|hang on|one (?:sec|second|minute|moment)|(?:just )?a (?:sec|second|minute|moment)|pause(?: it| that)?|"
                   r"ruk(?:o|na|iye|ja|jao)?(?: ruko)*(?: (?:jao|ja|zara|ek (?:sec|second|min|minute)|thoda))*|ek (?:sec|second|min|minute)(?: ruko)?|theh?ro|रुको|रुक जाओ)[\s,.!]*(?:please|yaar|bhai)?[\s.!]*", re.I)
_NODS = re.compile(r"(?:(?:ok|okay|accha|acha|achha|theek(?: hai)?|thik(?: hai)?|right|alright|fine|good|great|nice|perfect|cool|haan|han|ha|yes|yeah|yep|yup|sure|sahi(?: hai)?|badhiya|go on|go ahead|carry on|continue|keep going|chalo|"
                   r"aage badho|karte raho|thanks|thank you|shukriya|उम|हाँ|ठीक है)[\s.!,]*)+", re.I)
_DROPS = re.compile(r"^(?:no[\s,]+|nahi[\s,]+)?(?:leave (?:it|that)|forget (?:it|that|about it)|never ?mind|cancel (?:it|that)|drop (?:it|that)|chh?od(?:o|h do| do)?(?: isko| yeh?)?|rehne do|jaane do|instead of that)[\s,.]*(?:and|aur|just|bas)?[\s,]*", re.I)
_CORRECTS = re.compile(r"^(?:no+|nope|not|nahi+n?|na|mat|wrong|galat|actually|i mean(?:t)?|sorry|instead|rather|don'?t|arre|oops|matlab|undo that|नहीं|गलत)\b", re.I)
_ADDS = re.compile(r"^(?:and|also|aur|plus|but|lekin|with|without|in|on|at|for|from|to|by|using|under|over|about|only|just|before|after|make it|called|named|titled|except|including|then|phir|uske baad|bas|saath mein|"
                   r"subject|body|the (?:first|second|third|last|other|blue|red|green|big|small)|this one|that one|(?:first|second|third|last) one|pehla|dusra|doosra|teesra|aakhri|yeh? wala|woh? wala|bada|chhota|और)\b|"
                   r"\b(?:instead|as well|too|bhi|wala|wali|waala|ke saath|ke liye)[\s.!]*$", re.I)
# On the first words of these it is worth standing still, before the sentence is over.
_HOLDS = re.compile(r"^(?:no(?:pe)?[\s,]+(?!problem|worries|one\b|doubt)\w|no no|not (?:that|this|there|like)|nahi+n?[\s,]+\w|wait\b|hold on|hang on|stop\b|ruk\w*\b|galat|wrong\b|actually\b|arre nahi|don'?t\b|mat \w|leave it|forget it|chh?od\w*|rehne do|undo)", re.I)


def bare(text: str) -> str:
    """Without the sounds people make while they think."""
    return re.sub(r"\s{2,}", " ", _FILLERS.sub("", text.strip())).strip(" ,")


def asks(text: str) -> bool:
    """Whether it is a question."""
    return bool(_QUESTION.match(bare(text)))


def trails_off(text: str) -> bool:
    """They stopped to think: "open the umm", "bhejo Ravi ko aur woh"."""
    return bool(text.strip()) and bool(_TRAILS.search(text.strip()))


def does(text: str) -> bool:
    """Whether it asks for something to be done, rather than told."""
    text = bare(text)
    return bool(text) and not _QUESTION.match(text) and bool(_ACTS.match(text) or _HINDI_ACTS.search(text))


def worth_holding(partial: str) -> bool:
    return bool(_HOLDS.match(bare(partial)))


def sort(text: str, task: str = "") -> tuple[Turn, str]:
    """What these words are while `task` is running, and the words that matter in them."""
    text = bare(text)
    plain = text.strip(" .!?,।")
    if not plain:
        return Turn.NOISE, ""
    if _WAIT.fullmatch(plain):
        return Turn.HOLD, ""
    if _NODS.fullmatch(plain):
        return Turn.NOD, ""
    if (drop := _DROPS.match(text)) and does(rest := text[drop.end():]):
        return Turn.REPLACE, rest
    if task and len(plain.split()) > 1 and fuzz.token_sort_ratio(plain.lower(), task.lower()) >= 86:
        return Turn.SAME, text
    if _CORRECTS.match(text) and len(plain.split()) > 1:
        return Turn.CHANGE, text
    if _ADDS.search(text) and not (_QUESTION.match(text)) and len(plain.split()) <= 25 and (not does(text) or re.match(r"(?:and|also|aur|then|phir|uske baad|make it|और)\b", text, re.I)):
        return Turn.MORE, text
    return (Turn.NEXT if does(text) else Turn.CHAT), text


# ---- somebody who corrects themselves in the middle of a sentence

_REPAIR = re.compile(r"[\s,.]+(?:no+[\s,]+(?:wait|sorry|actually|no+)(?:[\s,]+(?:no+|wait))*|wait[\s,]+no+|nahi+n?[\s,]+nahi+n?(?:[\s,]+matlab)?|arre nahi+n?|nahi+n? matlab|scratch that|actually no|or rather|i mean(?:t)?|(?<=[,.] )sorry)[\s,.]+", re.I)
_WRITES = re.compile(rf"{_POLITE}(?:type|write|say|note down|dictate|likho|likh do|play|search|google)\b", re.I)
_NUMBER = r"\d+(?:[:.]\d+)?(?: ?(?:am|pm|baje|percent|%|minutes?|hours?))?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|ek|do|teen|chaar|paanch|chhe|saat|aath|nau|das"
_DAY = r"today|tomorrow|tonight|yesterday|aaj|kal|parso|monday|tuesday|wednesday|thursday|friday|saturday|sunday|somvaar|mangalvaar|budhvaar|guruvaar|shukravaar|shanivaar|ravivaar"
_TAIL = re.compile(rf"^(.*\b(?:to|in|on|at|for|from|with|of|into|ko|pe|par|mein|{_VERBS})\s+(?:the |my |a )?)(\S+(?: \S+){{0,2}})$", re.I)


# Said again because nothing seemed to happen. Only for what is the same done once or twice: "scroll down scroll down" means twice.
_TWICE_OVER = re.compile(r"(.{4,}?)[\s,.!?।;]+(?:(?:and|then|aur)[\s,]+)?\1[\s.!?।]*", re.I)
_ONCE_IS_ENOUGH = re.compile(rf"{_POLITE}(?:(?:yeah|yes|ok|okay)[\s,]+)?(?:open|launch|start|switch to|go to)\b|.*(?:\bkholo|\bkhol do|खोलो|खोल दो)$", re.I)


_ONE_MORE = re.compile(r"\b(?:new|another|next|previous|naya|nayi|agla|agli|pichla|pichli)\b|नया|नई|अगला|पिछला", re.I)


def once(text: str) -> str:
    """ "Open Chrome open Chrome" is "Open Chrome"."""
    if (m := _TWICE_OVER.fullmatch(text)) and _ONCE_IS_ENOUGH.match(m[1]) and not _ONE_MORE.search(m[1]):
        return m[1]
    return text


def settled(text: str, names: Iterable[str] = ()) -> str:
    """ "Open Chrome, no no, Safari" is "Open Safari". Only where it is plain what replaces what; otherwise the model sees all of it."""
    text = once(bare(text))
    pieces = [p for p in _REPAIR.split(text) if p and p.strip()]
    if len(pieces) < 2 or _WRITES.match(text):
        return bare(text)
    left, right = pieces[0].strip(" ,."), pieces[-1].strip()
    if does(right):
        return right[0].upper() + right[1:]
    right = right.strip(" .,!")
    if not does(left) and not _HINDI_ACTS.search(left) or len(right.split()) > 4:
        return bare(text)
    for kind in (_NUMBER, _DAY, "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))):
        if kind and re.fullmatch(rf"(?:at |on |in |the )?(?:{kind})", right, re.I) and (all_of := list(re.finditer(rf"(?<!\w)(?:{kind})(?!\w)", left, re.I))):
            last = all_of[-1]
            return f"{left[:last.start()]}{re.sub(r'^(?:at|on|in|the) ', '', right, flags=re.I)}{left[last.end():]}"
    if tail := _TAIL.match(left):
        return tail[1] + re.sub(r"^(?:to|in|on|at|for|the) ", "", right, flags=re.I)
    return bare(text)
