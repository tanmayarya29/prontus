"""Settings from ~/.prontus/config.toml, with PRONTUS_* environment overrides."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field, fields, replace  # noqa: F401  replace is used by others
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path(os.environ.get("PRONTUS_HOME", "~/.prontus")).expanduser()

DEFAULT_KEYS = {"ctrl+alt+space": "show", "ctrl+alt+m": "talk", "ctrl+alt+.": "stop"}
WORDS = {"show": "show or hide the bar", "talk": "turn the microphone on or off", "stop": "stop what is running"}

TEMPLATE = """\
# Prontus settings. Delete a line to go back to its default.

# What you call it. Say it before a request if you like: "Prontus, open Notes". Change it with: prontus name Jarvis
name = "{name}"

# Who plans the requests that need thinking:
#   "ollama"       a model on this Mac (private, free, works offline)
#   "openai"       any OpenAI-compatible server, such as LM Studio or mlx_lm.server on this Mac
#   "claude-code"  your own Claude Code, signed in with your Claude plan (personal use on this Mac)
#                  Your own Gemini or OpenAI key, with nothing to download: prontus use gemini, or prontus use openai
#   "anthropic"    the Claude API with a key from ANTHROPIC_API_KEY (use this if you ship to others)
#   "none"         only commands that need no model
planner = "{planner}"

# Leave empty for the planner's default: qwen3.5:4b-mlx, haiku, or claude-haiku-5-5.
model = "{model}"

# true: refuse any planner that is not on this Mac, whatever the lines above say.
# Weather, web searches and speed tests you ask for still go online.
offline = {offline}

# A stronger model that takes over when a request is hard or the first one gets stuck: "claude-code", "groq", "openrouter",
# "gemini", "openai" (paid), or "" for never. It sees the text of the front window, so it also needs offline = false.
helper = ""

# Free online models that go first for everything else, quickest first, until their daily limit is used up: "groq,gemini".
# The text of the front window goes to them. Add their keys under Models.
fast = ""

# When another online helper is slow or has run out, Claude Code answers instead, if it is installed. Empty: never.
backup = "claude-code"

# Who sees and hears while you share your screen.
#   "auto"    Gemini Live when online with a key, otherwise local Ollama live mode
#   "gemini"  Gemini Live (needs a Gemini key and offline = false)
#   "ollama"  local Ollama on this Mac (private, works offline)
live_provider = "auto"
# Gemini Live model when using Gemini.
live_model = "gemini-live-1"
# Ollama model for local live mode. Empty picks the best installed vision-capable model, or falls back to model.
live_ollama_model = ""
# What it sees then: "window" is only the one in front, "screen" is everything on the main display.
live_view = "window"
# true: once you have agreed to share your screen it stays on whenever Prontus runs, until you say "stop sharing". Silence is not sent.
# false: only when you ask, and it ends after four quiet minutes.
live_always = false

# A phrase that the two ears on this Mac cannot make out: may Gemini listen to it? "ask" asks you once, then it is "on" or "off".
online_ear = "ask"

# Keeps an eye on the front window with this Mac's own text recognition, so that "what did that error say?" and "tell me when it is done"
# work. Ten minutes in memory, never on the disk. Goes to a model only when you ask about it.
watch = true

# A second speech model that reads every phrase again and knows your apps. More accurate, 840 MB once, about 1 GB of memory.
careful_ear = true
# Begin thinking while you pause, before it is sure that you are done. Saves up to a second, and now and then costs one model call.
think_ahead = true
# Once you have said "learn my voice" and read eight sentences aloud, only your voice counts. "Forget my voice" deletes it.
own_voice = true

# true: only ask before paying, deleting, and sending what you did not just tell it to send. false: ask before anything that changes something.
few_questions = true

# Speak short answers aloud with the Mac's own voice.
speak = false

# Let Apple Shortcuts, Siri and scripts send requests with: prontus ask "..."
# Every program you run can then use Prontus too. Risky steps still ask you first.
allow_scripts = {allow_scripts}

# Let it run terminal commands. It shows each command and waits for your yes, except a few that only look, like ls.
terminal = false

# How fast its pointer moves between steps: "fast" does not wait for it at all, "slow" is easy to follow.
pace = "normal"

# How it sits on the screen: "mini" is a small icon, "wide" is the bar, "auto" shrinks to the icon when it is not in use.
tray = "auto"

