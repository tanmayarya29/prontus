"""X keysym numbers, used by both X11 and Wayland. Nothing here imports a platform library."""

from __future__ import annotations

SYMS = {
    "return": 0xFF0D,
    "tab": 0xFF09,
    "space": 0x20,
    "delete": 0xFF08,
    "forwarddelete": 0xFFFF,
    "escape": 0xFF1B,
    "home": 0xFF50,
    "left": 0xFF51,
    "up": 0xFF52,
    "right": 0xFF53,
    "down": 0xFF54,
    "pageup": 0xFF55,
    "pagedown": 0xFF56,
    "end": 0xFF57,
    **{f"f{n}": 0xFFBD + n for n in range(1, 13)},
    "ctrl": 0xFFE3,
    "shift": 0xFFE1,
    "alt": 0xFFE9,
    "win": 0xFFEB,
    "printscreen": 0xFF61,
    "mediaplay": 0x1008FF14,
    "mediaprevious": 0x1008FF16,
    "medianext": 0x1008FF17,
    "volumedown": 0x1008FF11,
    "volumemute": 0x1008FF12,
    "volumeup": 0x1008FF13,
}


def keysym(ch: str) -> int:
    if ch in SYMS:
        return SYMS[ch]
    code = ord(ch)
    return code if 0x20 <= code <= 0xFF else 0x01000000 | code
