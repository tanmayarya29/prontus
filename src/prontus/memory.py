"""What the owner asked Prontus to remember. Only their own words get in: nothing is learned from a screen, a page or a model."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from rapidfuzz import fuzz

from prontus import match

LIMIT = 200
_ADD = re.compile(r"(?:please )?(?:remember|note for later)(?: that)?[: ]+(?!to )(.+)|(?:ye |yeh )?yaad rakh(?:na|o|iye|iyo)?(?: ki)? (.+)|"
                  r"(?:यह |ये )?याद (?:रखना|रखो|रखिए|रख)(?: कि| की)? (.+)", re.I | re.S)
# "In Mail, always sign with Best, Asha": told once, and only used in that app.
_IN_APP = re.compile(r"(?:[Pp]lease )?(?:[Rr]emember|[Nn]ote)(?: that)?[: ]+(?:[Ii]n|[Oo]n|[Ff]or) ([A-Za-z][\w.&+-]*(?: [A-Z0-9][\w.&+-]*){0,3})[,:]? (.{4,})|(?:[Ii]n|[Oo]n) ([A-Z][\w.&+-]*(?: [A-Z0-9][\w.&+-]*){0,3}),? ((?:always|never|hamesha|kabhi) .{4,})", re.S)
_NOTE = re.compile(r"In ([^:]{2,40}): ")
_DROP = re.compile(r"(?:please )?forget(?: that| about)? (.+)|(.+?) (?:bhool jao|bhul jao)|(.+?) भूल जाओ", re.I | re.S)
_LIST = re.compile(r"what do you (?:remember|know)(?: about me)?|(?:tumhe |aapko )?kya (?:kya )?yaad hai", re.I)
_SECRET = re.compile(r"\b(passwords?|passwd|pwd|passcodes?|pins?|otps?|cvv|card numbers?|secret keys?|api keys?|tokens?|aadhaa?r|pan (?:number|card)|"
                     r"account number|ssn|passport number|bearer\s+\S{12,})\b|पासवर्ड|पिन|ओटीपी|आधार|(?:\d[ -]?){11,19}\d|"
                     r"\b(?:sk|ghp|gsk|xox[abprs]|AKIA)[-_]?\w{12,}|\bAIza[0-9A-Za-z_-]{20,}|-----BEGIN ", re.I)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


class Memory:
    def __init__(self, path: Path | None = None):
        self.path, self.facts = path, []
        self.load()

    def load(self) -> None:
        """The owner may have edited the file since we last looked."""
        if self.path and self.path.exists():
            self.facts = [line[2:].strip() for line in self.path.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]

    def _save(self) -> None:
        if not self.path:
            return
        _atomic_write(self.path, "# What Prontus remembers. Edit or delete any line.\n" + "".join(f"- {x}\n" for x in self.facts))

    def command(self, request: str) -> str | None:
        """Handle "remember that ...", "forget ..." and "what do you remember". None if it is something else."""
        said = request.strip().rstrip(".?!।")
        if _LIST.fullmatch(said) or _ADD.fullmatch(said) or _DROP.fullmatch(said):
            self.load()
        if _LIST.fullmatch(said):
            return "\n".join(f"• {x}" for x in self.facts) or "Nothing yet. Say: remember that my manager is Priya."
        if m := _IN_APP.fullmatch(said):
            app, note = [g.strip() for g in m.groups() if g]
            if _SECRET.search(note):
                return "I do not keep passwords, PINs, codes, or card and ID numbers. A password manager is the right place."
            self.load()
            fact = f"In {app}: {' '.join(note.split())[:280]}"
            self.facts = [*[x for x in self.facts if x.casefold() != fact.casefold()], fact][-LIMIT:]
            self._save()
            return f"In {app} I will do that from now on: {note}"
        if m := _ADD.fullmatch(said):
            fact = " ".join(next(g for g in m.groups() if g).split())[:300]
            if _SECRET.search(fact):
                return "I do not keep passwords, PINs, codes, or card and ID numbers. A password manager is the right place."
            if fact.casefold() not in {x.casefold() for x in self.facts}:
                self.facts = [*self.facts, fact][-LIMIT:]
                self._save()
            return f"I will remember: {fact}"
        if self.facts and (m := _DROP.fullmatch(said)):
            wanted = next(g for g in m.groups() if g)
            best = max(self.facts, key=lambda x: fuzz.token_set_ratio(x.lower(), wanted.lower()))
            if fuzz.token_set_ratio(best.lower(), wanted.lower()) >= 75:
                self.facts.remove(best)
                self._save()
                return f"Forgotten: {best}"
        return None

    def about(self, request: str, most: int = 10, app: str = "") -> list[str]:
        """The facts that matter for this request. Few, because every extra line slows the first step. A note for one app is for that app only."""
        here = f"{app} {request}".lower()
        notes = [x for x in self.facts if (m := _NOTE.match(x)) and re.search(rf"\b{re.escape(m[1].lower())}\b", here)]
        facts = [x for x in self.facts if not _NOTE.match(x)]
        if len(facts) <= most:
            return [*notes, *facts]
        return [*notes, *sorted(facts, key=lambda x: -fuzz.token_set_ratio(x.lower(), request.lower()))[:most]]

    def add(self, fact: str) -> str:
        return self.command(f"remember that {fact}") or "I could not keep that."

    def drop(self, number: int) -> None:
        self.load()
        if 0 <= number < len(self.facts):
            del self.facts[number]
            self._save()


_TEACH = re.compile(r"(?:when(?:ever)?|if) i say [\"“']?(.+?)[\"”']?(?:,| then| you should| do| it means| i mean)+ (.+)|"
                    r"(?:jab|agar) (?:main|mai|mein) (?:bolu|bolun|kahu|kahun|bolo)(?: ki)? [\"“']?(.+?)[\"”']?,? (?:to|tab|toh) (.+)|"
                    r"(?:jab|agar) (?:main|mai|mein) [\"“']?(.+?)[\"”']? (?:bolu|bolun|kahu|kahun|bolo)(?: ga| gi)?,? (?:to |tab |toh )?(.+)", re.I | re.S)
_MEANT = re.compile(r"(?:no|nahi|nahin|nope|arre nahi)?[, ]*(?:i (?:meant|mean|said|wanted)|mera matlab(?: tha| hai)?|matlab)[: ]+(?:to )?(.+)", re.I | re.S)
_UNTEACH = re.compile(r"(?:forget|remove|delete) (?:the )?(?:command|shortcut|routine) (.+)", re.I)


class Lessons:
    """Commands the owner made up ("when I say good night, turn on dark mode and lock the screen"), and requests they corrected.

    Both only ever come from the owner's own words. Whatever they lead to still passes the safety gate."""

    def __init__(self, path: Path | None = None):
        self.path, self.taught, self.fixed, self.wrong = path, {}, {}, []
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.taught = {str(k): str(v) for k, v in data.get("taught", {}).items()}
                self.fixed = {str(k): str(v) for k, v in data.get("fixed", {}).items()}
                self.wrong = [str(x) for x in data.get("wrong", [])]
            except (OSError, ValueError, AttributeError):
                pass

    @staticmethod
    def _key(said: str) -> str:
        return " ".join(re.sub(r"[^\w\s]", " ", said.lower()).split())

    def _save(self) -> None:
        if self.path:
            _atomic_write(self.path, json.dumps({"taught": self.taught, "fixed": self.fixed, "wrong": self.wrong}, ensure_ascii=False, indent=1))

    def teach(self, said: str, means: str) -> str:
        key = self._key(said)
        if len(key) < 2 or not means.strip() or key == self._key(means):
            return "Tell me both parts, like: when I say good night, lock the screen."
        self.taught[key] = means.strip()[:500]
        if len(self.taught) > LIMIT:
            self.taught = dict(list(self.taught.items())[-LIMIT:])
        self._save()
        return f"Learned. “{said.strip()}” now means: {means.strip()}"

    def forget(self, said: str) -> bool:
        gone = self.taught.pop(self._key(said), None) or self.fixed.pop(self._key(said), None)
        if gone:
            self._save()
        return bool(gone)

    def command(self, request: str) -> str | None:
        said = request.strip().rstrip(".?!।")
        if m := _TEACH.fullmatch(said):
            said, means = [g for g in m.groups() if g]
            return self.teach(said, means)
        if (m := _UNTEACH.fullmatch(said)) and self._key(m[1]) in self.taught:
            self.forget(m[1])
            return f"Forgotten: {m[1]}"
        return None

    def correction(self, request: str, last: str) -> str | None:
        """'No, I meant open Notes' after a request that went wrong. Returns what they meant, and remembers it."""
        m = _MEANT.fullmatch(request.strip().rstrip(".?!।"))
        if not m:
            return None
        meant = m[1].strip()
        if last and len(last.split()) <= 8 and self._key(last) != self._key(meant):
            self.fixed[self._key(last)] = meant[:300]
            self.fixed = dict(list(self.fixed.items())[-200:])
            self._save()
        return meant

    def means(self, request: str) -> str | None:
        key = self._key(request)
        return self.taught.get(key) or self.fixed.get(key)

    def rate(self, request: str, good: bool) -> None:
        key = self._key(request)
        self.wrong = [w for w in self.wrong if w != key] + ([] if good else [key])
        self.wrong = self.wrong[-200:]
        if not good:
            self.fixed.pop(key, None)  # the correction itself was wrong
        self._save()

    def went_wrong(self, request: str) -> bool:
        """This request, or one much like it, was marked wrong before."""
        key = self._key(request)
        return any(not match.opposed(key, w) and fuzz.token_sort_ratio(key, w) >= 85 for w in self.wrong)
