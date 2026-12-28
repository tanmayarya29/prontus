"""Takes the pictures for the website and the README, of the real app on a real Mac: python tests/shots.py [folder]

Everything on them is Prontus itself, on a plain backdrop. The Mac behind it is the pretend one from exam.py, the requests really run
through the engine, and every name, date and amount is made up. Run by .github/workflows/shots.yml, not by pytest."""

import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

os.environ["PRONTUS_HOME"] = tempfile.mkdtemp()

import Quartz  # noqa: E402
from AppKit import NSApplication, NSAppearance, NSColor, NSMakeRect, NSScreen, NSWindow  # noqa: E402
from PyObjCTools import AppHelper  # noqa: E402

from prontus import bar as bar_module  # noqa: E402
from prontus import cards, config, desk, exam, models  # noqa: E402
from prontus.bar import Bar  # noqa: E402
from prontus.engine import Engine  # noqa: E402
from prontus.history import History  # noqa: E402
from prontus.memory import Memory  # noqa: E402
from prontus.personal import Me  # noqa: E402
from prontus.portrait import _main  # noqa: E402
from prontus.skills import Skills  # noqa: E402

HOME = Path(os.environ["PRONTUS_HOME"])
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/shots")
MODEL = "qwen3.5:4b-mlx"
ASKED = ["remember that my manager is Priya Shah", "when I say good night, turn on dark mode and mute", "chrome mat kholo", "neeche scroll karo",
         "open Slack and Calendar", "what is 18% of 2400", "notes kholo aur doodh lana hai likho", "awaaz kam karo", "youtube pe lofi chalao",
         "open Notes and type buy milk and bread"]
BACKDROP = {"light": (0.863, 0.925, 0.918), "dark": (0.043, 0.098, 0.098)}


def set_up_mac() -> None:
    """The runner has no permissions and no Ollama. Show the app as it looks once both are there."""
    desk._permissions = lambda ask="": (True, True)
    bar_module.trusted = lambda prompt=False: True
    bar_module.free_disk = lambda: 200.0
    models.installed = lambda *a, **k: {MODEL}


def sharpest() -> None:
    """Two pixels to a point, if this screen can."""
    screen = Quartz.CGMainDisplayID()
    modes = Quartz.CGDisplayCopyAllDisplayModes(screen, {Quartz.kCGDisplayShowDuplicateLowResolutionModes: True}) or []
    fine = [m for m in modes if Quartz.CGDisplayModeGetPixelWidth(m) == 2 * Quartz.CGDisplayModeGetWidth(m) and Quartz.CGDisplayModeGetWidth(m) >= 1024]
    print("modes", sorted({(Quartz.CGDisplayModeGetWidth(m), Quartz.CGDisplayModeGetHeight(m), Quartz.CGDisplayModeGetPixelWidth(m)) for m in modes}), flush=True)
    if fine:
        best = min(fine, key=lambda m: abs(Quartz.CGDisplayModeGetWidth(m) - 1440))
        print("set", Quartz.CGDisplaySetDisplayMode(screen, best, None), flush=True)
        time.sleep(3)


class Studio:
    def __init__(self, bar: Bar):
        self.bar = bar
        frame = NSScreen.screens()[0].frame()
        self.high = float(frame.size.height)
        self.cloth = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(frame, 0, 2, False)
        self.cloth.setReleasedWhenClosed_(False)
        self.cloth.setCollectionBehavior_(1 << 0 | 1 << 4)
        self.light("light")

    def light(self, theme: str) -> None:
        name = "NSAppearanceNameDarkAqua" if theme == "dark" else "NSAppearanceNameAqua"
        NSApplication.sharedApplication().setAppearance_(NSAppearance.appearanceNamed_(name))
        self.cloth.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(*BACKDROP[theme], 1))
        self.cloth.orderFrontRegardless()

    def take(self, name: str, *windows, room: float = 28) -> None:
        """The part of the screen where these windows are, with some backdrop around them."""
        boxes = [w.frame() for w in windows]
        left, low = min(b.origin.x for b in boxes) - room, min(b.origin.y for b in boxes) - room
        right, top = max(b.origin.x + b.size.width for b in boxes) + room, max(b.origin.y + b.size.height for b in boxes) + room
        self.region(name, left, self.high - top, right - left, top - low)

    def region(self, name: str, x: float, y: float, wide: float, high: float) -> None:
        done = subprocess.run(["/usr/sbin/screencapture", "-x", "-t", "png", f"-R{x:.0f},{y:.0f},{wide:.0f},{high:.0f}", str(OUT / f"{name}.png")],
                              capture_output=True, text=True, check=False)
        print("shot", name, done.returncode, done.stderr.strip(), flush=True)


