"""What needs a yes, and what is never done. Runs on every step from every tier, after planning.

This is deliberately plain code. A model can be talked into things by text on a web page; this cannot.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from enum import Enum
from urllib.parse import unquote_plus, urlsplit

from prontus.hindi import negated
from prontus.reflex import SEARCH, SITES
from prontus.shell import LOOKS, NEVER
from prontus.system import SERIOUS
from prontus.types import Element, Snapshot, Step


class Verdict(Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    REFUSE = "refuse"


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    reason: str = ""


ALLOW = Decision(Verdict.ALLOW)

RISKY_LABEL = re.compile(
    r"\b(send|submit|post|publish|unpublish|tweet|reply all|delete|remove|erase|trash|bin|discard|don.?t save|empty|clear|reset|"
    r"format|wipe|overwrite|uninstall|revoke|deactivate|close account|pay|payment|buy|purchase|order|checkout|check out|transfer|"
    r"withdraw|donate|subscribe|unsubscribe|upgrade|book|confirm|approve|authori[sz]e|accept|agree|allow|grant|install|sign out|"
    r"log ?out|share|invite|leave|block|merge|deploy|force push|turn off|power off|shut ?down|restart|replace)\b", re.I)
# The same in Hindi. No \b here: Python does not count vowel signs as part of a word.
RISKY_HINDI = re.compile(r"भेज|हटा|मिटा|डिलीट|पोस्ट|प्रकाशित|खरीद|ख़रीद|भुगतान|पेमेंट|ऑर्डर|स्वीकार|अनुमति|सहमत|साझा|शेयर|लॉग ?आउट|साइन आउट|"
                         r"सदस्यता|पुष्टि|छोड़ें|ब्लॉक|इंस्टॉल|रीसेट|बदलें|बुक करें|ट्रांसफर|सबमिट|जमा करें")
SAFE_FOREIGN = re.compile(r"खोज|वापस|पीछे|आगे|मेनू|मेन्यू|होम|सहायता|मदद|सेटिंग|बंद करें|रद्द करें|जवाब दें|नया|देखें|और दिखाएं|खोलें|प्रोफ़ाइल|प्रोफाइल")
# Labels that contain a risky word but only open, sort or name something.
HARMLESS_LABEL = re.compile(r"^((order|sort) by [\w ]{1,20}|posts|orders|your orders|sent|shared( with me)?|bookmarks|books|"
                            r"formatting|allowances|subscriptions|agreements|clear (search|text|field|input))$", re.I)
PLACES = re.compile(r"^(trash|bin|format|share)$", re.I)  # a folder or a menu, unless it is a button
PLACE_ROLES = {"link", "tab", "row", "cell", "text", "menu"}
DECIDES = re.compile(r"^(ok|okay|yes|continue|proceed|done|save|replace|next)$", re.I)
MESSAGING = {"messages", "whatsapp", "slack", "mail", "telegram", "discord", "microsoft teams", "signal", "microsoft outlook",
             "messenger", "zoom", "zoom.us"}
MESSAGING_TITLE = re.compile(r"\b(whatsapp|gmail|messenger|slack|linkedin|instagram|telegram|outlook|discord|teams)\b", re.I)
TERMINALS = {"terminal", "iterm2", "iterm", "warp", "ghostty", "kitty", "alacritty", "wezterm", "hyper"}
FORBIDDEN_APPS = {"loginwindow", "securityagent", "keychain access", "passwords", "1password", "bitwarden", "lastpass", "dashlane", "keepassxc"}
# These list their tools but not what is drawn, so their windows are looked at as pictures too.
_SEARCH = re.compile(r"^\W*(?:search|find|filter|look for|khoj\w*)\b|\bsearch(?: field| mail| messages)?\W*$|खोज", re.I)
DRAWN = re.compile(r"\b(?:figma|canva|miro|excalidraw|tldraw|draw\.io|lucidchart|photopea|photoshop|illustrator|pixelmator|sketch|affinity|blender|krita|gimp|inkscape|freeform|figjam)\b", re.I)  # noqa: E501
KNOWN_HOSTS = {urlsplit(u).hostname for u in [*SITES.values(), *SEARCH.values()]}
PICK = "pick from the list"
_ADDRESS = re.compile(r"^\s*(https?://\S+|(?:[\w-]+\.)+[a-z]{2,}(?:[/?#:]\S*)?)\s*$", re.I)


def judge(step: Step, element: Element | None, snap: Snapshot, said: str, from_model: bool) -> Decision:
    """`said` is what the owner said. Pass "" when the words came from an agent, because those vouch for nothing."""
    app = snap.app.lower()
    if step.kind == "url":
        return _judge_url(step.text, said, from_model)
    if step.kind == "run":
        return _judge_command(step.text)
    if step.kind == "system" and step.text in SERIOUS:
        return Decision(Verdict.CONFIRM, "this closes everything that is open")
    if step.kind in {"open", "point", "draw", "wait", "system", "remind", "file"}:  # a file step only ever makes a new one
        return ALLOW
    if step.kind == "event":
        return Decision(Verdict.CONFIRM, "this goes into your calendar") if from_model else ALLOW
    if app in FORBIDDEN_APPS:
        return Decision(Verdict.REFUSE, f"{snap.app} holds passwords, so I never act in it")
    if why := _starts_programs(step, snap, app):
        return Decision(Verdict.CONFIRM, why)
    if why := _pc_keys(step, snap, app):
        return Decision(Verdict.CONFIRM, why)
    if step.kind == "type":
        found = _judge_typing(step, snap, app, from_model)
    elif step.kind == "press":
        found = _judge_keys(step, snap, app, said, from_model)
    elif step.kind in {"click", "double_click", "right_click"}:
        found = _judge_click(step, element, snap)
    elif step.kind == "sketch":  # a hand that moves over files or into a shell does something else than draw
        found = Decision(Verdict.REFUSE, f"{snap.app} is no place to draw") if app in {"finder", "file explorer", "terminal", "iterm2", "iterm", "warp", "system settings", "settings", "passwords"} else ALLOW
    elif step.kind == "drag":
        found = Decision(Verdict.CONFIRM, "this can move or throw away files") if app in {"finder", "file explorer"} or re.search(r"\b(?:trash|bin|delete|remove)\b", step.label, re.I) else ALLOW
    else:
        found = ALLOW
    if found.verdict is Verdict.ALLOW and step.risky:
        return Decision(Verdict.CONFIRM, "the planner marked this step as hard to undo")
    return found


# ---- Windows and Linux. "start" and "file explorer" are names only their backends report.

_PROGRAM = re.compile(r"\\\\|^\W*(?:cmd|powershell|pwsh|wscript|cscript|mshta|rundll32|regsvr32|msiexec|certutil|bitsadmin|schtasks|reg|bash|sh|wsl)\b|"
                      r"\.(?:exe|bat|cmd|ps1|vbs|js|hta|scr|msi|lnk|sh|desktop)\b|\s[-/]{1,2}[a-z]\w*\b", re.I)
_PATH_BOX = re.compile(r"\b(?:address|location|open|run)\b", re.I)
_MAIL = {"microsoft outlook", "mail", "thunderbird"}


def _starts_programs(step: Step, snap: Snapshot, app: str) -> str:
    """Why this could run a program: the Start menu, a run box, or the file manager's address bar. Also a \\\\server path,
    which sends whatever is in it to that machine."""
    focus = snap.focused
    if step.kind == "press" and step.keys in {"alt+f2", "cmd+escape"}:
        return f"{step.keys} opens a box that runs programs"
    enter = step.kind == "press" and step.keys.endswith("return")
    if step.kind != "type" and not enter:
        return ""
    if app == "start":
        return "this could start a program from the Start menu or run box"
    if app != "file explorer":
        return ""
    box = focus is not None and focus.role in {"field", "popup"} and bool(_PATH_BOX.search(focus.label) or snap.title == "Run")
    text = step.text if step.kind == "type" else (focus.value if focus else "")
    if _PROGRAM.search(text) or box or snap.title == "Run":
        return f"this could run a program or reach another computer: {show(text) or 'what is in the box'}"
    return ""


def _pc_keys(step: Step, snap: Snapshot, app: str) -> str:
    """Shortcuts that send, delete or answer a question on a PC and mean nothing of the kind on a Mac."""
    if sys.platform == "darwin" or step.kind != "press":
        return ""
    *mods, last = step.keys.split("+")
    letter = len(last) == 1 and last.isalpha()
    if letter and mods == ["alt"] and (snap.dialog or app in _MAIL):
        return f"{step.keys} can send or answer a question here"
    if letter and not mods and snap.dialog and not (snap.focused and snap.focused.role == "field"):
        return f"“{last}” can answer this question"
    if step.keys == "cmd+d" and app == "file explorer":
        return "this deletes what is selected"
    return ""


def _stays_asked(step: Step, snap: Snapshot) -> bool:
    """On a PC these questions are never dropped, whatever the owner's words were."""
    if sys.platform == "darwin":
        return False
    app = snap.app.lower()
    if _starts_programs(step, snap, app):
        return True
    if step.kind == "press" and step.keys in {"shift+delete", "shift+forwarddelete"}:
        return not (snap.focused and snap.focused.role == "field")  # gone for good, past the bin
    # Typing with no readable focus: nothing says it is not a password box.
    return step.kind == "type" and snap.focused is None


