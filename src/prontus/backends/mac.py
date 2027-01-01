"""macOS: read controls through the Accessibility API, act through it when possible, else send real input events.

Pressing a control through Accessibility takes about a millisecond, does not move the pointer, and cannot land on
the wrong pixel. Screenshots are only a fallback, for the planner.
"""

from __future__ import annotations

import ctypes
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import ApplicationServices as AS
import Quartz
from AppKit import NSURL, NSData, NSEvent, NSPasteboard, NSRunningApplication, NSWorkspace

from prontus import artist, eyes
from prontus.backends.base import ActionFailed
from prontus.personal import Diary
from prontus.power import on_battery
from prontus.reflex import BROWSERS
from prontus.safety import DRAWN, FORBIDDEN_APPS
from prontus.sight import HIGH, WIDE, WIDEST, Frame, View, Watcher
from prontus.system import FOLDERS, PAGES, SERIOUS
from prontus.types import Element, Rect, Snapshot, Step

MARK = 0x4A484154  # stamped on every event we post, so the owner's own input can be told apart
AX_TIMEOUT = 0.6
WALK_SECONDS, WALK_NODES = 0.7, 2500
CANNOT_COMPLETE = -25204  # the app was too busy to answer; the action may well have happened

ATTRS = ["AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXPosition", "AXSize", "AXEnabled",
         "AXFocused", "AXPlaceholderValue", "AXHelp", "AXChildren"]
WINDOW_ATTRS = ["AXTitle", "AXSubrole", "AXModal", "AXChildren", "AXPosition", "AXSize", "AXDefaultButton"]
VIRTUAL_KEYS = {36: "return", 48: "tab", 49: "space", 51: "delete", 53: "escape", 76: "return", 115: "home", 116: "pageup",
                117: "forwarddelete", 119: "end", 121: "pagedown", 123: "left", 124: "right", 125: "down", 126: "up",
                96: "f5", 97: "f6", 98: "f7", 99: "f3", 100: "f8", 101: "f9", 103: "f11", 109: "f10", 111: "f12",
                118: "f4", 120: "f2", 122: "f1"}
ROLES = {
    "AXButton": "button", "AXDisclosureTriangle": "button", "AXLink": "link", "AXCheckBox": "checkbox",
    "AXSwitch": "checkbox", "AXTextField": "field", "AXTextArea": "field", "AXComboBox": "field",
    "AXSearchField": "field", "AXPopUpButton": "popup", "AXMenuButton": "popup", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menu", "AXRow": "row", "AXCell": "cell", "AXStaticText": "text", "AXHeading": "text",
    "AXSlider": "slider", "AXRadioButton": "radio", "AXImage": "image",
}
CONTAINERS_WITH_ROWS = {"AXTable", "AXOutline", "AXList"}
BORROWS_LABEL = {"button", "link", "row", "cell", "radio", "tab", "popup", "checkbox"}
PRESSABLE = {"button", "link", "checkbox", "popup", "menuitem", "menu", "radio", "tab"}

KEYCODES = {
    **dict(zip("asdfghzxcv", range(10), strict=True)), "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29,
    "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41,
    "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50, "delete": 51,
    "escape": 53, "f5": 96, "f6": 97, "f7": 98, "f3": 99, "f8": 100, "f9": 101, "f11": 103, "f10": 109, "f12": 111,
    "home": 115, "pageup": 116, "forwarddelete": 117, "f4": 118, "end": 119, "f2": 120, "pagedown": 121, "f1": 122,
    "left": 123, "right": 124, "down": 125, "up": 126,
}
FLAGS = {"cmd": Quartz.kCGEventFlagMaskCommand, "shift": Quartz.kCGEventFlagMaskShift,
         "alt": Quartz.kCGEventFlagMaskAlternate, "ctrl": Quartz.kCGEventFlagMaskControl,
         "fn": Quartz.kCGEventFlagMaskSecondaryFn}


_CARBON = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon") if sys.platform == "darwin" else None


def trusted(prompt: bool = False) -> bool:
    return bool(AS.AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": prompt}))


def can_see_screen(prompt: bool = False) -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess() or (prompt and Quartz.CGRequestScreenCaptureAccess()))


def _plain(value: Any) -> Any:
    """Unwrap one Accessibility value. Missing attributes come back as an error wrapped in an AXValue."""
    if value is None or not isinstance(value, AS.AXValueRef):
        return value
    kind = AS.AXValueGetType(value)
    if kind not in {AS.kAXValueCGPointType, AS.kAXValueCGSizeType}:
        return None
    ok, inner = AS.AXValueGetValue(value, kind, None)
    return inner if ok else None


def _get(node: Any, name: str) -> Any:
    error, value = AS.AXUIElementCopyAttributeValue(node, name, None)
    return _plain(value) if error == 0 else None


def _read(node: Any, attrs: list[str] = ATTRS) -> dict[str, Any]:
    error, values = AS.AXUIElementCopyMultipleAttributeValues(node, attrs, 0, None)
    if error != 0 or values is None:
        return {}
    return {name: _plain(v) for name, v in zip(attrs, values, strict=False)}


def locked() -> bool:
    """Whether the screen is locked or somebody else is logged in: then nobody is there to ask for anything."""
    now = Quartz.CGSessionCopyCurrentDictionary()
    return now is None or bool(now.get("CGSSessionScreenIsLocked")) or not now.get("kCGSSessionOnConsoleKey", True)


def idle() -> float:
    """Seconds since the owner last touched the keyboard, mouse or trackpad."""
    return float(Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGAnyInputEventType))


def _text(value: Any, most: int = 300) -> str:
    return " ".join(value.split())[:most] if isinstance(value, str) else ""


def _rect(a: dict[str, Any]) -> Rect | None:
    pos, size = a.get("AXPosition"), a.get("AXSize")
    if pos is None or size is None:
        return None
    return Rect(float(pos.x), float(pos.y), float(size.width), float(size.height))


def _box(window: Any) -> Rect | None:
    return _rect({"AXPosition": _get(window, "AXPosition"), "AXSize": _get(window, "AXSize")})


def _overlap(a: Rect, b: Rect) -> Rect | None:
    x, y = max(a.x, b.x), max(a.y, b.y)
    w, h = min(a.x + a.w, b.x + b.w) - x, min(a.y + a.h, b.y + b.h) - y
    return Rect(x, y, w, h) if w > 0 and h > 0 else None


def _element(node: Any, a: dict[str, Any], number: int) -> Element | None:
    role = ROLES.get(a.get("AXRole") or "")
    if role is None:
        return None
    sub = a.get("AXSubrole") or ""
    if role == "radio" and sub == "AXTabButton":
        role = "tab"
    secure = sub == "AXSecureTextField"
    value = a.get("AXValue")
    label = _text(a.get("AXTitle")) or _text(a.get("AXDescription"))
    if role == "text":
        label = label or _text(value)
        value = None
    elif role == "field":
        label = label or _text(a.get("AXPlaceholderValue"))
    label = label or _text(a.get("AXHelp"))
    if not label and role in {"field", "checkbox", "radio", "popup", "slider"}:
        # Native macOS forms often associate a separate label node via AXTitleUIElement.
        title_el = _get(node, "AXTitleUIElement")
        if title_el is not None:
            label = _text(_get(title_el, "AXValue")) or _text(_get(title_el, "AXTitle"))
    if not label and sub.endswith("Button") and role == "button":
        label = sub[2:-6]  # AXCloseButton -> Close
    if isinstance(value, bool | int | float) and role in {"checkbox", "radio", "tab"}:
        value = "on" if value else "off"
    return Element(number, role, label, _rect(a), "" if secure else _text(value), a.get("AXEnabled") is not False,
                   bool(a.get("AXFocused")), secure, role in PRESSABLE, node)


