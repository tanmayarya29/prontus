"""Linux: read and press controls through AT-SPI; type and click through XTest on X11, or the desktop portal on Wayland."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from prontus.backends.base import ActionFailed
from prontus.backends.desktop import PRESSABLE, WALK_NODES, WALK_SECONDS, Desktop, app_name, detached, snapshot_of
from prontus.pc import OWN, atspi
from prontus.system import FOLDERS
from prontus.types import Element, Rect, Snapshot

ROLES = {
    "push button": "button",
    "button": "button",
    "toggle button": "checkbox",
    "link": "link",
    "check box": "checkbox",
    "switch": "checkbox",
    "entry": "field",
    "password text": "field",
    "spin button": "field",
    "editbar": "field",
    "terminal": "field",
    "text": "field",
    "combo box": "popup",
    "menu item": "menuitem",
    "check menu item": "menuitem",
    "radio menu item": "menuitem",
    "menu": "menu",
    "list item": "row",
    "table row": "row",
    "tree item": "row",
    "table cell": "cell",
    "label": "text",
    "static": "text",
    "heading": "text",
    "paragraph": "text",
    "slider": "slider",
    "radio button": "radio",
    "page tab": "tab",
    "image": "image",
    "icon": "image",
}
_OURS = "That is Prontus's own window, which only you may use"
BROWSERS = {"Google Chrome", "Chromium", "Firefox", "Brave Browser", "Microsoft Edge"}


def _words(value: str, most: int = 300) -> str:
    return " ".join(value.split())[:most]


def desktop_entries(folders: list[Path]) -> dict[str, str]:
    """Installed apps from their .desktop files: the shown name and the file. The first folder wins, as the desktop does it."""
    found: dict[str, str] = {}
    seen: set[str] = set()
    for folder in folders:
        for path in sorted(folder.glob("**/*.desktop")):
            if path.name in seen:
                continue
            seen.add(path.name)
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            entry = text.split("[Desktop Entry]", 1)[-1].split("\n[", 1)[0]
            fields = dict(line.split("=", 1) for line in entry.splitlines() if "=" in line and not line.startswith("#"))
            if fields.get("Type", "").strip() != "Application" or "true" in {
                fields.get("NoDisplay", "").strip(),
                fields.get("Hidden", "").strip(),
            }:
                continue
            if name := fields.get("Name", "").strip():
                found.setdefault(name, str(path))
    return found


def data_folders() -> list[Path]:
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    rest = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    extra = ["/var/lib/flatpak/exports/share", str(Path.home() / ".local/share/flatpak/exports/share"), "/var/lib/snapd/desktop"]
    return [Path(p) / "applications" for p in [home, *rest.split(":"), *extra] if p]


def wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


class LinuxBackend(Desktop):
    def __init__(self, bus: atspi.Bus | None = None, x11=None) -> None:
        super().__init__()
        self._me = os.getpid()
        self._wayland = wayland() and x11 is None
        self._bus = bus
        self._x = x11
        if not self._wayland and self._x is None:
            from prontus.pc.x11 import X11

            self._x = X11()
        self._portal = None

    @property
    def bus(self) -> atspi.Bus:
        if self._bus is None:
            try:
                self._bus = atspi.connect()
            except atspi.AtspiError as e:
                raise ActionFailed(str(e)) from e
        return self._bus

    @property
    def acted_at(self) -> float:
        return getattr(self._x, "acted_at", 0.0)

    # ---- which window

    def _front(self) -> tuple[atspi.Node | None, str, str]:
        """The window in front as accessibility knows it (None if its app publishes nothing), the app's name and the title."""
        number, pid, title = self._x.active() if self._x else (0, 0, "")
        if OWN in title and pid != self._me:
            raise ActionFailed(_OURS)
        fallback: tuple[atspi.Node, int] | None = None
        for app in atspi.desktop(self.bus):
            try:
                owner = app.pid()
                if owner == self._me or (pid and owner != pid):
                    continue
                for window in app.children():
                    if window.state() & (1 << atspi.ACTIVE):
                        if OWN in window.label():
                            raise ActionFailed(_OURS)
                        return window, self._process(owner, app), title or _words(window.label())
                    if pid and fallback is None:
                        fallback = window, owner
            except atspi.AtspiError:
                continue
        if fallback:
            window, owner = fallback
            return window, self._process(owner, None), title
        if number:
            return None, self._process(pid, None), title
        raise ActionFailed("There is no window open to work in")

    @staticmethod
    def _process(pid: int, app: atspi.Node | None) -> str:
        try:
            name = Path(os.readlink(f"/proc/{pid}/exe")).name
        except OSError:
            name = ""
        label = ""
        if app is not None:
            try:
                label = app.label()
            except atspi.AtspiError:
                pass
        # A script runs under its interpreter, so the app's own name says more than "python3".
        if name.startswith(("python", "gjs", "java", "electron")) or not name:
            name = label or name
        return app_name(name)

    def _front_id(self) -> object:
        if self._x:
            return self._x.active()[0]
        window = self._front()[0]
        return (window.name, window.path) if window else None

    def _front_box(self) -> Rect | None:
        if self._wayland:
            raise ActionFailed("On Wayland I cannot take pictures of a window. An X11 session can")
        window = self._front()[0]
        return self._rect(window) if window else None

    def _in_terminal(self) -> bool:
        return self._front()[1] == "Terminal"

    def _screen(self) -> tuple[float, float]:
        return self._x.screen() if self._x else (0.0, 0.0)

    # ---- reading

    @staticmethod
    def _rect(node: atspi.Node) -> Rect | None:
        try:
            x, y, w, h = node.extents()
        except atspi.AtspiError:
            return None
        return Rect(float(x), float(y), float(w), float(h)) if w > 0 and h > 0 and x > -30000 and y > -30000 else None

    def _element(self, node: atspi.Node, role_name: str, state: int) -> Element | None:
        role = ROLES.get(role_name)
        if role is None:
            return None
        editable = bool(state & (1 << atspi.EDITABLE))
        if role_name == "text" and not editable:
            role = "text"
        secure = role_name == "password text"
        label = _words(node.label())
        value = ""
        if role == "field" and not secure:
            try:
                value = _words(node.text())
            except atspi.AtspiError:
                pass
        elif role in {"checkbox", "radio", "tab"}:
            value = "on" if state & ((1 << atspi.CHECKED) | (1 << atspi.SELECTED)) else "off"
        elif role == "text" and not label:
            try:
                label = _words(node.text())
            except atspi.AtspiError:
                pass
        if not label:
            label = _words(node.description())
        rect = self._rect(node)
        if rect is None and not self._wayland:
            return None
        enabled = bool(state & ((1 << atspi.ENABLED) | (1 << atspi.SENSITIVE)))
        return Element(0, role, label, rect, value, enabled, bool(state & (1 << atspi.FOCUSED)), secure, role in PRESSABLE, node)

    def _walk(self, root: atspi.Node, browser: bool) -> tuple[list[Element], bool, Element | None, str]:
        """Every control on screen in this window, the one with the focus, and the button Return would press."""
        out: list[Element] = []
        focused, default = None, ""
        stack: list[tuple[atspi.Node, bool]] = [(root, False)]
        end, visited = time.monotonic() + WALK_SECONDS, 0
        texts: dict[int, list[str]] = {}
        owners: list[int | None] = [None]
        while stack:
            if visited >= WALK_NODES or time.monotonic() > end:
                return out, True, focused, default
            node, inside = stack.pop()
            owner = owners.pop()
            visited += 1
            try:
                state = node.state()
                if visited > 1 and not state & (1 << atspi.SHOWING):
                    continue
                role_name = node.role()
                e = self._element(node, role_name, state)
                if e is not None:
                    e.page = inside
                    out.append(e)
                    if e.focused:
                        focused = e
                    if e.role == "button" and state & (1 << atspi.IS_DEFAULT):
                        default = e.label
                    if e.role in {"button", "link", "row", "cell", "radio", "tab", "popup", "checkbox"} and not e.label:
                        texts[len(out) - 1] = []
                        owner = len(out) - 1
                    elif e.label and owner is not None and e.role in {"text", "image", "link", "button"}:
                        texts[owner].append(e.label)
                inside = inside or (browser and role_name == "document web")
                for child in reversed(node.children()[:300]):
                    stack.append((child, inside))
                    owners.append(owner)
            except atspi.AtspiError:
                continue
        for number, words in texts.items():
            out[number].label = " ".join(words[:3])[:120]
        return out, False, focused, default

    def _dialog(self, window: atspi.Node) -> bool:
        try:
            return window.role() in {"dialog", "alert", "file chooser"} or bool(window.state() & (1 << atspi.MODAL))
        except atspi.AtspiError:
            return False

    def snapshot(self) -> Snapshot:
        window, name, title = self._front()
        if window is None:
            return Snapshot(name, title, screen=self._screen())
        elements, partial, _, default = self._walk(window, name in BROWSERS)
        dialog = self._dialog(window)
        return snapshot_of(
            name,
            title,
            elements,
            self._screen(),
            partial=partial,
            dialog=dialog,
            default=default if dialog else "",
            window=self._rect(window),
        )

    def glance(self) -> Snapshot:
        window, name, title = self._front()
        if window is None:
            return Snapshot(name, title, screen=self._screen())
        _, _, focused, default = self._walk(window, name in BROWSERS)
        dialog = self._dialog(window)
        return snapshot_of(
            name,
            title,
            [focused] if focused else [],
            self._screen(),
            dialog=dialog,
            default=default if dialog else "",
            window=self._rect(window),
        )

    def _again(self, element: Element) -> Element | None:
        try:
            now = self._element(element.handle, element.handle.role(), element.handle.state())
        except atspi.AtspiError:
            return None
        if now is not None:
            now.id, now.page = element.id, element.page
        return now

    def open_apps(self) -> list[str]:
        front, names = self._front()[1], []
        for app in atspi.desktop(self.bus):
            try:
                if app.pid() != self._me and app.children():
                    names.append(self._process(app.pid(), app))
            except atspi.AtspiError:
                continue
        hidden = {front, "SecurityAgent", "1password", "bitwarden", "keepassxc", "passwords"}
        return [n for n in dict.fromkeys(names) if n not in hidden]

    @staticmethod
    def locked() -> bool:
        try:
            done = subprocess.run(
                ["loginctl", "show-session", "self", "-p", "LockedHint", "--value"], capture_output=True, text=True, timeout=3
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return done.stdout.strip() == "yes"

    # ---- acting

    def _invoke(self, element: Element) -> bool:
        try:
            return element.handle.do_action()
        except atspi.AtspiError:
            return False

    def _focus(self, element: Element) -> bool:
        try:
            return element.handle.grab_focus()
        except atspi.AtspiError:
            return False

    @property
    def _input(self):
        if not self._wayland:
            return self._x
        if self._portal is None:
            from prontus.pc.portal import Portal

            self._portal = Portal()
        return self._portal

    def _keys(self, mods: list[str], last: str) -> None:
        self._input.keys(mods, last)

    def _letters(self, text: str) -> None:
        self._input.letters(text)

    def _type(self, text: str) -> None:
        """On Wayland, put the words straight into the focused box when the app lets us; keys are the other way."""
        if self._wayland and not self._in_terminal():
            focus = self.glance().focused
            if focus is not None and focus.role == "field":
                try:
                    if focus.handle.insert(text):
                        return
                except atspi.AtspiError:
                    pass
        super()._type(text)

    def _pointer(self):
        if self._wayland:
            raise ActionFailed("On Wayland I can only press controls by name, not click at a place. An X11 session can")
        return self._x

    def _mouse(self, x: float, y: float, right: bool = False, count: int = 1) -> None:
        pointer = self._pointer()
        pointer.move(x, y)
        for _ in range(count):
            pointer.button(3 if right else 1, True)
            pointer.button(3 if right else 1, False)
            time.sleep(0.01)

    def _drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        pointer = self._pointer()
        pointer.move(*start)
        pointer.button(1, True)
        try:
            time.sleep(0.08)
            for n in range(1, 21):
                if self.interrupted():
                    break
                pointer.move(start[0] + (end[0] - start[0]) * n / 20, start[1] + (end[1] - start[1]) * n / 20)
                time.sleep(0.012)
            time.sleep(0.06)
        finally:
            pointer.button(1, False)

    def _wheel(self, dx: int, dy: int, amount: int, box: Rect | None) -> None:
        pointer = self._pointer()
        if box:
            pointer.move(*box.center)
        number = (4 if dy > 0 else 5) if dy else (7 if dx > 0 else 6)
        for _ in range(amount):
            if self.interrupted():
                raise ActionFailed("Stopped")
            pointer.button(number, True)
            pointer.button(number, False)
            time.sleep(0.008)

    def perform(self, step, element) -> None:
        if step.kind == "scroll" and self._wayland:
            for _ in range(step.amount):
                self._keys([], {"up": "up", "down": "down", "left": "left", "right": "right"}[step.direction])
            return
        super().perform(step, element)

    # ---- the clipboard

    def _clipboard(self) -> str | None:
        for command in (["wl-paste", "-n"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-ob"]):
            if shutil.which(command[0]):
                try:
                    done = subprocess.run(command, capture_output=True, timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    return None
                return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None
        return None

    def _set_clipboard(self, text: str) -> bool:
        for command in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
            if shutil.which(command[0]) and (command[0].startswith("wl-") == self._wayland):
                try:
                    # These stay alive to serve the clipboard, so their output must not be a pipe we wait on.
                    subprocess.run(command, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                except (OSError, subprocess.TimeoutExpired):
                    return False
                return True
        return False

    # ---- apps and files

    def _find_apps(self) -> dict[str, str]:
        return desktop_entries(data_folders())

    def _launch(self, name: str) -> None:
        apps = self._apps or {}
        lower = {k.lower(): v for k, v in apps.items()}
        aliases = {
            "terminal": ("terminal", "konsole", "console", "xfce terminal"),
            "file explorer": ("files", "dolphin", "thunar", "nemo"),
            "finder": ("files", "dolphin", "thunar"),
            "system settings": ("settings", "system settings"),
            "settings": ("settings", "system settings"),
            "notes": ("notes", "text editor", "gedit", "kate"),
            "textedit": ("text editor", "gedit", "kate"),
            "google chrome": ("google chrome", "chromium"),
            "firefox": ("firefox", "firefox web browser"),
        }
        path = next((lower[w] for w in (name.lower(), *aliases.get(name.lower(), ())) if w in lower), None)
        if path is None:
            raise ActionFailed(f"I did not find an app called {name}")
        command = ["gio", "launch", path] if shutil.which("gio") else ["gtk-launch", Path(path).stem]
        try:
            subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached()
            )
        except OSError as e:
            raise ActionFailed(f"I could not open {name}") from e

    def _edit(self, path: Path) -> None:
        editor = next((e for e in ("code", "gnome-text-editor", "gedit", "kate", "mousepad", "xed") if shutil.which(e)), None)
        if editor:
            subprocess.Popen([editor, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached())

    # ---- system controls

    def _run(self, *choices: list[str], failed: str) -> None:
        """The first of these commands that is installed does it."""
        for command in choices:
            if shutil.which(command[0]):
                if subprocess.run(command, capture_output=True, timeout=20).returncode:
                    raise ActionFailed(failed)
                return
        raise ActionFailed(f"{failed}: install {shlex.join(choices[0]).split()[0]}")

    def _control(self, command: str) -> None:
        sink = "@DEFAULT_AUDIO_SINK@"
        if command in {"volume up", "volume down"}:
            sign = "+" if command.endswith("up") else "-"
            self._run(
                ["wpctl", "set-volume", "-l", "1.0", sink, f"12%{sign}"],
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}12%"],
                failed="I could not change the volume",
            )
        elif command.startswith("volume "):
            level = int(command.split()[1])
            self._run(
                ["wpctl", "set-volume", sink, f"{level}%"],
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
                failed="I could not change the volume",
            )
        elif command in {"mute", "unmute"}:
            on = "1" if command == "mute" else "0"
            self._run(
                ["wpctl", "set-mute", sink, on],
                ["pactl", "set-sink-mute", "@DEFAULT_SINK@", on],
                failed="I could not mute the sound",
            )
        elif command in {"play", "next", "previous"}:
            if shutil.which("playerctl"):
                self._run(["playerctl", {"play": "play-pause"}.get(command, command)], failed="Nothing is playing")
            else:
                self._keys([], {"play": "mediaplay", "next": "medianext", "previous": "mediaprevious"}[command])
        elif command.startswith("brightness"):
            self._run(
                ["brightnessctl", "set", "+10%" if command.endswith("up") else "10%-"], failed="I could not change the brightness"
            )
        elif command.startswith("dark"):
            scheme = "prefer-dark" if command == "dark on" else "default"
            self._run(
                ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", scheme],
                ["plasma-apply-colorscheme", "BreezeDark" if command == "dark on" else "BreezeLight"],
                failed="I could not change the colours",
            )
        elif command.startswith("folder"):
            name = command.removeprefix("folder ")
            where = "trash:///" if name == "trash" else str(Path.home() / {"movies": "Videos"}.get(name, FOLDERS[name]))
            if name != "trash" and not os.path.isdir(where):
                raise ActionFailed(f"There is no {name} folder here")
            subprocess.Popen(["xdg-open", where], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached())
        elif command.startswith("settings"):
            page = command.removeprefix("settings ")
            gnome = {
                "bluetooth": "bluetooth",
                "wifi": "wifi",
                "sound": "sound",
                "display": "display",
                "battery": "power",
                "keyboard": "keyboard",
                "trackpad": "mouse",
                "notifications": "notifications",
                "focus": "notifications",
                "wallpaper": "background",
                "privacy": "privacy",
                "storage": "info-overview",
                "software update": "info-overview",
            }
            tool = next((t for t in ("gnome-control-center", "systemsettings") if shutil.which(t)), None)
            if not tool:
                raise ActionFailed("I do not know this desktop's settings")
            args = [tool, gnome[page]] if tool == "gnome-control-center" and page in gnome else [tool]
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached())
        elif command.startswith("wifi"):
            self._run(["nmcli", "radio", "wifi", command.split()[1]], failed="I could not switch Wi-Fi")
        elif command.startswith("timer"):
            self._timer(int(command.split()[1]))
        elif command == "lock":
            self._run(["loginctl", "lock-session"], failed="I could not lock the screen")
        elif command.startswith("screenshot"):
            self._keys(["shift"] if command == "screenshot area" else [], "printscreen")
        elif command == "sleep":
            self._run(["systemctl", "suspend"], failed="I could not put it to sleep")
        elif command == "display off":
            self._run(["xset", "dpms", "force", "off"], failed="I could not turn the screen off")
        elif command == "restart":
            self._run(["systemctl", "reboot"], failed="I could not restart")
        elif command == "shut down":
            self._run(["systemctl", "poweroff"], failed="I could not shut down")
        elif command == "log out":
            self._run(
                ["gnome-session-quit", "--logout", "--no-prompt"],
                ["loginctl", "terminate-user", str(os.getuid())],
                failed="I could not log out",
            )
        else:
            raise ActionFailed("I cannot do that on Linux yet")
