"""Controls of the Mac itself: sound, music, brightness, dark mode, lock, screenshots. A fixed list, so nothing else can get in."""

from __future__ import annotations

import re
import time

NAMES = {
    "volume up": "Turn the volume up", "volume down": "Turn the volume down", "mute": "Mute the sound", "unmute": "Unmute the sound",
    "brightness up": "Make the screen brighter", "brightness down": "Make the screen dimmer",
    "dark on": "Switch to dark mode", "dark off": "Switch to light mode", "play": "Play or pause", "next": "Next track",
    "previous": "Previous track", "lock": "Lock the screen", "screenshot": "Take a screenshot",
    "screenshot area": "Take a screenshot of an area", "display off": "Turn the display off", "sleep": "Put the Mac to sleep",
    "wifi on": "Turn Wi-Fi on", "wifi off": "Turn Wi-Fi off", "restart": "Restart the Mac", "shut down": "Shut the Mac down",
    "log out": "Log out of the Mac", "record on": "Start recording the screen", "record off": "Stop the recording",
}
FOLDERS = {"downloads": "Downloads", "desktop": "Desktop", "documents": "Documents", "pictures": "Pictures", "movies": "Movies",
           "home": "", "trash": ".Trash"}
# Pages of System Settings, and what people call them.
PAGES = {
    "bluetooth": "com.apple.BluetoothSettings", "wifi": "com.apple.wifi-settings-extension", "sound": "com.apple.Sound-Settings.extension",
    "display": "com.apple.Displays-Settings.extension", "battery": "com.apple.Battery-Settings.extension",
    "keyboard": "com.apple.Keyboard-Settings.extension", "trackpad": "com.apple.Trackpad-Settings.extension",
    "notifications": "com.apple.Notifications-Settings.extension", "focus": "com.apple.Focus-Settings.extension",
    "wallpaper": "com.apple.Wallpaper-Settings.extension", "privacy": "com.apple.settings.PrivacySecurity.extension",
    "storage": "com.apple.settings.Storage", "software update": "com.apple.Software-Update-Settings.extension",
    "network": "com.apple.Network-Settings.extension", "accounts": "com.apple.systempreferences.AppleIDSettings",
}
SERIOUS = {"restart", "shut down", "log out"}
_VOLUME = re.compile(r"volume (\d{1,3})")
_THE = r"(?:the |my |mac |this mac'?s? )*"

_NAMED = {"photos folder": "pictures", "photo": "pictures", "bin": "trash", "wi-fi": "wifi", "displays": "display", "notification": "notifications",
          "do not disturb": "focus", "background": "wallpaper", "security": "privacy", "updates": "software update", "audio": "sound"}
_PAGE = "|".join([*PAGES, "wi-fi", "displays", "notification", "do not disturb", "background", "security", "updates", "audio"])
_UNITS = {"s": 1, "m": 60, "h": 3600, "g": 3600}