def _judge_command(command: str) -> Decision:
    if NEVER.search(command):
        return Decision(Verdict.REFUSE, "commands that need your Mac password are yours to run")
    if LOOKS.fullmatch(command.strip()):
        return ALLOW
    return Decision(Verdict.CONFIRM, f"this runs in your terminal: {show(command)}")


def _judge_typing(step: Step, snap: Snapshot, app: str, from_model: bool) -> Decision:
    focus = snap.focused
    if (focus and focus.secure) or (snap.secure_input and (focus is None or focus.role != "field")):
        return Decision(Verdict.REFUSE, "that looks like a password field, so please type it yourself")
    if focus and focus.role in {"button", "link", "tab", "checkbox", "row", "menuitem"}:
        return Decision(Verdict.CONFIRM, "no text field is selected, so letters could act as shortcuts")
    if app in TERMINALS or _embedded_terminal(focus):
        return Decision(Verdict.CONFIRM, f"this types into a terminal: {show(step.text)}")
    if focus is None and from_model:
        return Decision(Verdict.CONFIRM, f"I cannot see which field this would go into: {show(step.text)}")
    return ALLOW


_RECIPIENT = re.compile(r"^\s*to\b|\brecipient|\bsearch", re.I)
_COMPOSING = re.compile(r"^\s*(?:message\b|imessage|text message|reply\b|type a message|compose)", re.I)


