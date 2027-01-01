"""Shortcuts are written one way everywhere: the Mac's. `cmd` is the main modifier, which is Ctrl on a PC.

`canonical` runs before the safety gate, so that "ctrl+a" or "alt+f4" from a model are judged as what they do. `to_pc` runs
after it, when the keys are really pressed. Nothing here imports a platform library.
"""

from __future__ import annotations

import re
import sys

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
_CTRL_STAYS = {"tab", "pageup", "pagedown"}  # the same on both: changing these would switch apps instead
_CTRL_IS_ALT = {"left", "right", "delete"}  # by the word


def split(keys: str) -> tuple[list[str], str]:
    *mods, last = keys.split("+") if not keys.endswith("++") else [*keys[:-2].split("+"), "="]
    return [m for m in mods if m], last


def join(mods: set[str] | list[str], last: str) -> str:
    return "+".join([*(m for m in MODS if m in mods), last])


def canonical(keys: str) -> str:
    """A shortcut written the PC way -> the one spelling the safety gate knows. Mac spellings come through unchanged."""
    if not keys:
        return keys
    mods, last = split(keys)
    if not re.fullmatch(r"f\d\d?", last):  # a PC has no fn key: left in, "fn+a" would slip past the gate and press "a"
        mods = [m for m in mods if m != "fn"]
    written = join(mods, last)
    if written in _BACK:
        return _BACK[written]
    if "ctrl" not in mods or "cmd" in mods or last in _CTRL_STAYS:
        return written
    if last in _CTRL_IS_ALT:
        return join({"alt" if m == "ctrl" else m for m in mods}, last)
    if last in {"home", "end"}:
        return join({"cmd" if m == "ctrl" else m for m in mods}, "up" if last == "home" else "down")
    return join({"cmd" if m == "ctrl" else m for m in mods}, last)


def native(keys: str) -> str:
    """For keys that were just said or written by a model. On a Mac they are already right."""
    return keys if sys.platform == "darwin" else canonical(keys)


def to_pc(keys: str, terminal: bool = False) -> tuple[list[str], str]:
    """The canonical shortcut -> the modifiers and key to press. In a terminal, copy and paste need Shift as well."""
    mods, last = split(keys)
    written = join(mods, last)
    if terminal and "cmd" in mods:
        return split(join({"ctrl", "shift", *(m for m in mods if m != "cmd")}, last))
    written = SPECIAL.get(written, written)
    mods, last = split(written)
    return ["ctrl" if m == "cmd" else m for m in mods if m != "fn"], last
