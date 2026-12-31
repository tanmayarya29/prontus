"""Questions that need no model: the time, the date, a sum, what is installed, and small talk. In the language they were asked in."""

from __future__ import annotations

import ast
import operator
import re
import subprocess
import time

from prontus.hindi import is_hindi
from prontus.machine import WORDS, Machine

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg}
_TIME = re.compile(r"(?:what(?:'s| is) the time|what time (?:is it|it is)|tell me the time|time|(?:abhi )?(?:time )?(?:kya|kitna|kitne) (?:time|baje|baj raha|baj rahe)"
                   r"(?: ?(?:hua|hue|ho raha|hai|hain))*|kitne baje(?: hain?)?|(?:abhi )?time kya (?:hua|ho raha)(?: hai)?|(?:अभी )?(?:कितने बजे|क्या समय|टाइम क्या|समय क्या)(?: हैं| है| हुआ| हो रहा)*)"
                   r"(?: right now| now)?", re.I)
_DATE = re.compile(r"what(?:'s| is) (?:the |today'?s )?date(?: today)?|what day is it(?: today)?|what(?:'s| is) today|date|"
                   r"aaj (?:kya |kaunsi |kaun si |kaunsa |konsi |konsa )?(?:date|tareekh|tarikh|din)(?: kya)?(?: hai)?|(?:date|tareekh|tarikh) kya hai|kya (?:date|tareekh|tarikh) hai|तारीख क्या है|आज (?:क्या |कौन सी |कौन सा )?(?:तारीख|दिन)(?: क्या)?(?: है)?", re.I)
_BATTERY = re.compile(r"(?:what(?:'s| is) (?:my |the )?battery(?: level| percentage| at)?|how much battery(?: do i have)?(?: left)?|battery(?: status| level)?|"
                      r"(?:kitni battery|battery kitni)(?: hai| bachi hai)?|(?:कितनी बैटरी|बैटरी कितनी)(?: है| बची है)?)", re.I)
_SUM = re.compile(r"(?:what(?:'s| is)|calculate|how much is|compute)?\s*([\d.,\s()+\-*/x×÷%]+|[\d.,]+ ?(?:%|percent) of [\d.,]+)\s*(?:=|equals|kitna hota hai|kitna hai)?", re.I)
_HELLO = re.compile(r"(?:hi|hello|hey|hii+|yo|namaste|namaskar|good (?:morning|afternoon|evening)|sup|नमस्ते|हेलो|हाय)(?: there| ji| bhai| जी)?", re.I)
_HOW = re.compile(r"how are you(?: doing)?|how'?s it going|(?:aap |tum |tu )?kaise ho(?: aap| tum)?|kya haal(?: chaal)?(?: hai)?|(?:आप |तुम )?कैसे (?:हो|हैं)|क्या हाल(?: है)?", re.I)
_THANKS = re.compile(r"(?:thanks|thank you|thx|shukriya|dhanyavaad|dhanyawad|धन्यवाद|शुक्रिया)(?: so much| a lot| bhai| yaar)?|good (?:job|work)|nice|well done|great|badhiya|shabash", re.I)
_WHO = re.compile(r"who are you|what are you|what(?:'s| is) your name|(?:tum |aap )?kaun (?:ho|hain)(?: tum| aap)?|(?:tumhara|aapka) naam kya hai|(?:तुम|आप) कौन (?:हो|हैं)", re.I)
_CAN = re.compile(r"(?:what can you do|help|what all can you do|how do (?:i|you) use (?:you|this)|(?:tum |aap )?kya(?: kya)? kar sakte (?:ho|hain)|(?:तुम |आप )?क्या(?: क्या)? कर सकते (?:हो|हैं))", re.I)
_AI = re.compile(r"(?:what|which)(?: all)? ai (?:tools?|apps?|assistants?)(?: (?:do i have|are (?:installed|here|on (?:this|my) mac)|have i got))?(?: installed| on (?:this|my) mac)?|"
                 r"(?:mere paas |is mac (?:pe|par|mein) )?(?:kaun ?(?:se|si) |konse |kaunse )ai (?:tools?|apps?)(?: hain?| installed hain?)?", re.I)
_HAVE = re.compile(r"(?:do i have|is|have i got) (?:the )?(.+?)(?: app)?(?: installed| here)?(?: on (?:this|my) (?:mac|computer|laptop))?|(?:kya )?(?:mere paas |is mac (?:pe|par|mein) )?(.+?) (?:installed|install) (?:hai|h)(?: kya)?", re.I)
_LIST = re.compile(r"(?:what|which)(?: all)? (.+?)s?(?: apps?)? (?:do i have|are installed|have i got|are (?:there )?on (?:this|my) mac)(?: installed)?(?: on (?:this|my) mac)?", re.I)

CAN_EN = ("Ask in English, Hindi or Hinglish. For example:\n• open Chrome and search for flights to Goa\n• volume kam karo\n"
          "• reply to this mail and say I will join at 5\n• what does this page say about refunds\n• remember that my manager is Priya\n"
          "• take a screenshot\nI ask first before I send, delete, pay or run anything.")