class MacBackend:
    def __init__(self) -> None:
        self._paths = _find_apps()
        self._by_path = {str(p): name for name, p in self._paths.items()}
        self.interrupted = lambda: False
        self.diary = Diary()
        self._names: dict[int, str] = {}
        self._woken: set[int] = set()
        self._film: subprocess.Popen | None = None
        self._read: tuple[bytes, list[Element]] = (b"", [])
        self._quick_shot = True
        self._capture_bin = _capture_tool()
        self._kinds: dict[str, str] = {}
        self._menus: dict[int, tuple[float, list[Element]]] = {}
        self._source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
        self._system = AS.AXUIElementCreateSystemWide()
        AS.AXUIElementSetMessagingTimeout(self._system, AX_TIMEOUT)

    # ---- looking

    def apps(self) -> list[str]:
        return list(self._paths)

    def shown_as(self, name: str) -> str:
        """YouTube installed from Chrome lives in "Chrome Apps", and its window belongs to Google Chrome."""
        path = self._paths.get(name)
        folder = path.parent.name.removesuffix(".localized") if path else ""
        return next((b for b in self._paths if folder == f"{b} Apps" or folder == f"{b.removeprefix('Google ').removeprefix('Microsoft ')} Apps"), "")

    @staticmethod
    def browser() -> str:
        """The app that opens links."""
        url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(NSURL.URLWithString_("https://example.com"))
        return Path(str(url.path())).stem if url else ""

    def commands(self) -> list[tuple[str, str, str]]:
        """Every command in the front app's menus: its name, the menu it is in, and its shortcut."""
        _, app = self._front()
        bar, end, out = _get(app, "AXMenuBar"), time.monotonic() + 1.5, []
        for top in (_get(bar, "AXChildren") or [])[1:] if bar is not None else []:
            name, stack = _text(_get(top, "AXTitle")), [top]
            while stack and len(out) < 500 and time.monotonic() < end:
                node = stack.pop()
                a = _read(node)
                children = list(a.get("AXChildren") or [])
                if not children and a.get("AXRole") == "AXMenuItem" and (label := _text(a.get("AXTitle"))):
                    out.append((label, name, _shortcut(node)))
                stack.extend(reversed(children))
        return out

    def _front(self) -> tuple[int, Any]:
        if not trusted():
            raise ActionFailed("I need permission first: System Settings > Privacy & Security > Accessibility (Device Control "
                               "and Data Access on macOS 27). Switch on Prontus, or your terminal app if you started me there")
        pid = None
        app = _get(self._system, "AXFocusedApplication")
        if app is not None:
            error, found = AS.AXUIElementGetPid(app, None)
            pid = found if error == 0 else None
        if pid is None or pid == os.getpid():
            pid = self._front_window_owner()
        app = AS.AXUIElementCreateApplication(pid)
        AS.AXUIElementSetMessagingTimeout(app, AX_TIMEOUT)
        return pid, app

    @staticmethod
    def _front_window_owner() -> int:
        # NSWorkspace.frontmostApplication goes stale without a run loop; the window list never does.
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
            pid = int(w["kCGWindowOwnerPID"])
            if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowAlpha", 1) > 0 and pid != os.getpid():
                return pid
        # Only the desktop: that is the Finder. Playing a song or opening an app needs no window at all.
        if finder := NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.finder"):
            return int(finder[0].processIdentifier())
        raise ActionFailed("There is no window open to work in")

    def open_apps(self) -> list[str]:
        """Apps with a window open, front to back, without the one in front or any password manager."""
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        names: dict[str, str] = {}
        for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
            if w.get("kCGWindowLayer") == 0 and int(w["kCGWindowOwnerPID"]) != os.getpid():
                names.setdefault(self._name(int(w["kCGWindowOwnerPID"])), _text(w.get("kCGWindowName"), 60))
        return [f"{n} ({title})" if title and title != n else n for n, title in names.items() if n.lower() not in FORBIDDEN_APPS][1:]

    @staticmethod
    def locked() -> bool:
        return locked()

    def _name(self, pid: int) -> str:
        if pid not in self._names:
            running = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            url = running.bundleURL() if running else None
            # The file name is what `open` understands: VS Code calls itself "Code".
            self._names[pid] = (url and self._by_path.get(str(url.path()))) or (
                str(running.localizedName()) if running else "Unknown")
        return self._names[pid]

    def _wake(self, pid: int, app: Any) -> bool:
        """Chromium and Electron apps publish their controls only after they are asked to."""
        if pid in self._woken:
            return False
        self._woken.add(pid)
        manual = AS.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)
        enhanced = 1
        if manual != 0 and any(n in self._name(pid) for n in ("Chrome", "Brave", "Edge", "Arc", "Chromium", "Vivaldi")):
            enhanced = AS.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", True)
        return manual == 0 or enhanced == 0

    def _screen(self) -> tuple[float, float]:
        size = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
        return float(size.width), float(size.height)

    def snapshot(self) -> Snapshot:
        pid, app = self._front()
        woke = self._wake(pid, app)
        window = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
        if window is None:
            return Snapshot(self._name(pid), screen=self._screen())
        elements, partial = self._walk(window)
        if woke and len(elements) < 15:
            time.sleep(0.5)
            elements, partial = self._walk(window)
        for e in self._open_menu(app):
            e.id = len(elements)
            elements.append(e)
        if (sum(e.role in PRESSABLE | {"field"} and bool(e.label) for e in elements) < 4
                or DRAWN.search(f"{self._name(pid)} {_text(_get(window, 'AXTitle'))}")) and can_see_screen():
            elements += self._read_words(len(elements), elements)
        dialog, default = self._dialog(window)
        focus = _get(app, "AXFocusedUIElement")
        secure = focus is not None and _get(focus, "AXSubrole") == "AXSecureTextField"
        chosen = _get(focus, "AXSelectedText") if focus is not None and not secure else None
        return Snapshot(self._name(pid), _text(_get(window, "AXTitle")), elements, self._screen(), partial,
                        selection=chosen[:3000].strip() if isinstance(chosen, str) else "",
                        dialog=dialog, default=default, window=_box(window), secure_input=_secure_input())

    def _walk(self, root: Any) -> tuple[list[Element], bool]:
        out: list[Element] = []
        texts: dict[int, list[str]] = {}
        everywhere = Rect(-1e6, -1e6, 2e6, 2e6)
        # (node, visible area, number of the nearest control above it that has no label of its own, whether it is on a web page)
        stack: list[tuple[Any, Rect, int | None, bool]] = [(root, everywhere, None, False)]
        end, visited = time.monotonic() + WALK_SECONDS, 0
        while stack:
            if visited >= WALK_NODES or time.monotonic() > end:
                return self._named(out, texts), True
            node, area, owner, inside = stack.pop()
            visited += 1
            a = _read(node)
            if not a:
                continue
            box, around = _rect(a), area
            if box and box.w > 0 and box.h > 0:
                visible = _overlap(box, area)
                if visible is None:
                    continue
                area = visible
            e = _element(node, a, len(out))
            if e is not None and box is not None and box.w > 1 and box.h > 1:
                e.page = inside
                e.rect, e.area = area, around  # the middle of a half hidden row may lie outside the window
                out.append(e)
                if e.role in BORROWS_LABEL and not e.label:
                    texts[e.id], owner = [], e.id
                elif e.label and owner is not None and e.role in {"text", "image", "link", "button"}:
                    texts[owner].append(e.label)
            children = a.get("AXChildren") or []
            if a.get("AXRole") in CONTAINERS_WITH_ROWS and len(children) > 60:
                children = _get(node, "AXVisibleRows") or _get(node, "AXVisibleChildren") or children[:200]
            inside = inside or a.get("AXRole") == "AXWebArea"
            stack.extend((c, area, owner, inside) for c in reversed(list(children)))
        return self._named(out, texts), False

    @staticmethod
    def _named(out: list[Element], texts: dict[int, list[str]]) -> list[Element]:
        for number, words in texts.items():
            out[number].label = " ".join(words[:3])[:120]
        return out

    def _open_menu(self, app: Any) -> list[Element]:
        """Items of a menu that is open right now. It hangs off the menu bar, not the window."""
        bar = _get(app, "AXMenuBar")
        for item in (_get(bar, "AXChildren") or []) if bar is not None else []:
            if _get(item, "AXSelected"):
                return self._menu_items(item, 80, time.monotonic() + 0.2)
        return []

    def _in_browser(self) -> bool:
        return self.glance().app.lower() in BROWSERS

    def _still_in_browser(self) -> None:
        if not self._in_browser():
            raise ActionFailed("The window changed, so I did not type the address there")

    def glance(self) -> Snapshot:
        pid, app = self._front()
        self._wake(pid, app)
        window, focus = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow"), _get(app, "AXFocusedUIElement")
        elements, selected = [], ""
        if focus is not None:
            a = _read(focus)
            e = _element(focus, a, 0) if a else None
            if e is None and a:
                e = Element(0, "other", _text(a.get("AXTitle")) or _text(a.get("AXDescription")), _rect(a), handle=focus)
            if e:
                e.focused = True
                elements.append(e)
                if not e.secure:
                    chosen = _get(focus, "AXSelectedText")
                    selected = chosen[:3000].strip() if isinstance(chosen, str) else ""
        wa = _read(window, WINDOW_ATTRS) if window is not None else {}
        title = _text(wa.get("AXTitle"))
        dialog, default = self._dialog(window, wa) if window is not None else (False, "")
        return Snapshot(self._name(pid), title, elements, self._screen(), selection=selected, dialog=dialog, default=default,
                        window=_rect(wa) if window is not None else None,
                        secure_input=_secure_input())

    @staticmethod
    def _dialog(window: Any, wa: dict[str, Any] | None = None) -> tuple[bool, str]:
        children = (wa.get("AXChildren") if wa is not None else _get(window, "AXChildren")) or []
        sheet = next((c for c in children if _get(c, "AXRole") == "AXSheet"), None)
        subrole = wa.get("AXSubrole") if wa is not None else _get(window, "AXSubrole")
        modal = wa.get("AXModal") if wa is not None else _get(window, "AXModal")
        if sheet is None and subrole not in {"AXDialog", "AXSystemDialog"} and not modal:
            return False, ""
        button = (wa.get("AXDefaultButton") if (wa is not None and sheet is None) else _get(window if sheet is None else sheet, "AXDefaultButton"))
        return True, _text(_get(button, "AXTitle")) if button is not None else ""

    def menu(self) -> list[Element]:
        pid, app = self._front()
        cached = self._menus.get(pid)
        if cached and time.monotonic() - cached[0] < 20:
            return cached[1]
        items: list[Element] = []
        bar, end = _get(app, "AXMenuBar"), time.monotonic() + 0.8
        # The first item is the Apple menu (Restart, Log Out): never matched by name.
        for top in (_get(bar, "AXChildren") or [])[1:] if bar is not None else []:
            found, place = self._menu_items(top, 200, end), _box(top)
            for e in found:
                e.area = place  # the name in the menu bar, which is what can be pointed at
            items += found
        for i, e in enumerate(items):
            e.id, e.rect = i, None  # closed menus have no place on screen
        self._menus[pid] = (time.monotonic(), items)
        return items

    @staticmethod
    def _menu_items(top: Any, limit: int, end: float) -> list[Element]:
        out: list[Element] = []
        stack = [top]
        while stack and len(out) < limit and time.monotonic() < end:
            node = stack.pop()
            a = _read(node)
            children = list(a.get("AXChildren") or [])
            e = _element(node, a, len(out)) if a else None
            if e and e.role == "menuitem" and e.label and not children:
                out.append(e)
            stack.extend(reversed(children))
        return out

    def page_text(self, most: int = 7000) -> str:
        """The words of the web page, mail or document in the front window, from top to bottom, whether or not they are in view."""
        pid, app = self._front()
        if self._name(pid).lower() in FORBIDDEN_APPS:
            return ""
        window = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
        if window is None:
            return ""
        end, page, stack, looked = time.monotonic() + 1.0, None, [window], 0
        while stack and page is None and looked < 400:
            node = stack.pop(0)
            looked += 1
            if _get(node, "AXRole") == "AXWebArea":
                page = node
            else:
                stack += _get(node, "AXChildren") or []
        out, size, last, stack = [], 0, "", [window if page is None else page]
        while stack and size < most and time.monotonic() < end:
            error, values = AS.AXUIElementCopyMultipleAttributeValues(stack.pop(), ("AXRole", "AXValue", "AXChildren", "AXDescription"), 0, None)
            if error != 0 or values is None:
                continue
            role, value, children, about = (_plain(v) for v in values)
            words = _text(value, 3000) if role == "AXStaticText" else _text(about) if role == "AXImage" else ""
            if page is None and role == "AXTextArea":
                words = _text(value, most)  # a note or a document is one long value
            if words and words != last and len(words) > 1:
                out.append(words)
                size += len(words) + 3
                last = words
            stack += reversed(children or [])
        return " | ".join(out)

    def _read_words(self, first: int, known: list[Element] = ()) -> list[Element]:
        """For apps that do not say what they show. A picture that did not change is not read again."""
        try:
            image, window = self._shot()
            mark = eyes.grey(image, 320, 200)
            if mark != self._read[0]:
                self._read = (mark, eyes.read(image, window))
            told = {e.label.lower() for e in known if e.label}
            new = [e for e in self._read[1] if e.label.lower() not in told]
            return [Element(first + n, e.role, e.label, e.rect) for n, e in enumerate(new)]
        except Exception:  # reading along is a help, never a reason to fail
            return []

    def _capture_file(self, *, window_id: int | None = None, display_id: int | None = None,
                      path: str, fmt: str = "png", max_width: int = 0) -> bool:
        """Capture one window or display via the optional Swift ScreenCaptureKit helper."""
        tool = self._capture_bin
        if tool is None or (window_id is None) == (display_id is None):
            return False
        cmd = [str(tool), "--window" if window_id is not None else "--display",
               str(window_id if window_id is not None else display_id),
               "--out", path, "--format", fmt]
        if max_width > 0:
            cmd += ["--max-width", str(max_width)]
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return done.returncode == 0 and Path(path).exists() and Path(path).stat().st_size > 0

    def _shot(self) -> tuple[Any, Rect]:
        """The front window as a picture in memory. The quick way is old and may be gone one day; then ScreenCaptureKit or Apple's tool writes a file."""
        number, box = self._front_window()
        if self._quick_shot:
            image = None
            try:
                image = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, number,
                                                       Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
            except (AttributeError, ValueError, TypeError):
                pass
            if image is not None and Quartz.CGImageGetWidth(image) > 40:
                return image, box
            self._quick_shot = False
        with tempfile.TemporaryDirectory(prefix="prontus-") as folder:
            path = f"{folder}/window.png"
            if not self._capture_file(window_id=number, path=path, fmt="png"):
                _run_tool(["/usr/sbin/screencapture", "-x", "-o", "-l", str(number), "-t", "png", path], "I could not take a picture of the window")
            image = eyes.load(path)
        if image is None:
            raise ActionFailed("I could not take a picture of the window")
        return image, box

    def kind(self, name: str) -> str:
        """What sort of app this is, as its maker filed it: "graphics design", "developer tools"."""
        if name not in self._kinds:
            try:
                with (self._paths[name] / "Contents/Info.plist").open("rb") as f:
                    filed = str(plistlib.load(f).get("LSApplicationCategoryType") or "")
            except (KeyError, OSError, ValueError, plistlib.InvalidFileException):
                filed = ""
            self._kinds[name] = filed.rpartition(".")[2].replace("-", " ")
        return self._kinds[name]

    def name_pictures(self, snap: Snapshot, most: int = 8) -> None:
        """Gives the larger pictures in the window that say nothing about themselves a name: what is to be seen, and written, in them."""
        if snap.window is None or not can_see_screen():
            return
        whole = snap.window.w * snap.window.h
        bare = [e for e in snap.elements if e.role == "image" and e.rect is not None and len(e.label) < 4 and 0.01 * whole < e.rect.w * e.rect.h < 0.9 * whole]
        if not bare:
            return
        try:
            image, box = self._shot()
        except ActionFailed:
            return
        for e in sorted(bare, key=lambda e: -e.rect.w * e.rect.h)[:most]:
            seen = _overlap(e.rect, box)
            if seen is None or seen.w < 40 or seen.h < 40:
                continue
            piece = ((seen.x - box.x) / box.w, (seen.y - box.y) / box.h, seen.w / box.w, seen.h / box.h)
            try:
                shows, says = eyes.recognise(image, piece), [w.label for w in eyes.read(image, box, part=piece)][:4]
            except Exception:  # a help, never a reason to fail
                return
            if shows or says:
                e.label = "picture" + (f" of {', '.join(shows)}" if shows else "") + (f", with the words {' | '.join(says)[:120]}" if says else "")

    def watcher(self) -> Watcher | None:
        """Eyes for the time of one task, if the owner allows pictures of the screen."""
        if not can_see_screen():
            return None

        def grab() -> Frame:
            image, box = self._shot()
            return Frame(eyes.grey(image, WIDE, HIGH), box, image)

        slow = 0.2 if on_battery() else 0.1
        return Watcher(grab, lambda frame, part: [e.label for e in eyes.read(frame.image, frame.window, part=part)], slow if self._quick_shot else 0.35)

    def refresh(self, element: Element) -> Element | None:
        if element.handle is None:
            return element  # read from a picture: there is nothing to ask again
        a = _read(element.handle)
        now = _element(element.handle, a, element.id) if a else None
        if now is None:
            return None
        if not now.label and now.role in BORROWS_LABEL:
            now.label = self._borrow(element.handle)
        now.area = element.area
        if element.rect is None:
            now.rect = None
        elif now.rect and element.area:
            seen = _overlap(now.rect, element.area)
            if seen is None and AS.AXUIElementPerformAction(element.handle, "AXScrollToVisible") == 0:
                time.sleep(0.05)
                now.rect = _rect(_read(element.handle)) or now.rect
                seen = _overlap(now.rect, element.area)
            now.rect = seen or now.rect
        return now

    def icon(self, name: str) -> Rect | None:
        """Where this app's icon is in the Dock, if the Dock is showing."""
        path, dock = self._paths.get(name), NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock")
        if not dock:
            return None
        bounds = _all_screens()
        app = AS.AXUIElementCreateApplication(dock[0].processIdentifier())
        AS.AXUIElementSetMessagingTimeout(app, 0.2)
        for shelf in _get(app, "AXChildren") or []:
            for tile in _get(shelf, "AXChildren") or []:
                if _get(tile, "AXTitle") in {name, path and path.stem}:
                    box = _box(tile)
                    if box and box.w > 4 and any(b.x <= box.center[0] <= b.x + b.w and b.y <= box.center[1] <= b.y + b.h for b in bounds):
                        return box
        return None

    @staticmethod
    def _borrow(node: Any) -> str:
        words: list[str] = []
        stack, seen = list(reversed(_get(node, "AXChildren") or [])), 0
        while stack and len(words) < 3 and seen < 60:
            child = stack.pop()
            seen += 1
            a = _read(child)
            e = _element(child, a, 0) if a else None
            if e and e.label and e.role in {"text", "image", "link", "button"}:
                words.append(e.label)
            stack.extend(reversed(list(a.get("AXChildren") or [])))
        return " ".join(words)[:120]

    def screenshot(self, max_width: int = 1280) -> tuple[bytes, float, tuple[float, float]]:
        """Only the front window, so nothing else that is open can end up in the picture."""
        if not can_see_screen(prompt=True):
            raise ActionFailed("I need Screen Recording permission to look at this app: System Settings > Privacy & "
                               "Security > Screen & System Audio Recording")
        with tempfile.TemporaryDirectory(prefix="prontus-") as folder:
            path = f"{folder}/window.jpg"
            number, box = self._front_window()
            width = max(1, int(min(max_width, box.w)))
            if not self._capture_file(window_id=number, path=path, fmt="jpeg", max_width=width):
                _run_tool(["/usr/sbin/screencapture", "-x", "-o", "-l", str(number), "-t", "jpg", path], "I could not take a picture of the window")
                _run_tool(["/usr/bin/sips", "--resampleWidth", str(width), path], "I could not take a picture of the window")
            data = Path(path).read_bytes()
            actual_w = _image_width(data) or width
            return data, box.w / actual_w, (box.x, box.y)

    def seen(self) -> tuple[Frame, str, str]:
        """One quiet look at the window in front, for witness.py. Raises for apps that hold passwords."""
        pid = self._front()[0]
        number, _ = self._front_window(pid)
        frame = self.window_frame(number)
        if frame is None:
            raise ActionFailed("There is no window")
        return frame, self._name(pid), self._titled(number)

    def front_number(self) -> tuple[int, str]:
        pid = self._front()[0]
        return self._front_window(pid)[0], self._name(pid)

    def window_frame(self, number: int) -> Frame | None:
        """This window, also when others lie over it. None when it is closed, forbidden, or put away."""
        for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, number) or []:
            if str(w.get("kCGWindowOwnerName") or "").lower() in FORBIDDEN_APPS:
                return None
            box = w.get("kCGWindowBounds") or {}
            image = None
            if self._quick_shot:
                try:
                    image = Quartz.CGWindowListCreateImage(Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, number,
                                                           Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
                except (AttributeError, ValueError, TypeError):
                    pass
                if image is None:
                    self._quick_shot = False
            if image is None and self._capture_bin is not None:
                with tempfile.TemporaryDirectory(prefix="prontus-") as folder:
                    path = f"{folder}/window.png"
                    if self._capture_file(window_id=number, path=path, fmt="png"):
                        image = eyes.load(path)
            if image is None or Quartz.CGImageGetWidth(image) < 40:
                return None
            return Frame(eyes.grey(image, WIDE, HIGH), Rect(float(box["X"]), float(box["Y"]), float(box["Width"]), float(box["Height"])), image)
        return None

    @staticmethod
    def _titled(number: int) -> str:
        return next((str(w.get("kCGWindowName") or "") for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, number) or []), "")

    def written_at(self, x: float, y: float) -> str | None:
        """The words on and right beside this spot. None if it could not be read."""
        try:
            image, box = self._shot()
            if not (box.x <= x <= box.x + box.w and box.y <= y <= box.y + box.h):
                return ""
            left, top = max(0.0, (x - 70 - box.x) / box.w), max(0.0, (y - 16 - box.y) / box.h)
            part = (left, top, min(1 - left, 140 / box.w), min(1 - top, 32 / box.h))
            return " ".join(e.label for e in eyes.read(image, box, part=part))[:120] if part[2] > 0 and part[3] > 0 else ""
        except (ActionFailed, ValueError):
            return None

    @staticmethod
    def words_in(frame: Frame, part: tuple | None = None) -> list[str]:
        return [e.label for e in eyes.read(frame.image, frame.window, part=part)]

    def _whole(self, display_id: int | None = None) -> tuple[Any, Rect] | None:
        """One display (the main one by default), unless a password app shows on screen."""
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
            if str(w.get("kCGWindowOwnerName") or "").lower() in FORBIDDEN_APPS and w.get("kCGWindowLayer") == 0:
                return None
        target = int(Quartz.CGMainDisplayID() if display_id is None else display_id)
        size = Quartz.CGDisplayBounds(target)
        box = Rect(size.origin.x, size.origin.y, size.size.width, size.size.height)
        if self._quick_shot:
            image = None
            try:
                image = Quartz.CGWindowListCreateImage(size, options, Quartz.kCGNullWindowID, Quartz.kCGWindowImageNominalResolution)
            except (AttributeError, ValueError, TypeError):
                pass
            if image is not None and Quartz.CGImageGetWidth(image) > 40:
                return image, box
            self._quick_shot = False
        with tempfile.TemporaryDirectory(prefix="prontus-") as folder:
            path = f"{folder}/screen.png"
            if not self._capture_file(display_id=target, path=path, fmt="png"):
                _run_tool(["/usr/sbin/screencapture", "-x", "-t", "png", path], "I could not take a picture of the screen")
            image = eyes.load(path)
        return (image, box) if image is not None and Quartz.CGImageGetWidth(image) > 40 else None

    def view(self, whole: bool = False) -> View | None:
        """The front window for somebody who looks on all the time. Raises when it holds passwords or cannot be seen."""
        if locked() or not can_see_screen():
            return None
        pid = self._front()[0]
        app_name = self._name(pid)
        try:
            self._front_window(pid)  # raises when what is in front holds passwords
        except ActionFailed:
            if app_name.lower() in FORBIDDEN_APPS:
                raise
            whole = True  # no window is open there, so show what can be seen instead of nothing
        seen = self._whole() if whole else None
        image, box = seen or self._shot()
        wide, high = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
        small = min(1.0, WIDEST / max(wide, high))
        size = (max(1, round(wide * small)), max(1, round(high * small)))
        return View(eyes.jpeg(image, *size), box.w / size[0], (box.x, box.y), size, eyes.grey(image, 96, 60), app_name)

    def _picture(self, path: str, kind: str) -> Rect:
        """The front window as a file, and where it is on the screen."""
        number, box = self._front_window()
        fmt = "jpeg" if kind in {"jpg", "jpeg"} else kind
        if not self._capture_file(window_id=number, path=path, fmt=fmt):
            _run_tool(["/usr/sbin/screencapture", "-x", "-o", "-l", str(number), "-t", kind, path], "I could not take a picture of the window")
        return box

    def _front_window(self, pid: int | None = None) -> tuple[int, Rect]:
        pid = self._front()[0] if pid is None else pid
        if self._name(pid).lower() in FORBIDDEN_APPS:
            raise ActionFailed(f"{self._name(pid)} holds passwords, so I did not take a picture")
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
            box = w.get("kCGWindowBounds") or {}
            if int(w["kCGWindowOwnerPID"]) == pid and w.get("kCGWindowLayer") == 0 and box.get("Width", 0) > 80:
                return int(w["kCGWindowNumber"]), Rect(float(box["X"]), float(box["Y"]), float(box["Width"]), float(box["Height"]))
        raise ActionFailed("There is no window to take a picture of")

    # ---- acting

    def perform(self, step: Step, element: Element | None) -> None:
        match step.kind:
            case "point" | "wait" | "draw":
                return
            case _ if self.interrupted():
                raise ActionFailed("Stopped")
            case "open":
                path = self._paths.get(step.text)
                self._open([str(path)] if path else ["-a", step.text], step.text)
            case "url" if step.keys == "same_tab" and self._in_browser():
                self._press("cmd+l")
                time.sleep(0.05)
                self._still_in_browser()
                self._paste(step.text)
                self._still_in_browser()
                self._press("return")
            case "url":
                self._open([step.text], step.text)
            case "type" if step.keys == "paste":
                self._paste(step.text)
            case "type":
                self._type(step.text)
            case "file":
                self._file(step.label, step.text)
            case "press":
                self._press(step.keys)
            case "remind" | "event":
                moment = datetime.fromisoformat(step.keys) if step.keys else None
                good = self.diary.remind(step.text, moment) if step.kind == "remind" else \
                    self.diary.add_event(step.text, moment, step.amount)
                if not good:
                    raise ActionFailed("I need permission for that: System Settings > Privacy & Security > Calendars and Reminders")
            case "system":
                self._control(step.text)
            case "scroll":
                self._scroll(step.direction, step.amount)
            case "click" | "double_click" | "right_click":
                self._click(step, element)
            case "drag":
                self._drag((step.x, step.y), step.to)
            case "sketch":
                self._sketch(step.text, step.keys == "picture")

    @staticmethod
    def _open(args: list[str], name: str) -> None:
        # `open` waits until the app answers, which a busy browser can take fifteen seconds to do. A wrong name fails at once.
        try:
            going = subprocess.Popen(["/usr/bin/open", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            failed = going.wait(timeout=1.5) != 0
        except subprocess.TimeoutExpired:
            threading.Thread(target=going.wait, daemon=True).start()
            return
        except OSError as e:
            raise ActionFailed(f"macOS could not open {name}") from e
        if failed:
            raise ActionFailed(f"macOS could not open {name}")

    def _press_record(self) -> bool:
        """On the bar that cmd+shift+5 opens: the whole screen, then Record. Its buttons are ordinary controls."""
        end, whole = time.monotonic() + 4, False
        while time.monotonic() < end:
            time.sleep(0.25)
            for running in NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.screencaptureui") or []:
                app, buttons = AS.AXUIElementCreateApplication(running.processIdentifier()), []
                AS.AXUIElementSetMessagingTimeout(app, 0.5)
                stack = list(_get(app, "AXWindows") or _get(app, "AXChildren") or [])
                while stack and len(buttons) < 60:
                    node = stack.pop()
                    name = " ".join(str(_get(node, a) or "") for a in ("AXTitle", "AXDescription", "AXHelp")).strip().lower()
                    if name:
                        buttons.append((name, node))
                    stack += _get(node, "AXChildren") or []
                if not whole and (hit := next((n for t, n in buttons if "record entire screen" in t), None)) is not None:
                    whole = AS.AXUIElementPerformAction(hit, "AXPress") == 0
                    time.sleep(0.3)
                if whole and (hit := next((n for t, n in buttons if t.split()[:1] == ["record"] and "screen" not in t and "portion" not in t and "window" not in t), None)) is not None:
                    return AS.AXUIElementPerformAction(hit, "AXPress") == 0
        return False

    def _record(self, on: bool) -> None:
        """The whole screen into a film on the desktop. Without the permission, Apple's own bar opens instead."""
        if not on:
            if self._film is None or self._film.poll() is not None:
                self._film = None
                self._press("cmd+ctrl+escape")  # ends a recording made with Apple's bar
                return
            self._film.send_signal(2)  # as Control-C does: it closes the film properly
            try:
                self._film.wait(6)
            except subprocess.TimeoutExpired:
                self._film.terminate()
            self._film = None
            return
        if not can_see_screen():
            self._press("cmd+shift+5")
            if not self._press_record():
                Quartz.CGRequestScreenCaptureAccess()  # macOS then lists Prontus, and the next recording starts by itself
                raise ActionFailed("The recording bar is open: click Record on it. To let me do that alone, switch on Prontus in Privacy & Security > Screen Recording")
            return
        name = datetime.now().strftime("Screen recording %Y-%m-%d at %H.%M.%S.mov")
        self._film = subprocess.Popen(["/usr/sbin/screencapture", "-v", str(Path.home() / "Desktop" / name)], stdin=subprocess.PIPE,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _control(self, command: str) -> None:
        failed = "macOS did not let me do that"
        if command.startswith("record"):
            self._record(command == "record on")
            return
        if command.startswith("volume") or command in {"mute", "unmute"}:
            now = "(output volume of (get volume settings))"
            line = {"volume up": f"set volume output volume ({now} + 12) without output muted",
                    "volume down": f"set volume output volume ({now} - 12)", "mute": "set volume with output muted",
                    "unmute": "set volume without output muted"}.get(command) or \
                f"set volume output volume {int(command.split()[1])} without output muted"
            _run_tool(["/usr/bin/osascript", "-e", line], failed)
        elif command.startswith("dark"):
            on = "true" if command == "dark on" else "false"
            _run_tool(["/usr/bin/osascript", "-e", 'tell application "System Events" to tell appearance preferences to '
                       f"set dark mode to {on}"], "I need permission to control System Events for that: System Settings > "
                      "Privacy & Security > Automation")
        elif command.startswith("folder"):
            _run_tool(["/usr/bin/open", str(Path.home() / FOLDERS[command.removeprefix("folder ")])], failed)
        elif command.startswith("settings"):
            _run_tool(["/usr/bin/open", f"x-apple.systempreferences:{PAGES[command.removeprefix('settings ')]}"], failed)
        elif command.startswith("wifi"):
            ports = subprocess.run(["/usr/sbin/networksetup", "-listallhardwareports"], capture_output=True, text=True, timeout=10)
            device = re.search(r"Hardware Port: Wi-Fi\s+Device: (\w+)", ports.stdout)
            if not device:
                raise ActionFailed("I could not find Wi-Fi on this Mac")
            _run_tool(["/usr/sbin/networksetup", "-setairportpower", device[1], command.split()[1]], failed)
        elif command.startswith("timer"):
            # On its own, so it still rings if Prontus is closed. It checks the clock, so sleeping does not make it late.
            end = int(time.time()) + int(command.split()[1])
            ring = 'for i in 1 2 3; do afplay /System/Library/Sounds/Glass.aiff; done & osascript -e \'display alert "Time is up"\''
            subprocess.Popen(["/bin/sh", "-c", f"while [ $(date +%s) -lt {end} ]; do sleep 1; done; {ring}"],
                             start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif command in SERIOUS:
            _run_tool(["/usr/bin/osascript", "-e", f'tell application "System Events" to {command}'], failed)
        elif command in {"display off", "sleep"}:
            _run_tool(["/usr/bin/pmset", "displaysleepnow" if command == "display off" else "sleepnow"], failed)
        elif command in {"lock", "screenshot", "screenshot area"}:
            self._press({"lock": "cmd+ctrl+q", "screenshot": "cmd+shift+3", "screenshot area": "cmd+shift+4"}[command])
        else:
            self._media({"play": 16, "next": 17, "previous": 18, "brightness up": 2, "brightness down": 3}[command])

    def _media(self, key: int) -> None:
        """The keys above the number row are not ordinary keys: macOS wants a special event for them."""
        for state in (0xA, 0xB):
            event = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                14, (0, 0), state << 8, 0, 0, None, 8, (key << 16) | (state << 8), -1)
            self._post(event.CGEvent())
            time.sleep(0.02)

    def _click(self, step: Step, element: Element | None) -> None:
        self._menus.clear()  # a click can turn Show into Hide
        if element is not None and step.kind == "click":
            if element.role == "field" and AS.AXUIElementSetAttributeValue(element.handle, "AXFocused", True) == 0:
                return
            if element.pressable:
                error = AS.AXUIElementPerformAction(element.handle, "AXPress")
                # A busy app may answer late even though it did press. Clicking again could undo it.
                if error in {0, CANNOT_COMPLETE}:
                    return
        if element is not None:
            if element.rect is None:
                raise ActionFailed(f"“{element.label}” could not be pressed")
            x, y = element.rect.center
        else:
            x, y = step.x, step.y
        self._check_owner(x, y)
        right = step.kind == "right_click"
        down, up, button = (
            (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight) if right
            else (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft))
        self._mouse(Quartz.kCGEventMouseMoved, x, y, button, 0)
        for count in range(1, 3 if step.kind == "double_click" else 2):
            self._mouse(down, x, y, button, count)
            time.sleep(0.01)
            self._mouse(up, x, y, button, count)

    def _drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        self._menus.clear()
        self._check_owner(*start)
        left = Quartz.kCGMouseButtonLeft
        self._mouse(Quartz.kCGEventMouseMoved, *start, left, 0)
        self._mouse(Quartz.kCGEventLeftMouseDown, *start, left, 1)
        at = start
        try:
            time.sleep(0.08)  # apps wait a moment to tell a drag from a click
            for n in range(1, 21):
                if self.interrupted():
                    break
                at = (start[0] + (end[0] - start[0]) * n / 20, start[1] + (end[1] - start[1]) * n / 20)
                self._mouse(Quartz.kCGEventLeftMouseDragged, *at, left, 1)
                time.sleep(0.012)
            time.sleep(0.06)
        finally:
            self._mouse(Quartz.kCGEventLeftMouseUp, *at, left, 1)  # never leave the button down

    def _sketch(self, svg: str, whole: bool = False) -> None:
        """`whole` puts it in as a picture with all its colours. Otherwise with the app's own pencil if its first line leaves ink, else as a picture on the clipboard. Either way it is looked for afterwards."""
        shapes, wide, high = artist.read(svg)
        snap = self.snapshot()
        image, window = self._shot()
        if artist.VECTOR.search(f"{snap.app} {snap.title}"):  # there it arrives as layers, with its text and its colours
            small = (min(900, int(window.w)), min(600, int(window.h)))
            before = eyes.grey(image, *small)
            self._paste_data({"public.utf8-plain-text": (clean := artist.clean(svg)), "public.svg-image": clean.encode()})
            for _ in range(10):
                time.sleep(0.3)
                if sum(abs(a - b) > 14 for a, b in zip(before, eyes.grey(self._shot()[0], *small), strict=True)) > 0.002 * len(before):
                    return
            raise ActionFailed(f"{snap.app} did not take the design. Click an empty part of its canvas first, then sketch again")
        lines = artist.strokes(artist.placed(shapes, wide, high, artist.room(snap.elements, window)))
        lines.sort(key=len, reverse=True)
        size = (min(900, int(window.w)), min(600, int(window.h)))
        before = eyes.grey(image, *size)
        if not whole and lines and self._stroke(lines[0]):
            time.sleep(0.3)
            now, box = self._shot()
            if box == window and artist.inked(before, eyes.grey(now, *size), *size, window, lines[0]) > 0.5:
                for line in lines[1:]:
                    if not self._stroke(line):
                        raise ActionFailed("Stopped in the middle of the drawing")
                    time.sleep(0.006)
                return
        if self.interrupted():
            raise ActionFailed("Stopped")
        before = eyes.grey(self._shot()[0], *size)
        self._paste_data({"public.png": artist.render(svg)})
        for _ in range(8):
            time.sleep(0.3)
            after = eyes.grey(self._shot()[0], *size)
            if sum(abs(a - b) > 14 for a, b in zip(before, after, strict=True)) > 0.004 * len(before):
                return
        raise ActionFailed(f"{snap.app} took neither the pencil nor a picture, so nothing was drawn. Choose its pencil or freehand tool first, or open Notes")

    def _stroke(self, line: list[tuple[float, float]]) -> bool:
        """One line without lifting the pencil. False if the owner stopped it."""
        left, at = Quartz.kCGMouseButtonLeft, line[0]
        self._menus.clear()
        self._check_owner(*at)
        self._mouse(Quartz.kCGEventMouseMoved, *at, left, 0)
        self._mouse(Quartz.kCGEventLeftMouseDown, *at, left, 1)
        try:
            time.sleep(0.012)
            for at in line[1:]:  # noqa: B007
                if self.interrupted():
                    return False
                self._mouse(Quartz.kCGEventLeftMouseDragged, *at, left, 1)
                time.sleep(0.0012)
            time.sleep(0.006)
            return True
        finally:
            self._mouse(Quartz.kCGEventLeftMouseUp, *at, left, 1)

    def _check_owner(self, x: float, y: float) -> None:
        """A notification or another window may have slid over the target."""
        error, hit = AS.AXUIElementCopyElementAtPosition(self._system, x, y, None)
        if error != 0 or hit is None:
            return
        error, owner = AS.AXUIElementGetPid(hit, None)
        if error == 0 and owner not in {self._front()[0], os.getpid()}:
            raise ActionFailed(f"{self._name(owner)} is covering that spot")

    def _post(self, event: Any) -> None:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MARK)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def _mouse(self, kind: int, x: float, y: float, button: int, count: int) -> None:
        event = Quartz.CGEventCreateMouseEvent(self._source, kind, (x, y), button)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, count)
        self._post(event)

    def _key(self, code: int, flags: int = 0) -> None:
        for is_down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(self._source, code, is_down)
            Quartz.CGEventSetFlags(event, flags)
            self._post(event)
            time.sleep(0.004)

    def _press(self, keys: str) -> None:
        *mods, last = keys.split("+") if not keys.endswith("++") else [*keys[:-2].split("+"), "="]
        if last not in KEYCODES:
            raise ActionFailed(f"I do not know the key {last!r}")
        flags = 0
        for m in mods:
            flags |= FLAGS[m]
        self._key(KEYCODES[last], flags)

    def _file(self, name: str, text: str) -> None:
        """A new file in Documents, never over an old one, opened in an editor if it is code."""
        folder = Path.home() / "Documents" / "Prontus"
        folder.mkdir(parents=True, exist_ok=True)
        path, n = folder / name, 1
        while True:
            try:
                with path.open("x", encoding="utf-8") as f:  # "x" fails if it is there
                    f.write(text if text.endswith("\n") else text + "\n")
                break
            except FileExistsError:
                n += 1
                path = folder / f"{Path(name).stem} {n}{Path(name).suffix}"
        editor = next((e for e in ("Visual Studio Code", "Cursor", "Zed", "Xcode") if e in self._paths), "TextEdit")
        app = "TextEdit" if path.suffix.lower() in {"", ".txt"} else "" if path.suffix.lower() in {".html", ".csv", ".pdf", ".rtf"} else editor
        self._open([*(["-a", app] if app else []), str(path)], path.name)

    def _paste(self, text: str) -> None:
        self._paste_data({"public.utf8-plain-text": text})

    def _paste_data(self, what: dict[str, str | bytes]) -> None:
        """Through the clipboard, which gets back what was on it."""
        board = NSPasteboard.generalPasteboard()
        kept = [(kind, board.dataForType_(kind)) for kind in (board.types() or [])]
        board.clearContents()
        for kind, data in what.items():
            if isinstance(data, str):
                board.setString_forType_(data, kind)
            else:
                board.setData_forType_(NSData.dataWithBytes_length_(data, len(data)), kind)
        board.setString_forType_("", "org.nspasteboard.TransientType")  # clipboard managers leave this one out
        ours = board.changeCount()
        try:
            self._press("cmd+v")
            time.sleep(0.35 if len(what) == 1 and "public.png" not in what else 1.0)
        finally:
            if board.changeCount() == ours:
                board.clearContents()
                for kind, data in kept:
                    if data is not None:
                        board.setData_forType_(data, kind)

    def _type(self, text: str) -> None:
        home = self._front()[0]
        for number, piece in enumerate(_pieces(text)):
            if self.interrupted():
                raise ActionFailed("Stopped")
            if number % 4 == 3 and self._front()[0] != home:
                raise ActionFailed("Another app came to the front while I was typing")
            if piece in {"\n", "\t"}:
                self._key(KEYCODES["return" if piece == "\n" else "tab"])
                continue
            for is_down in (True, False):
                event = Quartz.CGEventCreateKeyboardEvent(self._source, 0, is_down)
                Quartz.CGEventSetFlags(event, 0)
                Quartz.CGEventKeyboardSetUnicodeString(event, len(piece.encode("utf-16-le")) // 2, piece)
                self._post(event)
            time.sleep(0.006)

    def _scroll(self, direction: str, amount: int) -> None:
        _, app = self._front()
        window = _get(app, "AXFocusedWindow")
        box = _rect(_read(window, ["AXPosition", "AXSize"])) if window is not None else None
        focus = _get(app, "AXFocusedUIElement")
        target = _rect(_read(focus, ["AXPosition", "AXSize"])) if focus is not None else None
        spot = (target.center if target and box and _overlap(target, box) else box.center) if box else None
        dy = {"up": 1, "down": -1}.get(direction, 0)
        dx = {"left": 1, "right": -1}.get(direction, 0)
        for _ in range(amount):
            event = Quartz.CGEventCreateScrollWheelEvent(self._source, Quartz.kCGScrollEventUnitLine, 2, dy * 3, dx * 3)
            if spot:
                Quartz.CGEventSetLocation(event, spot)
            self._post(event)
            time.sleep(0.008)


def _shortcut(item: Any) -> str:
    key = _get(item, "AXMenuItemCmdChar")
    if isinstance(key, str) and len(key.strip()) == 1 and key.isprintable():
        name = key.lower()
    else:
        vkey = _get(item, "AXMenuItemCmdVirtualKey")
        name = VIRTUAL_KEYS.get(vkey, "") if isinstance(vkey, int) else ""
    if not name:
        return ""
    held = _get(item, "AXMenuItemCmdModifiers")
    held = held if isinstance(held, int) else 0
    mods = [m for m, on in (("cmd", not held & 8), ("ctrl", held & 4), ("alt", held & 2), ("shift", held & 1)) if on]
    return "+".join([*mods, name])


def _all_screens() -> list[Rect]:
    """Bounds of all active displays in Quartz top-left coordinates."""
    err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    if err != 0 or not count:
        size = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID())
        return [Rect(float(size.origin.x), float(size.origin.y), float(size.size.width), float(size.size.height))]
    out = []
    for did in ids[:count]:
        b = Quartz.CGDisplayBounds(did)
        out.append(Rect(float(b.origin.x), float(b.origin.y), float(b.size.width), float(b.size.height)))
    return out


def _image_width(data: bytes) -> int:
    """Actual encoded pixel width from image headers without full pixel decode."""
    src = Quartz.CGImageSourceCreateWithData(NSData.dataWithBytes_length_(data, len(data)), None)
    if src is None:
        return 0
    props = Quartz.CGImageSourceCopyPropertiesAtIndex(src, 0, None)
    if not props:
        return 0
    return int(props.get(Quartz.kCGImagePropertyPixelWidth) or 0)


def _capture_tool() -> Path | None:
    """Path to the optional Swift ScreenCaptureKit helper, if compiled and executable."""
    local = Path.home() / ".prontus" / "bin" / "prontus-capture"
    if local.is_file() and os.access(local, os.X_OK):
        return local
    found = shutil.which("prontus-capture")
    return Path(found) if found else None


def _run_tool(command: list[str], failed: str) -> None:
    try:
        done = subprocess.run(command, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ActionFailed(failed) from e
    if done.returncode != 0:
        raise ActionFailed(failed)


def _secure_input() -> bool:
    """True while some app has hidden the keyboard from others, which password fields do."""
    try:
        return bool(_CARBON.IsSecureEventInputEnabled())
    except AttributeError:
        return False


def _pieces(text: str, size: int = 18) -> list[str]:
    """Short runs, with returns and tabs on their own. macOS drops characters from long ones."""
    out: list[str] = []
    run = ""
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            out += [run, ch]
            run = ""
        elif len(run) >= size:
            out.append(run)
            run = ch
        else:
            run += ch
    return [p for p in [*out, run] if p]


def _find_apps() -> dict[str, Path]:
    found: dict[str, Path] = {}
    roots = ["/System/Applications", "/System/Applications/Utilities", "/System/Cryptexes/App/System/Applications",
             "~/Applications", "/Applications"]
    for root in roots:
        base = Path(root).expanduser()
        if base.is_dir():
            for app in [*base.glob("*.app"), *base.glob("*/*.app")]:
                found[app.stem] = app
    finder = Path("/System/Library/CoreServices/Finder.app")
    if finder.exists():
        found["Finder"] = finder
    return found


def _chord(keys: str) -> tuple[int, int]:
    """'ctrl+alt+n' as macOS reports it: which modifiers are held, and the key's number."""
    *mods, last = keys.split("+") if not keys.endswith("++") else [*keys[:-2].split("+"), "="]
    flags = 0
    for m in mods:
        flags |= FLAGS[m]
    if last not in KEYCODES:
        raise ValueError(f"I do not know the key {last!r}")
    return flags, KEYCODES[last]


class InputWatch(threading.Thread):
    """Listens to the owner's own mouse and keyboard, so they can always take over. It never blocks or records input."""

    def __init__(self, *, running, on_stop, keys: dict[str, Callable[[], None]] | None = None,
                 pause_on_mouse: bool = True):
        super().__init__(daemon=True, name="input-watch")
        self._running, self._on_stop, self._mouse = running, on_stop, pause_on_mouse
        self._keys = {_chord(k): action for k, action in (keys or {}).items()}
        self._escape_at = self._moved = self._moved_at = 0.0
        self._tap: Any = None
        self.ok = threading.Event()

    def set_keys(self, keys: dict[str, Callable[[], None]]) -> None:
        self._keys = {_chord(k): action for k, action in keys.items()}

    def pause_on_mouse(self, on: bool) -> None:
        self._mouse = on

    def run(self) -> None:
        mask = (1 << Quartz.kCGEventKeyDown) | (1 << Quartz.kCGEventMouseMoved) | (1 << Quartz.kCGEventLeftMouseDown)
        while self._tap is None:
            # macOS may hand out a tap before Accessibility is allowed, but that one never hears a key. So wait for it.
            if trusted():
                self._tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                                    Quartz.kCGEventTapOptionListenOnly, mask, self._event, None)
            if self._tap is None:
                time.sleep(1)
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        self.ok.set()
        Quartz.CFRunLoopRun()

    def _event(self, proxy: Any, kind: int, event: Any, info: Any) -> Any:
        try:
            if kind in {Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput}:
                Quartz.CGEventTapEnable(self._tap, True)
            elif Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData) != MARK:
                self._human(kind, event)
        except Exception:  # an error here must never break the owner's input
            pass
        return event

    def _human(self, kind: int, event: Any) -> None:
        now = time.monotonic()
        if kind == Quartz.kCGEventKeyDown:
            code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
            flags = Quartz.CGEventGetFlags(event)
            held = flags & (FLAGS["cmd"] | FLAGS["ctrl"] | FLAGS["alt"] | FLAGS["shift"])
            repeated = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat)
            if (held, code) in self._keys:
                if not repeated:
                    self._keys[held, code]()
            elif code == KEYCODES["escape"]:
                if now - self._escape_at < 1:
                    self._on_stop()
                self._escape_at = now
            return
        if not self._mouse or not self._running():
            self._moved = 0
            return
        if kind == Quartz.kCGEventLeftMouseDown:
            self._on_stop()
            return
        if now - self._moved_at > 0.5:
            self._moved = 0
        self._moved_at = now
        self._moved += abs(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventDeltaX))
        self._moved += abs(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventDeltaY))
        if self._moved > 60:  # a bumped desk is not a takeover
            self._moved = 0
            self._on_stop()