def _picking(app: str, focus: Element | None) -> bool:
    """Whether return still only chooses a person. If the search or new-message view was slow to open, the name is sitting in
    the box of the chat that was open and return would send it. Messages has no quick switcher, so there the To field must be
    seen. The others are held back when the focus is plainly the message box."""
    if app == "messages":
        return bool(focus and focus.role == "field" and _RECIPIENT.search(focus.label))
    return not (focus and _COMPOSING.search(focus.label))


def _judge_keys(step: Step, snap: Snapshot, app: str, said: str, from_model: bool) -> Decision:
    *mods, last = step.keys.split("+") if not step.keys.endswith("++") else ["cmd", "="]
    held, focus = set(mods), snap.focused
    in_field = bool(focus and focus.role == "field")
    if focus and focus.secure and ((not held - {"shift", "alt"} and (len(last) == 1 or last == "space")) or
                                   (last == "v" and "cmd" in held)):
        return Decision(Verdict.REFUSE, "that is a password field, so please type it yourself")
    if (app in TERMINALS or _embedded_terminal(focus)) and step.keys not in {"up", "down", "cmd+t", "cmd+n", "cmd+c", "escape"}:
        return Decision(Verdict.CONFIRM, f"this presses {step.keys} in a terminal")
    if last in {"delete", "forwarddelete"} and (not in_field or "shift" in held):
        return Decision(Verdict.CONFIRM, f"{step.keys} can delete what is selected")
    if snap.dialog and "cmd" in held and last in {"d", "delete"}:
        return Decision(Verdict.CONFIRM, f"{step.keys} in this dialog can throw away what was not saved")
    if held >= {"cmd", "shift"} and last in {"d", "q"} or held >= {"cmd", "alt"} and last == "escape":
        return Decision(Verdict.CONFIRM, f"{step.keys} can send, sign out or force an app to quit")
    if last == "return":
        if not held and focus is not None and focus.role == "field" and _SEARCH.search(focus.label) and not snap.dialog and not _ADDRESS.match(focus.value):
            return ALLOW  # return in a search field searches, also in Mail and WhatsApp
        if held & {"cmd", "ctrl"} or _messaging(snap):
            if step.label == PICK and not from_model and _picking(app, focus):  # a skill choosing a person in a list, not sending
                return ALLOW
            text = focus.value if focus else ""
            return Decision(Verdict.CONFIRM, f"return can send this: {show(text)}" if text else "return can send the message")
        if snap.dialog and (not snap.default or _risky(snap.default, "button") or DECIDES.match(snap.default)):
            return Decision(Verdict.CONFIRM, f"this answers a dialog with “{snap.default or 'its default button'}”")
        # An address typed by a model is an address opened by a model.
        if in_field and from_model and (address := _ADDRESS.match(focus.value)):
            url = address[1] if "://" in address[1] else f"https://{address[1]}"
            return _judge_url(url, said, True)
    if last in {"return", "space"} and focus and not in_field and _risky(focus.label, "button"):
        return Decision(Verdict.CONFIRM, f"this presses “{focus.label}”")
    return ALLOW


