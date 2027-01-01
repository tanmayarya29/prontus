"""Skills teach Prontus an app: phrases that run fixed steps with no model, and tips for the model.

A skill is a small text file, not code. It can only use the steps below, and every step still passes the safety gate.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote_plus

from prontus.pc.keys import native
from prontus.reflex import _SECOND_REQUEST, clean, parse_keys
from prontus.safety import PICK
from prontus.types import Step

ALLOWED = {"open", "url", "press", "pick", "type", "click", "scroll", "wait"}
SLOT = re.compile(r"\{(\w+)\}")


_POINTS = re.compile(r"(this|that|it|these|those|him|her|them|my|the (page|file|first|last|latest))\b", re.I)


class SkillError(ValueError):
    pass


@dataclass
class Command:
    say: list[str]
    steps: list[tuple[str, str]]
    patterns: list[re.Pattern] = field(default_factory=list)


@dataclass
class Skill:
    name: str
    about: str = ""
    app: str = ""
    tips: str = ""
    commands: list[Command] = field(default_factory=list)
    builtin: bool = False


def _pattern(phrase: str) -> re.Pattern:
    parts, at = [], 0
    for m in SLOT.finditer(phrase):
        parts += [re.escape(phrase[at:m.start()]), f"(?P<{m[1]}>.+?)"]
        at = m.end()
    parts.append(re.escape(phrase[at:]))
    return re.compile("".join(parts).replace(r"\ ", r"\s+"), re.I | re.S)


def parse(text: str, where: str = "skill") -> Skill:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise SkillError(f"{where}: {e}") from e
    if not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise SkillError(f"{where}: a skill needs a name")
    skill = Skill(raw["name"].strip()[:60], str(raw.get("about", ""))[:200], str(raw.get("app", "")),
                  str(raw.get("tips", ""))[:1500])
    for entry in raw.get("command", []):
        say = entry.get("say", [])
        say = [say] if isinstance(say, str) else say
        steps: list[tuple[str, str]] = []
        for step in entry.get("steps", []):
            if not (isinstance(step, list) and len(step) == 2 and step[0] in ALLOWED):
                raise SkillError(f"{where}: {step!r} is not a step. Use one of {', '.join(sorted(ALLOWED))} and one value")
            kind, value = step[0], str(step[1])
            if kind in {"press", "pick"} and not parse_keys(value):
                raise SkillError(f"{where}: I do not know the keys {value!r}")
            if kind == "wait" and not re.fullmatch(r"\d+(\.\d+)?", value):
                raise SkillError(f"{where}: wait needs a number of seconds")
            if kind == "url" and not re.match(r"https://[^{}/]+(/|$)", value):
                raise SkillError(f"{where}: an address must start with https and a fixed site")
            steps.append((kind, value))
        if not say or not steps or not all(isinstance(p, str) and len(SLOT.sub("", p).strip()) >= 3 for p in say):
            raise SkillError(f"{where}: every command needs steps, and phrases with some fixed words")
        known = [set(SLOT.findall(p)) for p in say]
        if any(used - names for _, value in steps for used in [set(SLOT.findall(value))] for names in known):
            raise SkillError(f"{where}: a step uses a {{slot}} that one of its phrases does not have")
        skill.commands.append(Command(say, steps, [_pattern(p) for p in say]))
    return skill


def _fill(kind: str, value: str, slots: dict[str, str]) -> Step:
    put = quote_plus if kind == "url" else str
    text = SLOT.sub(lambda m: put(slots[m[1]]), value)
    if kind in {"press", "pick"}:
        return Step("press", keys=native(parse_keys(text) or ""), label=PICK if kind == "pick" else "")
    if kind == "wait":
        return Step("wait", seconds=min(float(text), 5))
    if kind == "scroll":
        return Step("scroll", direction=text if text in {"up", "down", "left", "right"} else "down")
    return Step("click", label=text) if kind == "click" else Step(kind, text=text)


class Skills:
    def __init__(self, folder: Path | None = None, builtin: bool = True):
        self.folder, self.problems = folder, []
        self.all: list[Skill] = []
        if folder and folder.is_dir():
            for path in sorted(folder.glob("*.toml")):
                try:
                    self.all.append(parse(path.read_text(encoding="utf-8"), path.name))
                except (SkillError, OSError, UnicodeDecodeError) as e:
                    self.problems.append(str(e))  # one broken file must not stop the rest
        if builtin:  # after the owner's own, so theirs win
            for item in sorted(files("prontus.skills").iterdir(), key=lambda p: p.name):
                if item.name.endswith(".toml"):
                    skill = parse(item.read_text(encoding="utf-8"), item.name)
                    skill.builtin = True
                    self.all.append(skill)

    def match(self, request: str) -> list[Step] | None:
        said = clean(request)
        for skill in self.all:
            for command in skill.commands:
                for pattern in command.patterns:
                    if m := pattern.fullmatch(said):
                        slots = {k: v.strip().strip("\"“”") for k, v in m.groupdict().items()}
                        # "translate this page" and "... and then open Mail" need somebody who understands them.
                        if any(_POINTS.match(v) or _SECOND_REQUEST.search(v) for v in slots.values()):
                            continue
                        return [_fill(kind, value, slots) for kind, value in command.steps]
        return None

    def tips(self, app: str) -> str:
        return " ".join(s.tips for s in self.all if s.tips and s.app.lower() == app.lower())

    def add(self, source: Path) -> Skill:
        skill = parse(source.read_text(encoding="utf-8"), source.name)
        self.folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, self.folder / f"{re.sub(r'[^a-z0-9]+', '-', skill.name.lower()).strip('-') or 'skill'}.toml")
        return skill
