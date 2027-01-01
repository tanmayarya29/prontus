"""What the Windows and Linux backends share. Each one supplies the platform calls whose names start with an underscore.

Apps are reported under the names the safety gate already knows: every terminal is "Terminal", the file manager is
"File Explorer" and the system's password prompts are "SecurityAgent", so one set of rules covers all three systems.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

from prontus.backends.base import ActionFailed
from prontus.pc import keys
from prontus.types import Element, Rect, Snapshot, Step

MARK = 0x4A484154  # stamped on the input we make, so the owner's own can be told apart
WALK_SECONDS, WALK_NODES = 0.9, 2500
_HARMLESS = {".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".log"}
_SHOWN_AS = (("terminal", "terminal"), ("powershell", "terminal"), ("command prompt", "terminal"), ("konsole", "terminal"),
             ("files", "file explorer"), ("explorer", "file explorer"))
PRESSABLE = {"button", "link", "checkbox", "popup", "menuitem", "menu", "radio", "tab"}
BORROWS_LABEL = {"button", "link", "row", "cell", "radio", "tab", "popup", "checkbox"}

# Process name (without .exe) -> the name used everywhere else.
NAMES = {
    **dict.fromkeys(
        (
            "windowsterminal",
            "powershell_ise",
            "wsl",
            "bash",
            "ssh",
            "ubuntu",
            "python",
            "py",
            "node",
            "lxterminal",
            "mate-terminal",
            "qterminal",
            "urxvt",
            "cmd",
            "powershell",
            "pwsh",
            "conhost",
            "openconsole",
            "wezterm-gui",
            "wezterm",
            "alacritty",
            "kitty",
            "gnome-terminal-server",
            "gnome-terminal",
            "kgx",
            "ptyxis",
            "konsole",
            "xterm",
            "xfce4-terminal",
            "tilix",
            "terminator",
            "foot",
            "mintty",
            "ghostty",
            "warp",
            "hyper",
        ),
        "Terminal",
    ),
    **dict.fromkeys(("explorer", "nautilus", "org.gnome.nautilus", "dolphin", "thunar", "nemo"), "File Explorer"),
    **dict.fromkeys(
        (
            "consent",
            "credentialuibroker",
            "logonui",
            "lockapp",
            "polkit-gnome-authentication-agent-1",
            "polkit-kde-authentication-agent-1",
            "gcr-prompter",
            "pinentry",
        ),
        "SecurityAgent",
    ),
    # Where typing and Return start programs: the Start menu and the desktops' run boxes.
    **dict.fromkeys(("searchhost", "searchapp", "startmenuexperiencehost", "shellexperiencehost", "gnome-shell", "krunner",
                     "plasmashell", "rofi", "dmenu", "ulauncher", "albert"), "Start"),
    **dict.fromkeys(("keepass", "keepassxc", "org.keepassxc.keepassxc"), "keepassxc"),
    "1password": "1password",
    "bitwarden": "bitwarden",
    "lastpass": "lastpass",
    "dashlane": "dashlane",
    "seahorse": "passwords",
    "kwalletmanager5": "passwords",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "google-chrome": "Google Chrome",
    "chromium": "Chromium",
    "msedge": "Microsoft Edge",
    "firefox": "Firefox",
    "brave": "Brave Browser",
    "code": "Visual Studio Code",
    "cursor": "Cursor",
    "notepad": "Notepad",
    "slack": "Slack",
    "whatsapp": "WhatsApp",
    "outlook": "Microsoft Outlook",
    "olk": "Microsoft Outlook",
    "ms-teams": "Microsoft Teams",
    "teams": "Microsoft Teams",
    "telegram": "Telegram",
    "discord": "Discord",
    "signal": "Signal",
    "spotify": "Spotify",
    "winword": "Microsoft Word",
    "excel": "Microsoft Excel",
    "powerpnt": "Microsoft PowerPoint",
    "thunderbird": "Mail",
    "systemsettings": "Settings",
    "gnome-control-center": "Settings",
}


def app_name(process: str, fallback: str = "") -> str:
    process = process.removesuffix(" (deleted)")  # what Linux says of a program that was updated while it ran
    stem = process.lower().removesuffix(".exe")
    if stem.startswith("pinentry"):
        return "SecurityAgent"
    return NAMES.get(stem) or fallback or process.removesuffix(".exe") or "Unknown"


def pieces(text: str, size: int = 18):
    """Short runs of letters, with Return and Tab on their own."""
    run = ""
    for ch in text:
        if ch in "\n\t":
            if run:
                yield run
            run = ""
            yield ch
            continue
        run += ch
        if len(run) >= size:
            yield run
            run = ""
    if run:
        yield run


class Desktop:
    """`Backend` for a PC. Subclasses look and press; this decides what to do with each step."""

    def __init__(self) -> None:
        self.interrupted: Callable[[], bool] = lambda: False
        self._apps: dict[str, str] | None = None
        self.diary = _NoDiary()
        self._before: object = None  # the window in front before an app was opened

    # ---- looking

    def apps(self) -> list[str]:
        if self._apps is None:
            self._apps = self._find_apps()
        return list(self._apps)

    def browser(self) -> str:
        return ""

    def shown_as(self, name: str) -> str:
        """The name the app just opened goes by once it is in front: "Paint" runs as mspaint, "Calculator" as
        gnome-calculator. The engine asks this so that it can tell that the app has arrived."""
        want = name.lower()
        words = set(re.findall(r"\w{3,}", want)) - {"microsoft", "google", "windows", "the", "app"}
        alias = next((shown for part, shown in _SHOWN_AS if part in want), want)
        before, self._before = self._before, None
        end = time.monotonic() + 8
        while time.monotonic() < end and not self.interrupted():
            try:
                view, front = self.glance(), self._front_id()
            except ActionFailed:
                view = front = None
            if view is not None:
                app = view.app.lower()
                titled = words & set(re.findall(r"\w+", view.title.lower())) and front != before
                if app in {want, alias} or any(w in app for w in words) or titled:
                    return view.app
            time.sleep(0.1)
        return ""

    def refresh(self, element: Element) -> Element | None:
        if element.handle is None:
            return element
        now = self._again(element)
        if now is None:
            return None
        if not now.label and now.role in BORROWS_LABEL:
            now.label = element.label
        now.area = element.area
        if element.rect is None:
            now.rect = None
        return now

    def menu(self) -> list[Element]:
        """The menu commands that can be reached without opening anything."""
        return [e for e in self.snapshot().elements if e.role in {"menuitem", "menu"} and e.label]

    def screenshot(self, max_width: int = 1280) -> tuple[bytes, float, tuple[float, float]]:
        """Only the front window, so nothing else that is open can end up in the picture."""
        box = self._front_box()
        if box is None or box.w < 2 or box.h < 2:
            raise ActionFailed("There is no window to take a picture of")
        image = self._grab(box)
        width = int(min(max_width, box.w))
        image = image.convert("RGB").resize((width, max(1, round(image.height * width / image.width))))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=70)
        return out.getvalue(), box.w / width, (box.x, box.y)

    def _grab(self, box: Rect):
        try:
            from PIL import ImageGrab

            return ImageGrab.grab(bbox=(int(box.x), int(box.y), int(box.x + box.w), int(box.y + box.h)), all_screens=True)
        except (ImportError, OSError, ValueError, subprocess.SubprocessError) as e:
            raise ActionFailed(f"I could not take a picture of the window: {e}") from e

    # ---- acting

    def perform(self, step: Step, element: Element | None) -> None:
        match step.kind:
            case "point" | "wait" | "draw":
                return
            case _ if self.interrupted():
                raise ActionFailed("Stopped")
            case "open":
                self.apps()
                try:
                    self._before = self._front_id()
                except ActionFailed:
                    self._before = None
                self._launch(step.text)
            case "url":
                if not webbrowser.open(step.text):
                    raise ActionFailed(f"I could not open {step.text}")
            case "type" if step.keys == "paste":
                self._paste(step.text)
            case "type":
                self._type(step.text)
            case "file":
                self._file(step.label, step.text)
            case "press":
                self._press(step.keys)
            case "system":
                self._control(step.text)
            case "scroll":
                dx = {"left": -1, "right": 1}.get(step.direction, 0)
                dy = {"up": 1, "down": -1}.get(step.direction, 0)
                self._wheel(dx, dy, step.amount, self._front_box())
            case "click" | "double_click" | "right_click":
                self._click(step, element)
            case "drag":
                self._drag((step.x, step.y), step.to)
            case "remind" | "event":
                raise ActionFailed("Reminders and calendar events are only on the Mac for now")
            case _:
                raise ActionFailed("That is only on the Mac for now")

    def _click(self, step: Step, element: Element | None) -> None:
        if element is not None and step.kind == "click":
            if element.role == "field" and self._focus(element):
                return
            if element.pressable and self._invoke(element):
                return
        if element is not None:
            if element.rect is None:
                raise ActionFailed(f"“{element.label}” could not be pressed")
            x, y = element.rect.center
        else:
            x, y = step.x, step.y
        self._mouse(x, y, right=step.kind == "right_click", count=2 if step.kind == "double_click" else 1)

    def _press(self, combo: str) -> None:
        mods, last = keys.to_pc(combo, self._in_terminal())
        self._keys(mods, last)

    def _type(self, text: str) -> None:
        home = self._front_id()
        for number, piece in enumerate(pieces(text)):
            if self.interrupted():
                raise ActionFailed("Stopped")
            if number % 4 == 3 and self._front_id() != home:
                raise ActionFailed("Another app came to the front while I was typing")
            if piece in {"\n", "\t"}:
                self._keys([], "return" if piece == "\n" else "tab")
            else:
                self._letters(piece)
                time.sleep(0.006)

    def _paste(self, text: str) -> None:
        """Through the clipboard, which gets back the text that was on it."""
        kept = self._clipboard()
        if not self._set_clipboard(text):
            self._type(text)
            return
        self._press("cmd+v")
        time.sleep(0.35)
        if self._clipboard() == text:
            self._set_clipboard(kept or "")

    def _file(self, name: str, text: str) -> None:
        """A new file in Documents, never over an old one. Opened in an editor, never run: Windows runs an opened script."""
        folder = Path.home() / "Documents" / "Prontus"
        folder.mkdir(parents=True, exist_ok=True)
        name = os.path.basename(name).lstrip(". ") or "note.txt"
        if Path(name).suffix.lower() not in _HARMLESS:  # a later double-click must not be able to run what was written
            name += ".txt"
        path, n = folder / name, 1
        while True:
            try:
                with path.open("x", encoding="utf-8") as f:
                    f.write(text if text.endswith("\n") else text + "\n")
                break
            except FileExistsError:
                n += 1
                path = folder / f"{Path(name).stem} {n}{Path(name).suffix}"
        self._edit(path)

    # ---- system controls every PC does the same way

    def _timer(self, seconds: int) -> None:
        """On its own, so it still rings if Prontus is closed."""
        subprocess.Popen(
            [sys.executable, "-m", "prontus.pc.timer", str(int(time.time()) + seconds)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **detached(),
        )


def detached() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


class _NoDiary:
    """Calendar and reminders are only read on the Mac for now."""

    def __getattr__(self, name: str):
        def no(*args, **kwargs):
            raise ActionFailed("Calendar and reminders are only on the Mac for now")

        return no


def snapshot_of(app: str, title: str, elements: list[Element], screen: tuple[float, float], **more) -> Snapshot:
    for number, element in enumerate(elements):
        element.id = number
    return Snapshot(app, title, elements, screen, **more)