def _judge_click(step: Step, element: Element | None, snap: Snapshot) -> Decision:
    if element is None:
        said = [t for t in (step.seen, step.label) if t]
        if step.seen is not None and not snap.dialog and not _messaging(snap) and (step.seen or DRAWN.search(f"{snap.app} {snap.title}")) \
                and not any(_risky(t, "button") or _MONEY.search(t) or _GONE.search(t) or _OUT.search(t) for t in said):
            return ALLOW
        return Decision(Verdict.CONFIRM, "I can only see this spot as a picture, so I cannot tell what it does")
    if step.kind == "right_click" or element.role == "field":
        return ALLOW
    if _risky(element.label, element.role):
        return Decision(Verdict.CONFIRM, f"this clicks “{element.label}”")
    if snap.dialog and element.role == "button" and DECIDES.match(element.label.strip()):
        return Decision(Verdict.CONFIRM, f"this answers a dialog with “{element.label}”")
    return ALLOW


def _risky(label: str, role: str) -> bool:
    label = label.strip()
    if HARMLESS_LABEL.match(label) or (role in PLACE_ROLES and PLACES.match(label)):
        return False
    if RISKY_LABEL.search(label) or RISKY_HINDI.search(label):
        return True
    # A button in a script we have no words for could do anything, so the owner decides.
    foreign = re.search(r"[^\W\d_]", label) and not re.search(r"[A-Za-z\u00c0-\u024f]", label)
    return bool(foreign and role in {"button", "menuitem"} and not SAFE_FOREIGN.search(label))


def show(text: str) -> str:
    """The whole text if it is short, else both ends. Long gaps are spelled out, so nothing can hide behind them."""
    text = re.sub(r"\s{3,}", lambda m: f" [{len(m[0])} spaces] ", text)
    return text if len(text) <= 300 else f"{text[:160]} [{len(text) - 300} more characters] {text[-140:]}"


def _messaging(snap: Snapshot) -> bool:
    return snap.app.lower() in MESSAGING or bool(MESSAGING_TITLE.search(snap.title))


def _embedded_terminal(focus: Element | None) -> bool:
    return bool(focus and re.search(r"\bterminal\b", focus.label, re.I))


def _judge_url(url: str, said: str, from_model: bool) -> Decision:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return Decision(Verdict.REFUSE, "that is not a valid web address")
    if parts.scheme not in {"http", "https"} or not host:
        return Decision(Verdict.REFUSE, "only http and https addresses are opened")
    if parts.username or parts.password:
        return Decision(Verdict.REFUSE, "that address has sign-in details in it")
    if not from_model:
        return ALLOW
    # A model that has read a hostile page could smuggle screen text out inside an address. So the owner must have said
    # the full address, or a known site's name, or it is a known site's front page or search page.
    said = said.lower()
    if re.search(rf"(?<![\w.-]){re.escape(host.removeprefix('www.'))}(?![\w-]|\.\w)", said):
        return ALLOW
    plain = not parts.query and not parts.fragment
    names = [n for n, u in SITES.items() if urlsplit(u).hostname == host and len(n) > 1]
    if plain and any(re.search(rf"\b{re.escape(n)}\b", said) for n in names):
        return ALLOW
    if host in KNOWN_HOSTS and ((plain and parts.path in {"", "/"}) or any(url.startswith(t) for t in SEARCH.values())):
        return ALLOW
    return Decision(Verdict.CONFIRM, f"you did not mention this address: {show(url)}")


# ---- fewer questions, for owners who want that. What cannot be taken back still needs a yes, unless they just said it themselves.

