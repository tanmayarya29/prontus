"""Windows: read controls through UI Automation, act through it when possible, else send real input with SendInput.

The whole window is read in one cached call, so there is no round trip for each control. Pressing through UI Automation
does not move the pointer and cannot land on the wrong pixel.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

from prontus.backends.base import ActionFailed
from prontus.backends.desktop import MARK, PRESSABLE, WALK_NODES, Desktop, app_name, detached, snapshot_of
from prontus.pc import OWN
from prontus.system import FOLDERS
from prontus.types import Element, Rect, Snapshot

_OURS = "That is Prontus's own window, which only you may use"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

# Handles are pointers: without these, ctypes would cut them to 32 bits.
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.GetWindow.restype = wintypes.HWND
user32.GetDlgItem.restype = wintypes.HWND
user32.GetTopWindow.restype = wintypes.HWND
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE
user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.SendMessageW.restype = ctypes.c_ssize_t
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
advapi32.GetTokenInformation.argtypes = (
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)

# Before any window or screen size is read, so that every number is in real pixels.
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass

CONTROL = {
    50000: "button",
    50002: "checkbox",
    50003: "field",
    50004: "field",
    50005: "link",
    50006: "image",
    50007: "row",
    50011: "menuitem",
    50013: "radio",
    50015: "slider",
    50019: "tab",
    50020: "text",
    50024: "row",
    50029: "row",
    50030: "field",
    50031: "button",
    50035: "button",
}
BROWSERS = {"Google Chrome", "Microsoft Edge", "Firefox", "Brave Browser", "Chromium"}
# UI Automation property and pattern numbers.
P_TYPE, P_NAME, P_RECT, P_FOCUS, P_ENABLED, P_HELP, P_PASSWORD, P_OFFSCREEN, P_VALUE = (
    30003,
    30005,
    30001,
    30008,
    30010,
    30013,
    30019,
    30022,
    30045,
)
P_SELECTED, P_TOGGLE, P_PID = 30079, 30086, 30002
INVOKE, VALUE, EXPAND, SELECT, SCROLL_ITEM, TOGGLE, WINDOW = 10000, 10002, 10005, 10010, 10017, 10015, 10009
DESCENDANTS, CONTROLVIEW_FALSE_OFFSCREEN = 4, False

VK = {
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
    "return": 0x0D,
    "tab": 0x09,
    "space": 0x20,
    "delete": 0x08,
    "forwarddelete": 0x2E,
    "escape": 0x1B,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "=": 0xBB,
    "-": 0xBD,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    "`": 0xC0,
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "printscreen": 0x2C,
    "volumemute": 0xAD,
    "volumedown": 0xAE,
    "volumeup": 0xAF,
    "medianext": 0xB0,
    "mediaprevious": 0xB1,
    "mediaplay": 0xB3,
}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2E, 0x5B, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB3}


class _KeyInput(ctypes.Structure):
    _fields_ = [
        ("vk", wintypes.WORD),
        ("scan", wintypes.WORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class _Union(ctypes.Union):
    _fields_ = [("ki", _KeyInput), ("mi", _MouseInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def _send(*inputs: _Input) -> None:
    array = (_Input * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), array, ctypes.sizeof(_Input)) != len(inputs):
        raise ActionFailed("Windows did not accept the input. A window running as administrator, or the lock screen, is in front")


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> _Input:
    if vk in EXTENDED:
        flags |= 0x1
    return _Input(1, _Union(ki=_KeyInput(vk, scan, flags, 0, MARK)))


def _mouse(flags: int, data: int = 0) -> _Input:
    return _Input(0, _Union(mi=_MouseInput(0, 0, data & 0xFFFFFFFF, flags, 0, MARK)))


def _pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value


def _exe(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # only what it is called
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buffer, ctypes.byref(size))
        return Path(buffer.value).name if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def _elevated(process: int) -> bool | None:
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process, 0x8, ctypes.byref(token)):
        return None
    try:
        value, size = wintypes.DWORD(), wintypes.DWORD()
        ok = advapi32.GetTokenInformation(token, 20, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(size))
        return bool(value.value) if ok else None
    finally:
        kernel32.CloseHandle(token)


def _title(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(wintypes.HWND(hwnd), buffer, 512)
    return " ".join(buffer.value.split())[:300]


def _class(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wintypes.HWND(hwnd), buffer, 256)
    return buffer.value


def _box(hwnd: int) -> Rect | None:
    rect = wintypes.RECT()
    # The visible frame, without the invisible resize border.
    failed = dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0
    if failed and not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    return Rect(float(rect.left), float(rect.top), float(rect.right - rect.left), float(rect.bottom - rect.top))


def _screen() -> tuple[float, float]:
    return float(user32.GetSystemMetrics(0)), float(user32.GetSystemMetrics(1))


def locked() -> bool:
    desk = user32.OpenInputDesktop(0, False, 0x0100)
    if not desk:
        return True
    user32.CloseDesktop(desk)
    return False


def _text(value: object, most: int = 300) -> str:
    return " ".join(value.split())[:most] if isinstance(value, str) else ""


class _Automation:
    """One UI Automation object for each thread, as COM asks."""

    def __init__(self) -> None:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except OSError:
            pass  # the thread already has it
        self.module = comtypes.client.GetModule("UIAutomationCore.dll")
        self.root = comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=self.module.IUIAutomation)
        self.cache = self.root.CreateCacheRequest()
        for number in (
            P_TYPE,
            P_NAME,
            P_RECT,
            P_FOCUS,
            P_ENABLED,
            P_HELP,
            P_PASSWORD,
            P_OFFSCREEN,
            P_VALUE,
            P_SELECTED,
            P_TOGGLE,
            P_PID,
        ):
            self.cache.AddProperty(number)
        self.visible = self.root.CreateAndCondition(
            self.root.ControlViewCondition, self.root.CreatePropertyCondition(P_OFFSCREEN, False)
        )


class WindowsBackend(Desktop):
    def __init__(self) -> None:
        super().__init__()
        self._local = threading.local()
        self._me = os.getpid()
        # The native app draws the bar and the window from a process of its own, which is as much "us" as this one.
        app = os.environ.get("PRONTUS_APP_PID", "")
        self._mine = {self._me, int(app)} if app.isdigit() else {self._me}

    @property
    def _uia(self) -> _Automation:
        if not hasattr(self._local, "uia"):
            self._local.uia = _Automation()
        return self._local.uia

    # ---- looking

    def _front_id(self) -> int:
        hwnd = user32.GetForegroundWindow()
        if hwnd and _pid_of(hwnd) not in self._mine and OWN in _title(hwnd):
            raise ActionFailed(_OURS)
        if hwnd and _pid_of(hwnd) not in self._mine:
            return int(hwnd)
        # Our own window is in front, or nothing is: take the first real window under it.
        hwnd = user32.GetTopWindow(None)
        while hwnd:
            seen = user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd) and _pid_of(hwnd) not in self._mine
            if seen and _title(hwnd) and OWN not in _title(hwnd):
                box = _box(hwnd)
                style = user32.GetWindowLongW(hwnd, -20)
                if box and box.w > 80 and box.h > 60 and not style & 0x80 and _class(hwnd) not in {"Progman", "Shell_TrayWnd"}:
                    return int(hwnd)
            hwnd = user32.GetWindow(hwnd, 2)
        raise ActionFailed("There is no window open to work in")

    def _name(self, hwnd: int) -> str:
        if _class(hwnd) == "ConsoleWindowClass":  # a classic console belongs to whatever program runs in it
            return "Terminal"
        pid = _pid_of(hwnd)
        exe = _exe(pid)
        if exe.lower() == "applicationframehost.exe":  # a Store app inside a frame: the title says which
            return _title(hwnd).split(" - ")[-1] or "Unknown"
        return app_name(exe)

    def _front_box(self) -> Rect | None:
        return _box(self._front_id())

    def _in_terminal(self) -> bool:
        return self._name(self._front_id()) == "Terminal"

    def _element(self, node, inside: bool, browser: bool) -> Element | None:
        control = node.CachedControlType
        role = CONTROL.get(control)
        if role is None or (control == 50030 and browser):
            return None
        label = _text(node.CachedName)
        value = node.GetCachedPropertyValue(P_VALUE)
        value = value if isinstance(value, str) else ""
        secure = bool(node.CachedIsPassword)
        if role in {"checkbox", "radio", "tab"}:
            if role == "checkbox":
                value = "on" if node.GetCachedPropertyValue(P_TOGGLE) == 1 else "off"
            else:
                value = "on" if node.GetCachedPropertyValue(P_SELECTED) is True else "off"
        elif role == "text":
            label, value = label or _text(value), ""
        elif control == 50030:
            label = label or "Document"
        label = label or _text(node.GetCachedPropertyValue(P_HELP))
        r = node.CachedBoundingRectangle
        rect = Rect(float(r.left), float(r.top), float(r.right - r.left), float(r.bottom - r.top))
        if rect.w <= 1 or rect.h <= 1:
            return None
        return Element(
            0,
            role,
            label,
            rect,
            "" if secure else _text(value),
            bool(node.CachedIsEnabled),
            bool(node.CachedHasKeyboardFocus),
            secure,
            role in PRESSABLE,
            node,
            page=inside,
        )

    def _walk(self, hwnd: int) -> tuple[list[Element], bool]:
        from comtypes import COMError

        uia = self._uia
        browser = self._name(hwnd) in BROWSERS
        out: list[Element] = []
        try:
            window = uia.root.ElementFromHandle(hwnd)
            found = window.FindAllBuildCache(DESCENDANTS, uia.visible, uia.cache)
            total = found.Length
            page: Rect | None = None
            for number in range(min(total, WALK_NODES)):
                node = found.GetElement(number)
                if browser and page is None and node.CachedControlType == 50030:
                    r = node.CachedBoundingRectangle
                    page = Rect(float(r.left), float(r.top), float(r.right - r.left), float(r.bottom - r.top))
                e = self._element(node, False, browser)
                if e is None:
                    continue
                if page is not None:
                    x, y = e.rect.center
                    e.page = page.x <= x <= page.x + page.w and page.y <= y <= page.y + page.h
                out.append(e)
            return out, total > WALK_NODES
        except (COMError, OSError) as e:
            raise ActionFailed("Windows would not let me read that window. It may be running as administrator") from e

    def _focused(self) -> Element | None:
        from comtypes import COMError

        uia = self._uia
        try:
            node = uia.root.GetFocusedElementBuildCache(uia.cache)
            if node is None or node.GetCachedPropertyValue(P_PID) in self._mine:
                return None
            e = self._element(node, False, self._name(self._front_id()) in BROWSERS)
            if e is None:
                e = Element(0, "other", _text(node.CachedName), None, handle=node, secure=bool(node.CachedIsPassword))
            e.focused = True
            return e
        except (COMError, OSError):
            return None

    def _dialog(self, hwnd: int, elements: list[Element]) -> tuple[bool, str]:
        if _class(hwnd) != "#32770" and not user32.GetWindow(hwnd, 4):  # a common dialog, or a window that another one owns
            return False, ""
        answer = user32.SendMessageW(hwnd, 0x0400, 0, 0)  # which button Return would press
        if (answer >> 16) & 0xFFFF == 0x534B and (button := user32.GetDlgItem(hwnd, answer & 0xFFFF)):
            return True, _title(button).replace("&", "")
        return True, ""

    def glance(self) -> Snapshot:
        hwnd = self._front_id()
        focus = self._focused()
        dialog, default = self._dialog(hwnd, [])
        return snapshot_of(
            self._name(hwnd), _title(hwnd), [focus] if focus else [], _screen(), dialog=dialog, default=default, window=_box(hwnd)
        )

    def snapshot(self) -> Snapshot:
        hwnd = self._front_id()
        elements, partial = self._walk(hwnd)
        dialog, default = self._dialog(hwnd, elements)
        return snapshot_of(
            self._name(hwnd),
            _title(hwnd),
            elements,
            _screen(),
            partial=partial,
            dialog=dialog,
            default=default,
            window=_box(hwnd),
        )

    def _again(self, element: Element) -> Element | None:
        from comtypes import COMError

        try:
            node = element.handle.BuildUpdatedCache(self._uia.cache)
            return self._element(node, element.page, False)
        except (COMError, OSError):
            return None

    def open_apps(self) -> list[str]:
        names: dict[str, str] = {}
        hwnd = user32.GetTopWindow(None)
        front = self._front_id()
        while hwnd:
            if (
                user32.IsWindowVisible(hwnd)
                and int(hwnd) != front
                and _pid_of(hwnd) not in self._mine
                and _title(hwnd)
                and not user32.GetWindowLongW(hwnd, -20) & 0x80
                and _class(hwnd) not in {"Progman", "Shell_TrayWnd"}
            ):
                name = self._name(int(hwnd))
                if name.lower() not in {"securityagent", "1password", "bitwarden", "keepassxc", "lastpass", "dashlane"}:
                    names.setdefault(name, _title(hwnd)[:60])
            hwnd = user32.GetWindow(hwnd, 2)
        return [f"{n} ({t})" if t != n else n for n, t in names.items()]

    @staticmethod
    def locked() -> bool:
        return locked()

    # ---- acting

    def _pattern(self, element: Element, number: int, interface: str):
        found = element.handle.GetCurrentPattern(number)
        if not found:
            return None
        return found.QueryInterface(getattr(self._uia.module, interface))

    def _invoke(self, element: Element) -> bool:
        from comtypes import COMError

        self._elevation()
        try:
            if p := self._pattern(element, INVOKE, "IUIAutomationInvokePattern"):
                p.Invoke()
            elif element.role == "checkbox" and (p := self._pattern(element, TOGGLE, "IUIAutomationTogglePattern")):
                p.Toggle()
            elif element.role in {"tab", "radio", "row"} and (
                p := self._pattern(element, SELECT, "IUIAutomationSelectionItemPattern")
            ):
                p.Select()
            elif p := self._pattern(element, EXPAND, "IUIAutomationExpandCollapsePattern"):
                p.Expand()
            else:
                return False
            return True
        except (COMError, OSError, ValueError):
            return False

    def _focus(self, element: Element) -> bool:
        from comtypes import COMError

        try:
            element.handle.SetFocus()
            return True
        except (COMError, OSError):
            return False

    def _elevation(self) -> None:
        """Windows silently drops input sent to a window with more rights than ours, so say so instead."""
        handle = kernel32.OpenProcess(0x1000, False, _pid_of(self._front_id()))
        if not handle:
            return
        try:
            if _elevated(handle) and not _elevated(kernel32.GetCurrentProcess()):
                raise ActionFailed("The window in front runs as administrator, so I cannot type or click there")
        finally:
            kernel32.CloseHandle(handle)

    def _keys(self, mods: list[str], last: str) -> None:
        if last not in VK:
            scan = user32.VkKeyScanW(ord(last)) if len(last) == 1 else -1
            if scan == -1:
                raise ActionFailed(f"I do not know the key {last!r}")
            code = scan & 0xFF
        else:
            code = VK[last]
        self._elevation()
        down = [_key(VK[m]) for m in mods]
        up = [_key(VK[m], flags=0x2) for m in reversed(mods)]
        _send(*down, _key(code), _key(code, flags=0x2), *up)

    def _letters(self, text: str) -> None:
        self._elevation()
        data = text.encode("utf-16-le")
        units = [int.from_bytes(data[i : i + 2], "little") for i in range(0, len(data), 2)]
        _send(*(x for unit in units for x in (_key(scan=unit, flags=0x4), _key(scan=unit, flags=0x4 | 0x2))))

    def _move(self, x: float, y: float) -> None:
        if not user32.SetCursorPos(int(x), int(y)):
            raise ActionFailed("Windows did not let me move the pointer")

    def _mouse(self, x: float, y: float, right: bool = False, count: int = 1) -> None:
        self._elevation()
        self._move(x, y)
        under = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)
        if under and OWN in _title(under):
            raise ActionFailed(_OURS)
        down, up = (0x8, 0x10) if right else (0x2, 0x4)
        for _ in range(count):
            _send(_mouse(down), _mouse(up))
            time.sleep(0.01)

    def _drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        self._elevation()
        self._move(*start)
        _send(_mouse(0x2))
        try:
            time.sleep(0.08)
            for n in range(1, 21):
                if self.interrupted():
                    break
                self._move(start[0] + (end[0] - start[0]) * n / 20, start[1] + (end[1] - start[1]) * n / 20)
                _send(_mouse(0x1))
                time.sleep(0.012)
            time.sleep(0.06)
        finally:
            _send(_mouse(0x4))  # never leave the button down

    def _wheel(self, dx: int, dy: int, amount: int, box: Rect | None) -> None:
        if box:
            self._move(*box.center)
        for _ in range(amount):
            if self.interrupted():
                raise ActionFailed("Stopped")
            _send(_mouse(0x800, dy * 120) if dy else _mouse(0x1000, dx * 120))
            time.sleep(0.008)

    # ---- the clipboard

    def _clipboard(self) -> str | None:
        if not self._open_clipboard():
            return None
        try:
            handle = user32.GetClipboardData(13)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            try:
                return ctypes.wstring_at(pointer) if pointer else None
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def _set_clipboard(self, text: str) -> bool:
        if not self._open_clipboard():
            return False
        try:
            user32.EmptyClipboard()
            data = ctypes.create_unicode_buffer(text)
            handle = kernel32.GlobalAlloc(0x2, ctypes.sizeof(data))
            pointer = kernel32.GlobalLock(handle) if handle else None
            if not pointer:
                return False
            ctypes.memmove(pointer, data, ctypes.sizeof(data))
            kernel32.GlobalUnlock(handle)
            return bool(user32.SetClipboardData(13, handle))
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _open_clipboard() -> bool:
        for _ in range(10):
            if user32.OpenClipboard(None):
                return True
            time.sleep(0.02)
        return False

    # ---- apps and files

    def _find_apps(self) -> dict[str, str]:
        """Everything in the Start menu, Store apps too: its name and the id Windows starts it by."""
        script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
        try:
            done = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                encoding="utf-8",
                timeout=30,
            )
            rows = json.loads(done.stdout or "[]")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {}
        rows = [rows] if isinstance(rows, dict) else rows
        return {
            str(r["Name"]): str(r["AppID"])
            for r in rows
            if r.get("Name") and r.get("AppID") and "uninstall" not in str(r["Name"]).lower()
        }

    def _launch(self, name: str) -> None:
        apps = self._apps or {}
        aliases = {
            "terminal": ("terminal", "windows terminal", "command prompt"),
            "file explorer": ("file explorer",),
            "finder": ("file explorer",),
            "system settings": ("settings",),
            "textedit": ("notepad",),
            "notes": ("notepad",),
        }
        wanted = aliases.get(name.lower(), (name.lower(),))
        lower = {k.lower(): v for k, v in apps.items()}
        app = next((lower[w] for w in (name.lower(), *wanted) if w in lower), None)
        if app is None:
            raise ActionFailed(f"I did not find an app called {name}")
        try:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app}"])
        except OSError as e:
            raise ActionFailed(f"Windows could not open {name}") from e

    def _edit(self, path: Path) -> None:
        editor = shutil.which("code.cmd") and shutil.which("code")
        exe = Path(editor).parent.parent / "Code.exe" if editor else None
        subprocess.Popen([str(exe) if exe and exe.exists() else "notepad.exe", str(path)], **detached())

    # ---- system controls

    def _control(self, command: str) -> None:
        if command in {"volume up", "volume down", "mute", "unmute"}:
            if command == "unmute":  # there is only a toggle, so turning up one step is what surely unmutes
                self._keys([], "volumeup")
                self._keys([], "volumedown")
            elif command == "mute":
                self._volume(mute=True)
            else:
                for _ in range(6):
                    self._keys([], "volumeup" if command == "volume up" else "volumedown")
        elif command.startswith("volume "):
            self._volume(level=int(command.split()[1]))
        elif command in {"play", "next", "previous"}:
            self._keys([], {"play": "mediaplay", "next": "medianext", "previous": "mediaprevious"}[command])
        elif command.startswith("brightness"):
            step = 10 if command.endswith("up") else -10
            self._powershell(
                "$b=(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness;"
                f"$n=[Math]::Max(0,[Math]::Min(100,$b+({step})));"
                "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
                "Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{Timeout=1;Brightness=$n}",
                "This screen does not let Windows set its brightness",
            )
        elif command.startswith("dark"):
            import winreg

            light = 0 if command == "dark on" else 1
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, light)
                winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light)
            user32.PostMessageW(wintypes.HWND(0xFFFF), 0x001A, 0, 0)  # tell open apps that the colours changed
        elif command.startswith("folder"):
            name = command.removeprefix("folder ")
            where = (
                "shell:RecycleBinFolder" if name == "trash" else str(Path.home() / {"movies": "Videos"}.get(name, FOLDERS[name]))
            )
            subprocess.Popen(["explorer.exe", where])
        elif command.startswith("settings"):
            page = command.removeprefix("settings ")
            uri = {
                "bluetooth": "ms-settings:bluetooth",
                "wifi": "ms-settings:network-wifi",
                "sound": "ms-settings:sound",
                "display": "ms-settings:display",
                "battery": "ms-settings:batterysaver",
                "keyboard": "ms-settings:typing",
                "trackpad": "ms-settings:devices-touchpad",
                "notifications": "ms-settings:notifications",
                "focus": "ms-settings:quiethours",
                "wallpaper": "ms-settings:personalization-background",
                "privacy": "ms-settings:privacy",
                "storage": "ms-settings:storagesense",
                "software update": "ms-settings:windowsupdate",
            }.get(page, "ms-settings:")
            os.startfile(uri)  # noqa: S606
        elif command.startswith("wifi"):
            os.startfile("ms-settings:network-wifi")  # switching it needs administrator rights, so the owner does it  # noqa: S606
        elif command.startswith("timer"):
            self._timer(int(command.split()[1]))
        elif command == "lock":
            user32.LockWorkStation()
        elif command == "screenshot":
            self._keys(["win"], "printscreen")
        elif command == "screenshot area":
            self._keys(["win", "shift"], "s")
        elif command.startswith("record"):
            self._keys(["win", "alt"], "r")  # the Game Bar's own recording of the front window
        elif command == "display off":
            user32.PostMessageW(wintypes.HWND(0xFFFF), 0x0112, 0xF170, 2)
        elif command == "sleep":
            ctypes.WinDLL("powrprof").SetSuspendState(0, 0, 0)
        elif command in {"restart", "shut down", "log out"}:
            flag = {"restart": "/r", "shut down": "/s", "log out": "/l"}[command]
            args = ["shutdown.exe", flag] + ([] if flag == "/l" else ["/t", "0"])
            if subprocess.run(args, capture_output=True, timeout=20).returncode:
                raise ActionFailed("Windows did not let me do that")
        else:
            raise ActionFailed("I cannot do that on Windows yet")

    def _volume(self, level: int | None = None, mute: bool = False) -> None:
        from prontus.pc.volume import endpoint

        try:
            volume = endpoint()
            if mute:
                volume.SetMute(True, None)
            else:
                volume.SetMasterVolumeLevelScalar(level / 100, None)
                volume.SetMute(False, None)
        except OSError as e:
            raise ActionFailed("I could not reach the speakers") from e

    @staticmethod
    def _powershell(script: str, failed: str) -> None:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop';" + script],
            capture_output=True,
            timeout=30,
        )
        if done.returncode:
            raise ActionFailed(failed)