SAID = [(re.compile(p), e) for p, e in [
    (r"(?:no,? )?(?:i mean,? )?(?:start |please |begin |can you |could you )*(?:screen record(?:ing)?|recording|record (?:the |my |this |whole |entire |full |complete )*screen)(?: recording)?(?: (?:whole|entire|full) screen)?"
     r"(?: (?:without|by yourself|yourself|automatically|now).{0,30})?|(?:screen )?record(?:ing)? (?:karo|kar do|shuru karo|chalu karo|start karo)", "record on"),
    (r"(?:stop|end|finish)(?: the)? (?:screen )?record(?:ing)?|recording (?:band karo|stop karo|rok do)", "record off"),
    (rf"(?:turn |set |put )?{_THE}(?:volume|sound)(?: level)?(?: up)? (?:to |at )?(\d{{1,3}})(?: ?%| percent)?", "volume {0}"),
    (r"(?:full|max|maximum) volume|(?:turn )?(?:the )?volume (?:to )?(?:full|max|maximum)", "volume 100"),
    (rf"(?:turn |put )?(?:up {_THE}(?:volume|sound|music)|{_THE}(?:volume|sound|music) up)|(?:increase|raise) {_THE}(?:volume|sound)|"
     r"(?:make it |a (?:bit|little) )?louder", "volume up"),
    (rf"(?:turn |put )?(?:down {_THE}(?:volume|sound|music)|{_THE}(?:volume|sound|music) down)|"
     rf"(?:decrease|lower|reduce) {_THE}(?:volume|sound)|(?:make it |a (?:bit|little) )?(?:quieter|softer)", "volume down"),
    (rf"mute(?: {_THE}(?:sound|volume|audio|mac|it))?|(?:turn )?(?:the )?sound off|turn off (?:the )?(?:sound|volume)", "mute"),
    (rf"unmute(?: {_THE}(?:sound|volume|audio|mac|it))?|(?:turn )?(?:the )?sound on|turn on (?:the )?(?:sound|volume)", "unmute"),
    (rf"(?:turn )?(?:up {_THE}brightness|{_THE}brightness up)|increase {_THE}brightness|(?:make )?(?:the |my )?(?:screen )?brighter", "brightness up"),
    (rf"(?:turn )?(?:down {_THE}brightness|{_THE}brightness down)|(?:decrease|lower|reduce) {_THE}brightness|dim (?:the |my )?screen|"
     r"(?:make )?(?:the |my )?(?:screen )?(?:dimmer|darker)", "brightness down"),
    (r"(?:turn on|enable|switch to|use|go) dark mode|dark mode(?: on)?", "dark on"),
    (r"(?:turn off|disable) dark mode|dark mode off|(?:turn on|enable|switch to|use|go) light mode|light mode(?: on)?", "dark off"),
    (r"(?:play|pause|resume|stop)(?: the| my)? (?:music|song|songs|track|video|playback)|play ?(?:/|or) ?pause", "play"),
    (r"(?:play )?(?:the )?next (?:song|track)|skip(?: this)?(?: song| track)?", "next"),
    (r"(?:play )?(?:the )?(?:previous|last) (?:song|track)", "previous"),
    (r"lock(?: the| my)? (?:screen|mac|computer|laptop)", "lock"),
    (r"(?:take |grab |capture )?(?:a )?(?:full )?(?:screenshot|screen shot|screen capture)(?: of (?:the |my )?(?:whole |entire )?screen)?", "screenshot"),
    (r"(?:take |grab |capture )?(?:a )?(?:screenshot|screen shot) of (?:an |a |this |the )?(?:area|part|selection|region)(?: of the screen)?", "screenshot area"),
    (r"(?:turn off|switch off|sleep) (?:the |my )?(?:display|screen|monitor)|(?:turn )?(?:the |my )?(?:display|screen) off", "display off"),
    (r"(?:open |show |show me |go to )?(?:the |my )*(downloads|desktop|documents|pictures|movies|home|trash|bin)(?: folder| directory)", "folder {0}"),
    (r"(?:open|show|show me|go to) (?:the |my )*(downloads|desktop|documents|pictures|movies|trash|bin)", "folder {0}"),
    (rf"(?:open |show |go to )?(?:the |my )*({_PAGE}) (?:settings|preferences|page|options)|(?:open )?settings (?:for|of) (?:the )?({_PAGE})", "settings {0}"),
    (r"(?:turn|switch) (on|off) (?:the |my )?(?:wifi|wi-fi)|(?:turn |switch )?(?:the |my )?(?:wifi|wi-fi) (on|off)", "wifi {0}"),
    (r"(?:turn|switch) (?:on|off) (?:the |my )?(bluetooth)|(?:connect|disconnect) (?:my |the )?(bluetooth|headphones|airpods|earbuds)(?: .+)?", "settings bluetooth"),
    (r"(?:put (?:the |my )?(?:mac|computer|laptop) to sleep|sleep(?: (?:the |my )?(?:mac|computer|laptop))?)", "sleep"),
    (r"(?:restart|reboot)(?: (?:the |my )?(?:mac|computer|laptop|system))?", "restart"),
    (r"(?:shut ?down|power off|turn off|switch off) (?:the |my )?(?:mac|computer|laptop|system)|shut ?down", "shut down"),
    (r"(?:log ?out|sign out) (?:of |from )?(?:the |my )?(?:mac|computer|laptop)", "log out"),
]]
_TIMER = re.compile(r"(?:set |start |put )?(?:a |an )?(?:(?:timer|alarm) (?:for|of) )?(\d{1,3}|a|an|one|two|five|ten|fifteen|twenty|thirty|half an?) ?-?(s|m|h)(?:ec|econd|in|inute|our|r)?s?(?: (?:timer|alarm))?", re.I)
_ALARM = re.compile(r"(?:set |put )?(?:an? )?(?:alarm|timer) (?:for|at) (\d{1,2})(?:[:.](\d\d))? ?(am|pm|a\.m\.|p\.m\.|o'?clock)?(?: (?:today|tomorrow(?: morning)?|in the morning|tonight))?|"
                    r"wake me(?: up)? at (\d{1,2})(?:[:.](\d\d))? ?(am|pm)?(?: tomorrow)?", re.I)