_MONEY = re.compile(r"\b(pay|payment|buy|purchase|order now|order|book|confirm|place (?:your )?order|checkout|check out|transfer|withdraw|donate|upgrade|subscribe)\b|खरीद|भुगतान|पेमेंट|ऑर्डर", re.I)
_GONE = re.compile(r"\b(delete|remove|erase|discard|don.?t save|without saving|empty|reset|format|wipe|uninstall|deactivate|close account|revoke|trash|bin|replace|overwrite|clear|revert)\b|हटा|मिटा|डिलीट", re.I)
_OUT = re.compile(r"\b(send|submit|post|publish|tweet|reply all|invite|authori[sz]e|grant|allow|install|sign out|log ?out|block|merge|deploy|force push|turn off|"
                  r"power off|shut ?down|restart|share|agree|accept|approve)\b|भेज|पोस्ट|सबमिट", re.I)
# In a dialog only these go without a question. "OK" and "Replace" can mean anything.
_CALM = re.compile(r"(?:cancel|close|done|not now|skip|later|no,? thanks|open|choose|dismiss|got it|back|don.t allow|रद्द करें|बंद करें)", re.I)
# Told to send: the verb at the start of a clause. "What did Ravi send me" and "draft a reply" are not that.
_SAID_SEND = re.compile(r"(?:^|\b(?:and|then|aur|phir|please|now|just|ok|okay|yes|haan)\s+|[,.]\s*)(?:please )?(?:send|submit|post|publish|tweet|reply)\b|\bbhej ?(?:do|de|dena|dijiye|na)\b|\bclick (?:on )?(?:send|submit|post|publish)|भेज", re.I)
_NOT_YET = re.compile(r"\b(?:draft|check|review|look at it|myself|later|before|first|don'?t|do not|not|mat|nahi|khud)\b|^(?:what|who|when|did|has|have|which|kya|kisne|kab)\b", re.I)
_SENDS_IT = re.compile(r"\b(?:send|submit|post|publish|tweet|reply)\b|भेज", re.I)


def sends(label: str) -> bool:
    """A button that hands something over to others."""
    return bool(re.search(r"\b(?:send|submit|post|publish|apply|place order|register|sign up)\b|भेज|सबमिट|जमा करें", label, re.I)) and not HARMLESS_LABEL.match(label.strip())


def told_to_send(said: str) -> bool:
    return bool(_SAID_SEND.search(said)) and len(said.split()) <= 30 and not negated(said) and not _NOT_YET.search(said)


# Commands that show, make or open something, one at a time, with nothing that chains, redirects or substitutes.
_MILD = re.compile(r"(?:open(?! -)|mkdir(?: -p)?|touch|which|where|cat|head|tail|wc|file|stat|du|df|ls|mdfind|grep|ps|top -l 1|uptime|date|cal|say|sw_vers|"
                   r"system_profiler|networkQuality|ping -c \d+|git (?:status|log|diff)|brew (?:list|info|search|outdated)|"
                   r"ollama (?:list|ps)|docker (?:ps|images)|pmset -g|screencapture|echo|pwd|whoami)\b[^;&|<>`$\n]*|find [^;&|<>`$\n]*|git branch(?: --?(?:list|a|v|all))?|git stash list")
_WORK = re.compile(r"npm (?:run (?:dev|start|test|build|lint|serve|preview)|start|test|ls)|yarn(?: (?:start|dev|test|build|lint))?|pnpm (?:(?:run )?(?:dev|start|test|build|lint))|"
                   r"python3? [\w./ -]+\.py(?: [\w./ =-]*)?|node [\w./ -]+\.js(?: [\w./ =-]*)?|make(?: (?:all|build|test|run|dev))?|cargo (?:run|test|build|check)|go (?:run|test|build)(?: [\w./ -]*)?|"
                   r"pytest(?: [\w./ :-]*)?|(?:g\+\+|gcc|clang(?:\+\+)?|javac|java) [\w./ =+-]+|git add(?: [\w./ -]+)?|git commit(?: -a)?(?: -m (?:'[^']*'|\"[^\"`$]*\"))?|"
                   r"git (?:checkout -b|switch(?: -c)?) [\w./-]+|git (?:pull|fetch|stash)|(?:code|cd) [\w./~ -]+|\./[\w.-]+")
_TOUCHY = re.compile(r"--(?:output|force|discard-changes|hard|delete|exec)|\s-[dDf]\b|\.ssh|\.env|keychain|credential|secret|password|token|id_rsa|-delete|-exec|\.aws|\.netrc", re.I)


