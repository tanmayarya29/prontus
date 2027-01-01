"""What Prontus knows about an app: a short guide for the popular ones, and for every app the commands in its own menus.

The menus are read once when an app first comes to the front, and kept, so the model already knows "Export as PDF is
File > Export, cmd+e" before anyone asks. Only command names and shortcuts are kept, never documents or window text.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from rapidfuzz import fuzz

from prontus.memory import _atomic_write

# One line each, because every extra word slows a small model down.
APPS = {
    "Safari": "cmd+l address bar, cmd+t new tab, cmd+w close tab, cmd+shift+t reopen tab, cmd+r reload, cmd+f find on page, cmd+d bookmark, cmd+shift+n private window, cmd+[ back.",
    "Google Chrome": "cmd+l address bar, cmd+t new tab, cmd+w close tab, cmd+shift+t reopen tab, cmd+shift+a search open tabs, cmd+f find on page, cmd+shift+n incognito, cmd+y history, cmd+shift+j downloads, cmd+[ back.",
    "Arc": "cmd+t opens the command bar: type an address or search, then return. cmd+s sidebar, cmd+shift+c copy address, cmd+shift+n private window.",
    "Brave Browser": "cmd+l address bar, cmd+t new tab, cmd+shift+a search tabs, cmd+shift+n private window, cmd+y history.",
    "Firefox": "cmd+l address bar, cmd+t new tab, cmd+shift+t reopen tab, cmd+shift+p private window, cmd+f find.",
    "Microsoft Edge": "cmd+l address bar, cmd+t new tab, cmd+shift+a search tabs, cmd+shift+n private window.",
    "Finder": "cmd+shift+g go to a folder by path, cmd+shift+n new folder, cmd+shift+d Desktop, cmd+option+l Downloads, cmd+shift+a Applications, cmd+f search, return renames, cmd+o opens, space previews, cmd+delete moves to Trash (risky).",
    "Notes": "cmd+n new note, cmd+shift+n new folder, cmd+option+f search all notes, cmd+shift+l checklist, cmd+b bold. The first line becomes the title.",
    "Reminders": "cmd+n new reminder, cmd+shift+n new list, return adds the next one.",
    "Calendar": "cmd+n quick event: type like 'Lunch with Priya Friday 1pm' and press return. cmd+t today, cmd+1 day, cmd+2 week, cmd+3 month, cmd+shift+t go to date.",
    "Mail": "cmd+n new message, cmd+r reply, cmd+shift+r reply all, cmd+shift+f forward, cmd+option+f search, cmd+shift+d sends (risky). In a new message tab moves from To to Subject to the text.",
    "Microsoft Outlook": "cmd+n new, cmd+r reply, cmd+shift+r reply all, cmd+j forward, cmd+option+f search, cmd+return sends (risky), cmd+1 mail, cmd+2 calendar.",
    "Messages": "cmd+n new message: type a name, press return, then tab to the text. cmd+f search. return sends (risky).",
    "WhatsApp": "cmd+f searches chats: type a name, press down then return to open it. cmd+n new chat. return sends (risky), shift+return new line.",
    "Slack": "cmd+k opens the switcher: type a person or channel, then return. shift+return new line, return sends (risky). cmd+shift+a all unread, cmd+g search.",
    "Telegram": "cmd+k searches chats, return opens. return sends (risky).",
    "Discord": "cmd+k quick switcher, type a name, return. return sends (risky).",
    "Microsoft Teams": "cmd+e search, cmd+n new chat, cmd+2 chat, cmd+4 calendar, cmd+shift+m mute in a call.",
    "zoom.us": "cmd+shift+a mute, cmd+shift+v camera, cmd+shift+s share screen, cmd+w leave (risky).",
    "Spotify": "cmd+k or cmd+l search: type, return, then click the song. space play or pause, cmd+right next, cmd+left previous, cmd+s shuffle.",
    "Music": "space play or pause, cmd+f search, cmd+right next, cmd+left previous.",
    "Visual Studio Code": "cmd+p open a file by name, cmd+shift+p run any command by name, cmd+shift+f search the project, ctrl+` terminal, cmd+b sidebar, cmd+/ comment, ctrl+g go to line, shift+option+f format.",
    "Cursor": "cmd+p open a file by name, cmd+shift+p run any command, cmd+l AI chat, cmd+k edit with AI, cmd+shift+f search the project, ctrl+` terminal.",
    "Xcode": "cmd+r run, cmd+b build, cmd+u test, cmd+shift+o open quickly, cmd+. stop.",
    "Terminal": "cmd+t new tab, cmd+k clear. ctrl+c stops a command. return runs what is typed (risky).",
    "iTerm": "cmd+t new tab, cmd+d split, cmd+k clear. return runs what is typed (risky).",
    "Notion": "cmd+p search or jump to a page, cmd+n new page, / inserts a block, cmd+shift+l dark mode.",
    "Obsidian": "cmd+o open a note by name, cmd+n new note, cmd+p any command, cmd+shift+f search.",
    "Microsoft Word": "cmd+b bold, cmd+s save, cmd+f find, cmd+p print, cmd+shift+s save as, cmd+option+1 heading 1.",
    "Microsoft Excel": "ctrl+g go to a cell: type it, press return. Then type a value and press return. = starts a formula. cmd+shift+t adds a sum, cmd+shift+f filter.",
    "Microsoft PowerPoint": "cmd+shift+n new slide, cmd+d duplicate, cmd+return play from this slide, cmd+shift+return play from the start.",
    "Pages": "cmd+n new, cmd+b bold, cmd+p print. Export is File > Export To.",
    "Numbers": "Click a cell, type, press return. = starts a formula. Export is File > Export To.",
    "Keynote": "cmd+shift+n new slide, cmd+option+p play. Export is File > Export To.",
    "Preview": "cmd+shift+a markup tools, cmd+l rotate, cmd+f find, cmd+p print. Export is File > Export.",
    "Photos": "cmd+f search, return edits, cmd+shift+e export.",
    "Figma": "v move, f frame, r rectangle, t text, cmd+/ any command by name, cmd+shift+e export.",
    "Claude": "cmd+n new chat, then type and press return. cmd+k search chats.",
    "ChatGPT": "cmd+n new chat, then type and press return. cmd+k search chats.",
    "System Settings": "cmd+f search: type a setting such as Bluetooth, press return. Pages are in the list on the left.",
    "App Store": "cmd+f search. Get and the price buttons install or buy (risky).",
    "Calculator": "Type the sum and press return.",
    "Maps": "cmd+f search for a place, cmd+r directions.",
    "Activity Monitor": "cmd+f search for a process. The x button quits it (risky).",
}
# How to do things on any Mac. Only the lines that match the request are sent.
HOW = [line.split("|") for line in """
screenshot screen capture photo|cmd+shift+3 takes the whole screen, cmd+shift+4 an area, cmd+shift+5 opens recording options. Files go to the Desktop.
record screen recording video|cmd+shift+5, then choose a recording button. Stop from the menu bar.
force quit frozen stuck hang not responding|cmd+option+escape opens Force Quit.
lock|cmd+ctrl+q locks the Mac.
emoji|cmd+ctrl+space opens the emoji picker.
spotlight find app file search mac|cmd+space opens Spotlight: type, then return.
switch app window|cmd+tab switches apps, cmd+` switches windows of one app.
split screen side tile half left right window|ctrl+fn+left or ctrl+fn+right tiles the window to half. ctrl+fn+f fills the screen.
desktop show|fn+f11 shows the desktop. ctrl+up shows all windows.
wifi wi-fi network internet|System Settings > Wi-Fi, or Control Centre at the top right.
bluetooth headphones airpods|System Settings > Bluetooth, or Control Centre at the top right.
do not disturb focus notifications silence|Control Centre > Focus, or System Settings > Focus.
wallpaper background|System Settings > Wallpaper.
default browser|System Settings > Desktop & Dock > Default web browser.
storage disk space full free|System Settings > General > Storage.
update software macos|System Settings > General > Software Update.
trash empty deleted bin|Finder > Empty Trash is cmd+shift+delete (risky).
hidden files dotfiles|cmd+shift+. in Finder shows or hides hidden files.
rename file|Select it in Finder and press return.
copy path|cmd+option+c in Finder copies the path of the selected file.
zip compress|Select in Finder, then File > Compress.
pdf save export|cmd+p, then the PDF menu at the bottom of the print window. Many apps have File > Export.
downloads folder|cmd+option+l in Finder.
paste plain without formatting style|cmd+shift+option+v pastes without formatting.
special accent language keyboard input|ctrl+space or the globe key switches the keyboard language.
dictation speak text|Press the microphone key or fn twice.
permission access allow privacy|System Settings > Privacy & Security.
sleep restart shut down turn off log out|These are in the Apple menu, at the top left (risky).
amazon|Open with a url step https://www.amazon.in/s?k=WORDS&high-price=5000&s=review-rank : high-price and low-price are in rupees, s=review-rank puts the best rated first, s=price-asc-rank the cheapest.
flipkart|Open with a url step https://www.flipkart.com/search?q=WORDS&sort=popularity , or sort=price_asc.
flight flights fly|Open with a url step https://www.google.com/travel/flights?q=flights from CITY to CITY on DATE .
hotel hotels|Open with a url step https://www.google.com/travel/search?q=hotels in CITY .
near nearby|Open with a url step https://www.google.com/maps/search/WORDS near me .
airdrop share send file phone|Select the file in Finder, then Share > AirDrop.
font bigger text larger size|cmd+= makes text larger in most apps, cmd+- smaller.
""".strip().splitlines()]


class Guide:
    def __init__(self, folder: Path | None = None):
        self._folder, self._menus, self._lock = folder, {}, threading.Lock()

    def _file(self, app: str) -> Path | None:
        name = re.sub(r"[^\w-]+", "-", app).strip("-").lower() or "app"
        return self._folder / f"{name}.json" if self._folder else None

    def knows(self, app: str) -> bool:
        return bool(self.commands(app))

    def commands(self, app: str) -> list[tuple[str, str, str]]:
        """(command, menu, shortcut) for every command in the app's menus, if they have been read before."""
        with self._lock:
            if app not in self._menus:
                try:
                    rows = json.loads(self._file(app).read_text(encoding="utf-8")) if self._folder else []
                    self._menus[app] = [(str(a), str(b), str(c)) for a, b, c in rows]
                except (OSError, ValueError, TypeError):
                    self._menus[app] = []
            return self._menus[app]

    def learn(self, app: str, rows: list[tuple[str, str, str]]) -> None:
        rows = [(a[:80], b[:40], c) for a, b, c in rows if a][:400]
        # Menus such as History, Bookmarks, Open Recent and People hold personal activity. Leave those out,
        # while keeping structural menus (like Window/Tab tiling and Pin Tab).
        rows = [r for r in rows if not re.search(r"history|bookmark|recent|people|profile", r[1], re.I)]
        if not rows:
            return
        with self._lock:
            self._menus[app] = rows
        if self._folder:
            try:
                _atomic_write(self._file(app), json.dumps(rows, ensure_ascii=False))
            except OSError:
                pass

    def about(self, app: str, request: str, tips: str = "") -> str:
        """What is worth telling the model for this request in this app."""
        parts = [t for t in (APPS.get(app, ""), tips) if t]
        words = {w for w in re.findall(r"[a-z]{2,}", request.lower()) if w not in _COMMON}
        scored = []
        for name, menu, keys in self.commands(app):
            have = set(re.findall(r"[a-z]{2,}", f"{name} {menu}".lower()))
            score = 40 * len(words & have) + (fuzz.partial_ratio(name.lower(), request.lower()) if len(name) > 4 else 0)
            if score >= 75:
                scored.append((score, f"{name} ({menu}{', ' + keys if keys else ''})"))
        if scored:
            parts.append("Matching menu commands, which you can click by label: " + "; ".join(t for _, t in sorted(scored, reverse=True)[:10]) + ".")
        specific = words - _GENERIC
        how_hits = []
        for keys, fact in HOW:
            key_set = set(keys.split())
            overlap = specific & key_set
            if overlap:
                how_hits.append((len(overlap), fact))
        parts += [f"On a Mac: {fact}" for _, fact in sorted(how_hits, key=lambda x: -x[0])[:3]]
        return " ".join(parts)

    def shortcut(self, app: str, command: str) -> str:
        wanted = command.lower().strip(" .…")
        return next((k for n, _, k in self.commands(app) if k and n.lower().strip(" .…") == wanted), "")


_COMMON = {"the", "and", "this", "that", "with", "for", "from", "into", "open", "please", "you", "can", "how", "what", "make", "all",
           "karo", "kar", "hai", "mein", "aur", "left", "right", "show", "file", "find", "turn", "off"}
_GENERIC = {"app", "window", "screen", "text", "size", "space", "language", "access", "move", "search", "change", "full"}
