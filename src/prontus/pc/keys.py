"""Shortcuts are written one way everywhere: the Mac's. `cmd` is the main modifier, which is Ctrl on a PC.

`canonical` runs before the safety gate, so that "ctrl+a" or "alt+f4" from a model are judged as what they do. `to_pc` runs
after it, when the keys are really pressed. Nothing here imports a platform library.
"""

from __future__ import annotations

MODS = ("cmd", "ctrl", "alt", "shift", "fn")
# What a Mac shortcut is on a PC, where swapping cmd for ctrl is not enough.
SPECIAL = {
    "cmd+q": "alt+f4",
    "cmd+tab": "alt+tab",
    "cmd+shift+tab": "alt+shift+tab",
    "cmd+left": "home",
    "cmd+right": "end",
    "cmd+up": "ctrl+home",
    "cmd+down": "ctrl+end",
    "cmd+shift+left": "shift+home",
    "cmd+shift+right": "shift+end",
    "cmd+shift+up": "ctrl+shift+home",
    "cmd+shift+down": "ctrl+shift+end",
    "cmd+[": "alt+left",
    "cmd+]": "alt+right",
    "cmd+shift+[": "ctrl+pageup",
    "cmd+shift+]": "ctrl+pagedown",
    "alt+left": "ctrl+left",
    "alt+right": "ctrl+right",
    "alt+shift+left": "ctrl+shift+left",
    "alt+shift+right": "ctrl+shift+right",
    "alt+delete": "ctrl+delete",
    "cmd+delete": "forwarddelete",
    "cmd+shift+z": "ctrl+y",
}
_BACK = {"alt+f4": "cmd+q", "ctrl+y": "cmd+shift+z"}


def split(keys: str) -> tuple[list[str], str]:
    *mods, last = keys.split("+") if not keys.endswith("++") else [*keys[:-2].split("+"), "="]
    return [m for m in mods if m], last


def join(mods: set[str] | list[str], last: str) -> str:
    return "+".join([*(m for m in MODS if m in mods), last])


def canonical(keys: str) -> str:
    """As a PC user or a model on a PC may write it -> the one spelling the safety gate knows."""
    if not keys:
        return keys
    mods, last = split(keys)
    held = {"cmd" if m == "ctrl" else m for m in mods}
    written = join(mods, last)
    return _BACK.get(written) or join(held, last)


def to_pc(keys: str, terminal: bool = False) -> tuple[list[str], str]:
    """The canonical shortcut -> the modifiers and key to press. In a terminal, copy and paste need Shift as well."""
    mods, last = split(keys)
    written = join(mods, last)
    if terminal and "cmd" in mods:
        return split(join({"ctrl", "shift", *(m for m in mods if m != "cmd")}, last))
    written = SPECIAL.get(written, written)
    mods, last = split(written)
    return ["ctrl" if m == "cmd" else m for m in mods if m != "fn"], last