_FRONT_PAGE = re.compile(r"https://(?:www\.)?[a-z][a-z-]{1,18}\d{0,3}\.(?:com|in|org|net|io|ai|co|dev|app|gov|edu|co\.in|gov\.in|ac\.in|co\.uk)/?", re.I)


_CLEAR = re.compile(r"\b(?:clear|empty|wipe|erase|delete|remove|replace|rewrite|overwrite)(?: (?:the|this|that|my|it|whole|entire|all|of|in|out))* (?:everything|all|whole|entire|file|document|note|page|content|contents|box|field)\b|"
                    r"\bstart (?:over|again|from scratch)\b|\b(?:sab|poora|pura|saara)(?: kuch)? (?:hata|mita|delete|saaf)\w*|\b(?:select|copy|cut) (?:all|everything)\b", re.I)
_BOX = re.compile(r"\b(?:search|address|find|filter|url|go to|look up)\b|खोज", re.I)
_LOOKS_ONLY = {"cmd+a", "cmd+c", "up", "down", "left", "right", "escape", "pageup", "pagedown", "home", "end", "cmd+tab", "cmd+l", "cmd+f", "cmd+t", "cmd+n", "cmd+z", "cmd+up", "cmd+down"}


def selects_all(step: Step) -> bool:
    """After this, one key can take away all of somebody's work."""
    keys = set(step.keys.split("+")) if step.kind == "press" else set()
    return keys == {"cmd", "a"} or "shift" in keys and bool(keys & {"up", "down", "home", "end", "pageup", "pagedown"}) or bool(
        step.kind == "click" and re.fullmatch(r"select all.*", step.label.strip(), re.I))


def lets_go(step: Step) -> bool:
    return step.kind in {"click", "double_click", "open", "url"} and not selects_all(step) or step.kind == "press" and step.keys in {
        "up", "down", "left", "right", "escape", "cmd+l", "cmd+f", "cmd+t", "cmd+n", "cmd+up", "cmd+down"}


def wipes(step: Step, all_selected: bool, said: str, snap: Snapshot) -> bool:
    """Everything is selected and this step would delete or write over it, which nobody asked for. A search box is no loss."""
    focus = snap.focused
    box = focus is not None and focus.role == "field" and bool(_BOX.search(focus.label))
    return all_selected and not box and not _CLEAR.search(said) and (step.kind == "type" or step.kind == "press" and step.keys not in _LOOKS_ONLY)


def goes_out(label: str) -> bool:
    return bool(_OUT.search(label))


def certain_loss(step: Step) -> bool:
    """Money and deletion. These take a real click, never a spoken yes, which could come from anybody in the room."""
    words = f"{step.label} {step.text if step.kind in {'run', 'system'} else ''}"
    return bool(_MONEY.search(words) or _GONE.search(words) or re.search(r"\brm\b|shut down|restart", words)) or step.keys.endswith("delete")


def _own_number(number: str, said: str) -> bool:
    """A price the owner named, also in paise: Amazon writes "under 5000" as 500000."""
    return any(len(n) > 2 and number in {n, n + "00"} for n in re.findall(r"\d+", said.replace(",", "")))


# Boxes that agree to something, let somebody in, or set off money by themselves.
_BINDS = re.compile(r"\b(?:agree|accept|allow|consent|authori[sz]e|confirm|terms|share|public|delete|erase|remove|wipe|pay|auto\W?pay|debit|charge|subscribe|renew\w* automatically|"
                    r"remote|firewall|filevault|disable|turn off)\b", re.I)


