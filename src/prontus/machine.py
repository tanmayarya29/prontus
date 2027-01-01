"""What this Mac has: which apps, which AI tools, which browser opens links. Names only, never what is inside them.

"open my browser" and "do I have Claude?" are answered from here, and the model gets a short version with every request.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

# What an app is for, the owner's likely favourite first.
KINDS = {
    "browser": ["Google Chrome", "Arc", "Brave Browser", "Firefox", "Microsoft Edge", "Zen", "Dia", "Comet", "Vivaldi", "Opera", "Safari"],
    "email": ["Microsoft Outlook", "Spark", "Superhuman", "Mail"],
    "calendar": ["Notion Calendar", "Fantastical", "Calendar"],
    "notes": ["Notes", "Notion", "Obsidian", "Bear", "Craft", "Notepad", "Text Editor", "Mousepad"],
    "reminders": ["Things3", "Todoist", "Reminders"],
    "code editor": ["Cursor", "Visual Studio Code", "Windsurf", "Zed", "IntelliJ IDEA", "PyCharm", "Xcode", "Sublime Text"],
    "terminal": ["iTerm", "Ghostty", "Warp", "Terminal", "Windows Terminal", "Konsole", "Windows PowerShell"],
    "music": ["Spotify", "Music"],
    "chat": ["WhatsApp", "Slack", "Telegram", "Discord", "Microsoft Teams", "Messages"],
    "video calls": ["zoom.us", "Microsoft Teams", "Google Meet", "Webex", "FaceTime"],
    "documents": ["Microsoft Word", "Pages"],
    "spreadsheets": ["Microsoft Excel", "Numbers"],
    "presentations": ["Microsoft PowerPoint", "Keynote"],
    "files": ["Finder", "File Explorer", "Files", "Dolphin", "Thunar"],
    "photos": ["Photos"],
    "settings": ["System Settings", "Settings"],
    "calculator": ["Calculator"],
    "design": ["Figma", "Sketch"],
}
# How people ask for them.
WORDS = {
    "browser": "browser|web browser|internet browser", "email": "email|e-?mail app|mail app|inbox|mailbox",
    "calendar": "calendar", "notes": "notes app|notepad|note app", "reminders": "to-?do app|to-?do list|todo list|task app|tasks app",
    "code editor": "code editor|editor|ide|coding app", "terminal": "terminal|command line|shell",
    "music": "music|music app|music player|songs", "chat": "chat app|messenger|messaging app",
    "video calls": "video call app|meeting app", "documents": "word processor", "spreadsheets": "spreadsheet app|spreadsheets",
    "presentations": "presentation app", "files": "files|file manager|my files", "photos": "photos|gallery|pictures",
    "settings": "settings|system settings|mac settings|computer settings", "calculator": "calculator|calc", "design": "design app",
}
_WORDS = {k: re.compile(rf"(?:my |the |a |default )*(?:{v})", re.I) for k, v in WORDS.items()}
# AI tools by app name and by command. Either one means it is here.
AI = {
    "Claude": (("Claude",), ()), "Claude Code": ((), ("claude",)), "ChatGPT": (("ChatGPT", "ChatGPT Atlas"), ()),
    "Codex": (("Codex", "Codex Computer Use"), ("codex",)), "Gemini": (("Gemini",), ("gemini",)),
    "GitHub Copilot": ((), ("copilot",)), "Cursor": (("Cursor",), ("cursor",)), "Windsurf": (("Windsurf",), ()),
    "Ollama": (("Ollama",), ("ollama",)), "LM Studio": (("LM Studio",), ("lms",)), "Perplexity": (("Perplexity", "Comet"), ()),
    "Raycast": (("Raycast",), ()),
}
USUAL = [os.path.expanduser(p) for p in (
    "~/.local/bin", "~/.claude/local", "~/.npm-global/bin", "~/.bun/bin", "~/.volta/bin", "/opt/homebrew/bin", "/usr/local/bin")]


def which(name: str) -> str | None:
    """Apps opened from Finder get a short PATH, so look in the usual places too, including every version nvm has."""
    nvm = sorted(Path("~/.nvm/versions/node").expanduser().glob("*/bin"), reverse=True)
    return shutil.which(name, path=os.pathsep.join([os.environ.get("PATH", ""), *USUAL, *map(str, nvm)]))


@dataclass
class Machine:
    apps: list[str] = field(default_factory=list)
    browser: str = ""                                    # the one that opens links
    commands: dict[str, str] = field(default_factory=dict)  # AI command line tools and where they are
    models: list[str] = field(default_factory=list)      # models Ollama has downloaded

    @classmethod
    def scan(cls, apps: list[str], browser: str = "", models: list[str] = ()) -> Machine:
        found = {c: p for _, commands in AI.values() for c in commands if (p := which(c))}
        return cls(sorted(apps, key=str.lower), browser, found, list(models))

    @property
    def ai(self) -> list[str]:
        have = set(self.apps)
        return [n for n, (apps, commands) in AI.items() if have & set(apps) or any(c in self.commands for c in commands)]

    def of(self, kind: str) -> list[str]:
        have = [a for a in KINDS.get(kind, []) if a in self.apps]
        if kind == "browser" and self.browser in self.apps:
            have = [self.browser, *(a for a in have if a != self.browser)]
        return have

    def meant(self, spoken: str) -> str | None:
        """'my browser' -> 'Google Chrome'. None if it is not a kind of app, or this Mac has none."""
        for kind, pattern in _WORDS.items():
            if pattern.fullmatch(spoken.strip()):
                return next(iter(self.of(kind)), None)
        return None

    def about(self) -> str:
        """The part every model is told. It stays the same between requests, so the model reads it once and keeps it."""
        lines = [f"- {kind}: {', '.join(names[:4])}" for kind in KINDS if (names := self.of(kind))]
        named = {n for kind in KINDS for n in self.of(kind)}
        rest = [a for a in self.apps if a not in named and a not in _DULL]
        if self.ai:
            lines.append(f"- AI tools: {', '.join(self.ai)}")
        if rest:
            lines.append(f"- other apps: {', '.join(rest[:45])}")
        return "\nThis Mac has (first in each line is the owner's usual one):\n" + "\n".join(lines) + "\n" if lines else ""


_DULL = {"Audio MIDI Setup", "Bluetooth File Exchange", "Boot Camp Assistant", "ColorSync Utility", "Console", "Digital Color Meter",
         "Directory Utility", "Grapher", "Migration Assistant", "Script Editor", "System Information", "VoiceOver Utility", "Chess",
         "Stickies", "Image Capture", "Mission Control", "Launchpad", "Siri", "Time Machine", "Font Book", "Automator", "Prontus",
         "AirPort Utility", "Screen Sharing", "Print Center", "Archive Utility", "Install macOS"}