_COUNT = {"a": 1, "an": 1, "one": 1, "two": 2, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "half a": 0.5, "half an": 0.5}


def parse(said: str) -> str | None:
    said = said.lower().strip(" .!?")
    for pattern, command in SAID:
        if m := pattern.fullmatch(said):
            value = next((g for g in m.groups() if g), "")
            return check(command.format(_NAMED.get(value, value)))
    return _later(said)


def _later(said: str) -> str | None:
    if re.search(r"timer|alarm|wake me", said) and (m := _TIMER.fullmatch(said)):
        count = _COUNT.get(m[1]) or int(m[1])
        return check(f"timer {int(count * _UNITS[m[2].lower()])}")
    if m := _ALARM.fullmatch(said):
        hour, minute, half = int(m[1] or m[4]), int(m[2] or m[5] or 0), (m[3] or m[6] or "").replace(".", "")
        if hour > 23 or minute > 59:
            return None
        now = time.localtime()
        choices = [hour % 12 + 12] if half == "pm" else [hour % 12] if half == "am" else [hour] if hour > 12 else [hour % 12, hour % 12 + 12]
        waits = [((h * 60 + minute) - (now.tm_hour * 60 + now.tm_min)) % 1440 * 60 - now.tm_sec for h in choices]
        if "tomorrow" in said:  # its time today must be over, or a timer would ring a day early
            waits = [w for h, w in zip(choices, waits, strict=True) if h * 60 + minute <= now.tm_hour * 60 + now.tm_min]
        return check(f"timer {min(w if w > 0 else w + 86400 for w in waits)}") if waits else None
    return None


def check(command: str) -> str | None:
    """The command as we write it, or None if it is not one of ours."""
    command = " ".join(command.lower().split())
    if m := _VOLUME.fullmatch(command):
        return command if int(m[1]) <= 100 else None
    if m := re.fullmatch(r"timer (\d{1,5})", command):
        return command if 1 <= int(m[1]) <= 86400 else None
    kind, _, value = command.partition(" ")
    if kind == "folder" and value in FOLDERS or kind == "settings" and value in PAGES:
        return command
    return command if command in NAMES else None


def describe(command: str) -> str:
    if command in NAMES:
        return NAMES[command]
    kind, _, value = command.partition(" ")
    if kind == "timer":
        end = time.localtime(time.time() + int(value))
        return f"Set a timer for {time.strftime('%I:%M %p', end).lstrip('0')}"
    if kind == "folder":
        return f"Open the {value} folder"
    return f"Open {value} settings" if kind == "settings" else f"Set the volume to {value} percent"