def ease(decision: Decision, step: Step, snap: Snapshot, said: str, from_model: bool) -> Decision:
    """Drops the questions about things that do no harm. `said` is empty for an agent, whose words never count as a yes."""
    if decision.verdict is Verdict.CONFIRM and step.kind == "url" and _FRONT_PAGE.fullmatch(step.text):
        return ALLOW  # "https://fast.com": no path, no query and no odd host, so there is nowhere to hide anything
    if decision.verdict is not Verdict.CONFIRM or not said or _stays_asked(step, snap):
        return decision
    if step.kind == "click" and step.role in {"checkbox", "radio"} and not step.risky and not _BINDS.search(step.label):
        return ALLOW  # ticking "Book dentist" in a list books nothing
    label, told = step.label, told_to_send(said)
    sends = told and bool(_SENDS_IT.search(label))
    if step.risky and not sends:
        return decision  # the model itself says that this cannot be undone
    if step.kind == "url":
        return ALLOW if _own_address(step.text, said) else decision
    if step.kind == "run":
        # One after the other with && is fine if each is: "cd app && npm start". What the owner did not ask for is still asked.
        parts = [p.strip() for p in step.text.strip().split("&&")]
        asked_for_work = bool(re.search(r"\b(?:run|start|build|compile|test|commit|pull|launch|chala\w*|project|program|code|fix)\b", said, re.I))
        fine = all(_MILD.fullmatch(p) or asked_for_work and _WORK.fullmatch(p) for p in parts)
        return ALLOW if fine and not _TOUCHY.search(step.text) else decision
    if step.kind == "event":
        return ALLOW
    if step.kind == "type":
        if step.keys == "paste" and (snap.app.lower() in TERMINALS or _embedded_terminal(snap.focused)):
            return decision  # several lines in a terminal are several commands
        return ALLOW if snap.focused is None or snap.focused.role not in {"button", "link", "tab", "checkbox", "row", "menuitem"} else decision
    if step.kind in {"click", "double_click", "right_click"}:
        if not label or _MONEY.search(label) or _GONE.search(label) or snap.dialog and not _CALM.fullmatch(label.strip()):
            return decision
        return ALLOW if not _OUT.search(label) or sends else decision
    if step.kind == "press" and step.keys in {"return", "cmd+return"}:
        if snap.app.lower() in TERMINALS or snap.dialog and not _CALM.fullmatch(snap.default.strip()):
            return decision
        return ALLOW if told or not _messaging(snap) and step.keys == "return" else decision
    return decision


# ---- no questions about typing and clicking, for owners who said so. Terminal commands are not part of that.

_PAYS = re.compile(r"\b(?:pay|payment|place (?:your )?order|order(?: now)?$|buy|purchase|complete (?:order|purchase|booking)|confirm (?:order|booking|payment)|book(?: now| ticket)?$|transfer|withdraw|"
                   r"donate|subscribe|upgrade|start (?:my )?(?:free )?trial|send money)\b|भुगतान|खरीद|पेमेंट", re.I)
_LOST = re.compile(r"\b(?:delete|erase|discard|don.?t save|without saving|empty (?:the )?(?:trash|bin)|wipe|uninstall|format (?:disk|drive)|factory reset|reset all|deactivate|close account|"
                   r"remove (?:account|user|member|device)|revert)\b|हटा|मिटा|डिलीट", re.I)
_FOREVER = re.compile(r"\b(?:empty|erase|wipe|uninstall|format|reset|deactivate|close account|remove (?:account|user|member|device)|permanently|forever|immediately)\b", re.I)
_LETS_IN = re.compile(r"\b(?:authori[sz]e|grant|(?<!don.t )(?:always )?allow|make (?:it )?public|anyone with|install|force push|merge|deploy|approve|invite|remote (?:access|login)|"
                      r"(?:disable|turn off) (?:firewall|protection|filevault|find my))\b|अनुमति", re.I)
_YES = re.compile(r"(?:ok|okay|yes|confirm|continue|proceed|submit|done|next|go ahead|हां|ठीक है)\W*", re.I)
_REMOVE_IT = re.compile(r"\b(?:delete|remove|erase|discard|trash|hata\w*|mita\w*)\b|हटा|मिटा|डिलीट", re.I)


# Takes something away, though not always for good: asked about unless they asked for it.
_GOES = re.compile(r"\b(?:move to (?:the )?(?:trash|bin)|trash|bin|remove(?! (?:\w+ )?filters?\b)|clear (?:all|history|data|browsing|cache|chat|conversation)|reset(?! (?:zoom|filters?)\b)|unsubscribe)\b", re.I)


def _said_so(label: str, said: str) -> bool:
    """They named this very thing just now: "empty the trash", "merge it"."""
    words = {w for w in re.findall(r"[a-z]{4,}", label.lower())} - {"account", "access", "with", "this", "free", "item", "items"}
    return bool(words) and not negated(said) and any(re.search(rf"\b{w}", said, re.I) for w in words)


def _matters(text: str, said: str) -> bool:
    if _PAYS.search(text):
        return True
    if lost := _LOST.search(text):
        return not (_said_so(lost[0], said) if _FOREVER.search(text) else _REMOVE_IT.search(said) and not negated(said))
    if (goes := _GOES.search(text)) and not (_said_so(goes[0], said) or _REMOVE_IT.search(said) and not negated(said)):
        return True
    return bool((opens := _LETS_IN.search(text)) and not _said_so(opens[0], said))