CAN_HI = ("Hinglish, Hindi ya English, jaise chaho bolo. Jaise:\n• chrome kholo aur goa flights search karo\n• volume kam karo\n"
          "• is mail ka reply likho ki main 5 baje aaunga\n• is page pe refund ke baare mein kya likha hai\n• yaad rakhna ki meri manager Priya hai\n"
          "• screenshot lo\nBhejne, delete karne, pay karne ya command chalane se pehle main poochta hoon.")


class Answers:
    def __init__(self, name: str = "Prontus", machine: Machine | None = None):
        self.name, self.machine = name, machine or Machine()

    def reply(self, request: str) -> str | None:
        said = " ".join(request.split()).strip(" .!?।,")
        if not said or len(said) > 90:
            return None
        hindi = is_hindi(said) or bool(re.search(r"\b(kya|hai|ho|hain|kaun|kitn\w|aaj|bhai|namaste|shukriya)\b", said, re.I))
        now = time.localtime()
        if _TIME.fullmatch(said):
            clock = time.strftime("%I:%M %p", now).lstrip("0")
            return f"{clock} ho rahe hain." if hindi else f"It is {clock}."
        if _DATE.fullmatch(said):
            day = f"{time.strftime('%A', now)}, {now.tm_mday} {time.strftime('%B %Y', now)}"
            return f"Aaj {day} hai." if hindi else f"It is {day}."
        if _BATTERY.fullmatch(said):
            return _battery(hindi)
        if _HELLO.fullmatch(said):
            return "Namaste! Batao, kya karna hai?" if hindi else "Hi! What should I do?"
        if _HOW.fullmatch(said):
            return "Badhiya! Batao, kya karna hai?" if hindi else "All good. What should I do?"
        if _THANKS.fullmatch(said):
            return "Khushi hui." if hindi else "Any time."
        if _WHO.fullmatch(said):
            return f"Main {self.name} hoon. Aap bolo, main aapke Mac pe kar deta hoon." if hindi else \
                f"I am {self.name}. You say it, and I do it on your Mac."
        if _CAN.fullmatch(said):
            return CAN_HI if hindi else CAN_EN
        if _AI.fullmatch(said):
            tools = ", ".join(self.machine.ai) or ("koi nahi" if hindi else "none that I know of")
            return f"Is Mac pe ye AI tools hain: {tools}." if hindi else f"On this Mac: {tools}."
        return self._installed(said, hindi) or _sum(said)

    def _installed(self, said: str, hindi: bool) -> str | None:
        if m := _LIST.fullmatch(said):
            for kind, words in WORDS.items():
                if re.fullmatch(rf"(?:{words}|{kind})s?", m[1], re.I):
                    names = self.machine.of(kind)
                    return f"{', '.join(names)}." if names else f"I found no {kind} app."
        if m := _HAVE.fullmatch(said):
            wanted = (m[1] or m[2]).strip().lower()
            if tool := next((n for n in self.machine.ai if n.lower() == wanted), None):
                return f"Haan, {tool} hai." if hindi else f"Yes, {tool} is here."
            hits = [a for a in self.machine.apps if a.lower() == wanted or a.lower().endswith(" " + wanted)]
            if hits:
                return f"Haan, {hits[0]} hai." if hindi else f"Yes, {hits[0]} is installed."
            if re.search(r"\binstall(?:ed)?\b", said, re.I) and self.machine.apps and len(wanted.split()) <= 3:
                return f"Nahi, {wanted} nahi mila." if hindi else f"No, I did not find {wanted} on this Mac."
        return None


def _battery(hindi: bool) -> str | None:
    try:
        out = subprocess.run(["/usr/bin/pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not (m := re.search(r"(\d+)%; ([\w ]+);", out)):
        return None
    charging = m[2] in {"charging", "charged", "finishing charge"} or "AC Power" in out
    if hindi:
        return f"{m[1]}% battery hai{', charging pe hai' if charging else ''}."
    return f"{m[1]}%{', plugged in' if charging else ', on battery'}."


def _sum(said: str) -> str | None:
    m = _SUM.fullmatch(said)
    if not m or not re.search(r"\d", m[1]) or not re.search(r"[+\-*/x×÷%]|percent", m[1]):
        return None
    text = m[1].lower().replace(",", "").replace("×", "*").replace("÷", "/").replace("x", "*")
    text = re.sub(r"([\d.]+) ?(?:%|percent) of ([\d.]+)", r"(\1/100*\2)", text)
    try:
        value = _value(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, ValueError, ZeroDivisionError, KeyError, RecursionError, OverflowError):
        return None
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def _value(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return node.value
    if isinstance(node, ast.BinOp):
        return _OPS[type(node.op)](_value(node.left), _value(node.right))
    if isinstance(node, ast.UnaryOp):
        return _OPS[type(node.op)](_value(node.operand))
    raise ValueError("not a sum")