def shoot(bar: Bar, engine: Engine) -> None:
    time.sleep(2)
    OUT.mkdir(parents=True, exist_ok=True)
    studio: Studio = _main(lambda: Studio(bar))
    now = int(time.time())
    for text in ASKED:
        engine.run(text)
    for n, row in enumerate(reversed(engine.history.rows)):
        row["at"] = now - 60 * (2 + n * 7 + n * n)  # as if they had been asked over the last hours

    # the bar, from a request to the answer
    middle = NSScreen.mainScreen().visibleFrame()
    _main(lambda: bar.show(keyboard=False))
    _main(lambda: bar.panel.setFrameOrigin_((middle.origin.x + (middle.size.width - bar.panel.frame().size.width) / 2, middle.origin.y + 160)))
    time.sleep(1)
    studio.take("bar", bar.panel)
    say = "open Notes and type buy milk and bread"
    for n in range(4, len(say) + 4, 4):
        _main(lambda n=n: bar.field.setStringValue_(say[:n]))
        time.sleep(0.15)
        studio.take(f"frames/a{n:02d}", bar.panel)
    studio.take("bar-request", bar.panel)
    _main(lambda: bar.ask(say))
    for n in range(8):
        time.sleep(0.12)
        studio.take(f"frames/b{n}", bar.panel)
    studio.take("bar-done", bar.panel)
    _main(lambda: bar.field.setStringValue_(""))

    # a step that needs a yes: the real gate stops, and the real card asks
    engine.run("open Mail")
    _main(lambda: bar.field.setStringValue_("click Delete"))
    _main(lambda: bar.ask("click Delete"))
    time.sleep(1.5)
    studio.take("question", bar.panel, bar.card)
    _main(lambda: bar.settle(False))
    time.sleep(2.5)
    _main(lambda: bar._reply(""))
    _main(lambda: bar.field.setStringValue_(""))

    day = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    events = [(day + timedelta(minutes=a), day + timedelta(minutes=a + b), what, False) for a, b, what in (
        (0, 30, "Team stand-up"), (180, 60, "Lunch with Priya"), (300, 45, "Design review"), (510, 60, "Badminton"))]
    for name, card in (
            ("card-plan", cards.plan(["Open the shop's page", "Read the prices of three shoes", "Put them in a table", "Save the table in Notes"], 2)),
            ("card-day", cards.agenda(events, 0, day - timedelta(hours=1))),
            ("card-table", cards.clean({"kind": "table", "title": "Running shoes", "sub": "From the page in front", "head": ["Shoe", "Price", "In stock"],
                                        "rows": [["Blue runner", "Rs 2,499", "Yes"], ["Red runner", "Rs 1,899", "Yes"], ["Black sandal", "Rs 799", "No"]]}))):
        _main(lambda card=card: bar._card(card, None))
        time.sleep(2)
        studio.take(name, bar.panel, bar._pane.panel)
    _main(bar._pane.hide)

    # the small icon, with what it heard and what it does
    _main(lambda: bar.resize("mini"))
    _main(lambda: bar.orb.setFrameOrigin_((middle.origin.x + middle.size.width - 320, middle.origin.y + 160)))
    _main(lambda: bar._mood("working"))
    _main(lambda: bar.caption.heard("youtube pe lofi chalao", bar.orb.frame()))
    _main(lambda: bar.caption.doing("Go to YouTube", bar.orb.frame()))
    time.sleep(0.5)
    studio.take("icon", bar.orb, bar.caption.panel)
    _main(bar.caption.hide)
    _main(bar._mood)
    _main(lambda: bar.orb.orderOut_(None))

    # the window
    _main(lambda: bar.open_window("home"))
    for _ in range(80):
        if bar._window._ready:
            break
        time.sleep(0.1)
    win = bar._window._win
    for theme in ("light", "dark"):
        _main(lambda theme=theme: studio.light(theme))
        _main(lambda: win.makeKeyAndOrderFront_(None))
        for page in ("home", "history", "teach", "apps", "models", "settings", "guide"):
            _main(lambda page=page: bar._window.tell({"open": page}))
            time.sleep(1.5)
            studio.take(f"window-{page}" + ("-dark" if theme == "dark" else ""), win, room=40)
    print("done", flush=True)
    os._exit(0)


def main() -> None:
    set_up_mac()
    sharpest()
    (OUT / "frames").mkdir(parents=True, exist_ok=True)
    cfg = config.Config(home=HOME, offline=True, model=MODEL, tray="wide", watch=False)
    engine = Engine(exam.world(), skills=Skills(), history=History(HOME / "history.jsonl"), memory=Memory(HOME / "memory.md"), machine=exam.MACHINE,
                    me=Me(name="Asha Rao", about="Designer in Pune. I mostly use Chrome, Slack and Figma.", wants="Keep answers short", sign="Thanks, Asha"))
    bar = Bar(engine, cfg)

    def go() -> None:
        try:
            shoot(bar, engine)
        except BaseException as e:
            print(f"FAILED {type(e).__name__}: {e}", flush=True)
            os._exit(1)

    threading.Thread(target=go, daemon=True).start()
    AppHelper.callLater(200, os._exit, 1)
    AppHelper.runEventLoop(installInterrupt=True)


if __name__ == "__main__":
    sys.exit(main())