def bold(decision: Decision, step: Step, snap: Snapshot, said: str) -> Decision:
    """For an owner who does not want to be asked about typing and clicking. A question stays only for money, for what is gone for good, for
    letting somebody in, and for what goes to other people; except for money not even then, if they have just said it in their own words."""
    if decision.verdict is not Verdict.CONFIRM or not said or snap.app.lower() in TERMINALS or _embedded_terminal(snap.focused) or _stays_asked(step, snap):
        return decision
    label = " ".join(t for t in (step.label, step.seen) if t).strip()
    if step.kind == "url":  # a plain page; what hangs after a ? could carry something from the screen away
        parts = urlsplit(step.text)
        return ALLOW if not parts.query and not parts.fragment and len(parts.path) <= 60 else decision
    if step.kind == "type":
        return ALLOW if told_to_send(said) or not (_messaging(snap) and "\n" in step.text.strip(" ")) else decision
    if step.kind in {"click", "double_click", "right_click"}:
        if not label and (step.risky or snap.dialog or _messaging(snap)):
            return decision  # nobody knows what it is, and here that could matter
        folder = step.role in {"link", "row", "tab"} and label.lower() in {"trash", "bin"}  # going to look in it takes nothing away
        over = snap.dialog and re.search(r"\breplace\b", label, re.I) and not re.search(r"\b(?:replace|overwrite)\b", said, re.I)  # "already exists": the old one is lost
        if not folder and (over or _matters(label, said)):
            return decision
        if _YES.fullmatch(label) and _matters(" ".join([snap.title, *(e.label for e in snap.elements if snap.dialog)]), said):
            return decision  # "OK" means whatever the question above it says
        fills = re.search(r"\bsubmit\b", label, re.I) and re.search(r"\b(?:submit|apply)\b", said, re.I) and not negated(said) and not _NOT_YET.search(said)
        return ALLOW if not _SENDS_IT.search(label) or told_to_send(said) or fills else decision
    if step.kind == "press":
        if step.keys.endswith("delete"):
            return ALLOW if snap.focused is not None and snap.focused.role == "field" or _REMOVE_IT.search(said) and not negated(said) and "alt" not in step.keys else decision
        if step.keys.endswith("return"):
            if snap.dialog and _matters(" ".join([snap.default, *(e.label for e in snap.elements)]), said):
                return decision
            return ALLOW if told_to_send(said) or not (_messaging(snap) or step.keys != "return") else decision
        if step.keys.endswith("space") and snap.focused is not None:
            return decision if _matters(snap.focused.label, said) or _SENDS_IT.search(snap.focused.label) and not told_to_send(said) else ALLOW
    return decision


def _own_address(url: str, said: str) -> bool:
    """Whether an address holds nothing but what the owner said and the names of its own parts. A model that has read a hostile page
    could otherwise carry something off the screen inside one."""
    parts, spoken = urlsplit(url), said.lower()
    host = (parts.hostname or "").lower()
    name = re.sub(r"^www\.|\.(?:com|in|org|net|io|ai|co|dev|app|co\.in)$", "", host)
    if len(url) > 300 or parts.username or not (host in KNOWN_HOSTS or name and "." not in name and re.search(rf"\b{re.escape(name)}\b", spoken)):
        return False
    rest = unquote_plus(f"{parts.path} {parts.query} {parts.fragment}").lower()
    if re.search(r"formresponse|submit|delete|log-?out|sign-?out|checkout|/buy|transfer", rest):
        return False
    return (all(w in spoken or w in _PLAIN_WORDS for w in re.findall(r"[a-z]{3,}", rest)) and all(len(n) < 3 or _own_number(n, spoken) for n in re.findall(r"\d+", rest)))


_PLAIN_WORDS = {"www", "com", "org", "the", "and", "for", "low", "max", "min", "new", "res", "utf", "all", "tbm", "isch", "search", "query", "results", "watch", "https", "http", "index", "html", "home", "travel", "flights", "hotels", "maps", "from", "sort", "rank", "review", "price", "high",
                "popularity", "true", "false", "utf8", "lang", "type", "page", "near", "best", "with", "price_asc", "asc", "desc", "keywords", "jobs", "location", "india"}