# true: with the microphone on, ignore talk that does not sound like a request. false: act on everything it hears.
careful = false

# Keep a list of what you asked, on this Mac only, so you can run it again. false keeps none.
history = true

# What you speak: "english", "hindi" or "both". Typing works in all of them either way.
language = "{language}"

# Keyboard shortcuts that work in every app. show, talk and stop are built in; anything else is a request.
# Add one with: prontus keys "ctrl+alt+n" "open Notes and press command n"
[keys]
"ctrl+alt+space" = "show"
"ctrl+alt+m" = "talk"
"ctrl+alt+." = "stop"
"""


@dataclass
class Config:
    name: str = "Prontus"
    allow_scripts: bool = False
    terminal: bool = False
    language: str = "english"
    keys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_KEYS))
    planner: str = "ollama"
    model: str = ""
    offline: bool = True
    helper: str = ""
    fast: str = ""
    backup: str = "claude-code"
    careful_ear: bool = True
    think_ahead: bool = True
    live_provider: str = "auto"
    live_model: str = "gemini-live-1"
    live_ollama_model: str = ""
    live_view: str = "window"
    live_always: bool = False
    online_ear: str = "ask"
    watch: bool = True
    own_voice: bool = True
    few_questions: bool = True
    pace: str = "normal"
    careful: bool = False
    history: bool = True
    tray: str = "auto"
    base_url: str = ""
    speak: bool = False
    max_rounds: int = 20
    confirm_all: bool = False
    pause_on_mouse: bool = True
    mic_silence: float = 0.5
    home: Path = HOME

    @property
    def model_name(self) -> str:
        return self.model or {"ollama": "qwen3.5:4b-mlx", "claude-code": "haiku", "anthropic": "claude-haiku-5-5"}.get(
            self.planner, "")

    @property
    def endpoint(self) -> str:
        return (self.base_url or {"openai": "http://127.0.0.1:1234/v1"}.get(self.planner, "http://127.0.0.1:11434")).rstrip("/")

    def check(self) -> None:
        check_name(self.name)
        if self.language not in {"english", "hindi", "both"}:
            raise ValueError('language must be "english", "hindi" or "both"')
        if self.helper not in {"", "claude-code", "anthropic", "groq", "openrouter", "gemini", "openai"}:
            raise ValueError(f"unknown helper {self.helper!r} in config.toml")
        if bad := [n for n in self.fast.replace(" ", "").split(",") if n and n not in {"groq", "openrouter", "gemini"}]:
            raise ValueError(f"unknown model in fast: {bad[0]!r}")
        if self.live_provider not in {"auto", "gemini", "ollama"}:
            raise ValueError('live_provider must be "auto", "gemini" or "ollama"')
        if self.live_view not in {"window", "screen"}:
            raise ValueError('live_view must be "window" or "screen"')
        if self.offline and self.live_ollama_model.strip().endswith(("-cloud", ":cloud")):
            raise ValueError("offline = true, but live_ollama_model sends data off this Mac. Use a local model or set offline = false.")
        if self.online_ear not in {"ask", "on", "off"}:
            raise ValueError('online_ear must be "ask", "on" or "off"')
        if self.pace not in {"fast", "normal", "slow"}:
            raise ValueError('pace must be "fast", "normal" or "slow"')
        if self.tray not in {"auto", "mini", "wide"}:
            raise ValueError('tray must be "auto", "mini" or "wide"')
        self.keys = {check_keys(k): v for k, v in self.keys.items() if v}
        if self.planner not in {"ollama", "openai", "claude-code", "anthropic", "none"}:
            raise ValueError(f"unknown planner {self.planner!r} in config.toml")
        if self.planner == "openai" and not self.model:
            raise ValueError('planner = "openai" needs a model name in config.toml')
        if self.offline and self.planner != "none" and not self.is_local:
            raise ValueError(f"offline = true, but planner {self.planner!r} sends your screen's text off this Mac. "
                             "Set offline = false to allow it, or use a local planner.")

    @property
    def is_local(self) -> bool:
        if self.planner in {"claude-code", "anthropic"}:
            return False
        if self.model_name.endswith(("-cloud", ":cloud")):  # Ollama passes these on to its own servers
            return False
        host = urlsplit(self.endpoint).hostname or ""
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return host == "localhost"


TAKEN = {
    "open", "close", "click", "press", "type", "scroll", "go", "search", "find", "show", "stop", "cancel",
    "save", "send", "delete", "undo", "redo", "copy", "paste", "select", "new", "back", "next", "yes", "no",
    "hey", "ok", "okay", "hi", "please",
}


def check_name(name: str) -> str:
    # Letters, marks and digits of any script. \w alone would refuse Hindi vowel signs.
    fine = all(unicodedata.category(c)[0] in "LMN" or c in " '-" for c in name)
    if not (fine and 2 <= len(name) <= 24 and name == name.strip() and name[0].isalnum()):
        raise ValueError("a name needs 2 to 24 letters, digits or spaces")
    if name.split()[0].lower() in TAKEN:
        raise ValueError(f"{name.split()[0]!r} is also a command, so it would be confusing as a name")
    return name


def check_keys(spoken: str) -> str:
    from prontus.reflex import parse_keys

    keys = parse_keys(spoken)
    if keys is None:
        raise ValueError(f"I do not know the shortcut {spoken!r}. Write it like ctrl+alt+n")
    held = set(keys.split("+")[:-1])
    if not held & {"ctrl", "alt"}:
        raise ValueError(f"{spoken!r} would clash with normal typing or an app's own shortcut. Include ctrl or alt")
    return keys


def set_key(spoken: str, request: str, path: Path | None = None) -> str:
    """Add, change or (with an empty request) remove one shortcut, and leave the rest of the file alone."""
    path = path or HOME / "config.toml"
    keys = check_keys(spoken)
    text = path.read_text() if path.exists() else ""
    if not re.search(r"(?m)^\[keys\]\s*$", text):  # a file from before shortcuts existed
        text = text.rstrip("\n") + "\n\n[keys]\n" + "".join(f'"{k}" = "{v}"\n' for k, v in DEFAULT_KEYS.items())
    head, table = re.split(r"(?m)^\[keys\]\s*?\n", text, maxsplit=1)
    rows = [row for row in table.splitlines() if not row.startswith(f'"{keys}"')]
    if request:
        rows.append(f"{json.dumps(keys)} = {json.dumps(request, ensure_ascii=False)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{head}[keys]\n" + "\n".join(rows) + "\n")
    return keys


def set_value(name: str, value: bool | str, path: Path | None = None) -> None:
    path = path or HOME / "config.toml"
    line = f"{name} = {json.dumps(value, ensure_ascii=False)}"
    text = path.read_text() if path.exists() else ""
    text, found = re.subn(rf"(?m)^{name}\s*=.*$", lambda m: line, text, count=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if found else f"{line}\n{text}")


PACE = {"fast": 0.0, "normal": 0.28, "slow": 0.9}


def rename(name: str, path: Path | None = None) -> None:
    """Change only the name line, and leave the rest of the owner's file alone."""
    path = path or HOME / "config.toml"
    line = f'name = "{check_name(name)}"'
    text = path.read_text() if path.exists() else ""
    text, found = re.subn(r"(?m)^name\s*=.*$", lambda m: line, text, count=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if found else f"{line}\n{text}")


def load(path: Path | None = None) -> Config:
    path = path or HOME / "config.toml"
    data: dict = {}
    if path.exists():
        data = tomllib.loads(path.read_text())
    known = {f.name: f for f in fields(Config) if f.name != "home"}
    if unknown := set(data) - set(known):
        raise ValueError(f"unknown setting in {path}: {', '.join(sorted(unknown))}")
    if not isinstance(data.get("keys", {}), dict) or not all(isinstance(v, str) for v in data.get("keys", {}).values()):
        raise ValueError(f"every shortcut under [keys] in {path} needs a request in quotes")
    for name in known.keys() - {"keys"}:
        if (raw := os.environ.get(f"PRONTUS_{name.upper()}")) is not None:
            default = getattr(Config, name)
            data[name] = raw.lower() in {"1", "true", "yes"} if isinstance(default, bool) else type(default)(raw)
    cfg = Config(**data)
    cfg.check()
    return cfg


def recommend(ram_gb: float) -> str:
    """The -mlx builds are the ones Ollama runs on Apple's MLX engine."""
    if ram_gb >= 24:
        return "qwen3.5:9b-mlx"
    if ram_gb >= 14:
        return "qwen3.5:4b-mlx"
    return "qwen3.5:2b-mlx"
