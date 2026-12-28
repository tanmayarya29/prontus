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
from AppKit import NSAppearance, NSApplication, NSColor, NSScreen, NSWindow  # noqa: E402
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
    desk._ram = lambda: 16.0


def sharp_screen():
    """A second, pretend screen with two pixels to a point, because the runner's own has one. Returns it, or None if macOS will not."""
    try:
        import objc

        kind = {n: objc.lookUpClass(f"CGVirtualDisplay{n}") for n in ("", "Descriptor", "Settings", "Mode")}
        about = kind["Descriptor"].alloc().init()
        about.setName_("Studio")
        about.setMaxPixelsWide_(2880)
        about.setMaxPixelsHigh_(1800)
        about.setSizeInMillimeters_((330, 206))
        about.setVendorID_(0x1234)
        about.setProductID_(0x5678)
        about.setSerialNum_(1)
        screen = kind[""].alloc().initWithDescriptor_(about)
        ways = kind["Settings"].alloc().init()
        ways.setHiDPI_(1)
        ways.setModes_([kind["Mode"].alloc().initWithWidth_height_refreshRate_(1440, 900, 60.0)])
        if not screen.applySettings_(ways):
            return None
        time.sleep(2)
        _, plan = Quartz.CGBeginDisplayConfiguration(None)
        Quartz.CGConfigureDisplayOrigin(plan, screen.displayID(), 0, 0)
        Quartz.CGConfigureDisplayOrigin(plan, Quartz.CGMainDisplayID(), 1440, 0)
        print("sharp screen", Quartz.CGCompleteDisplayConfiguration(plan, 1), flush=True)
        time.sleep(3)
        return screen
    except Exception as e:
        print(f"no sharp screen: {type(e).__name__}: {e}", flush=True)
        return None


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
    studio: Studio = _main(lambda: Studio(bar))
    print("screens", [(f.size.width, f.size.height, s.backingScaleFactor()) for s in NSScreen.screens() for f in [s.frame()]], flush=True)
    kept = list(engine.history.rows)
    space = NSScreen.screens()[0].frame().size
    left, low = (space.width - 600) / 2, 260.0

    # the wide bar with its cards
    _main(lambda: bar.show(keyboard=False))
    _main(lambda: bar.panel.setHasShadow_(False))
    _main(lambda: bar.panel.setFrameOrigin_((left, low)))
    _main(bar._mood)
    stage = (left - 60, space.height - low - 420, 720, 480)
    time.sleep(1.2)
    studio.take("bar", bar.panel)

    def fill(text: str) -> None:
        bar.field.setStringValue_(text)
        if editor := bar.field.currentEditor():
            editor.setSelectedRange_((len(text), 0))  # the cursor at the end, as after typing

    def write(text: str, scene: str) -> None:
        for n in range(3, len(text) + 3, 3):
            _main(lambda n=n: fill(text[:n]))
            time.sleep(0.05)
            studio.region(f"frames/{scene}-{n:02d}", *stage)

    write("compare these shoes in a table", "plan")
    parts = ["Open the shop's page", "Read the prices of three shoes", "Put them in a table"]
    _main(lambda: bar._mood("working"))
    for at in range(len(parts) + 1):
        _main(lambda at=at: bar._card(cards.plan(parts, at), None))
        time.sleep(3 if at == 0 else 0.6)
        studio.region(f"frames/plan-{40 + at}", *stage)
        if at == 1:
            _main(lambda: bar._mood("thinking"))
            time.sleep(0.5)
            studio.take("card-plan", bar.panel, bar._pane.panel)
            _main(lambda: bar._mood("working"))
    _main(lambda: bar._mood("done"))
    table = cards.clean({"kind": "table", "title": "Running shoes", "sub": "From the page in front", "head": ["Shoe", "Price", "In stock"],
                         "rows": [["Blue runner", "Rs 2,499", "Yes"], ["Red runner", "Rs 1,899", "Yes"], ["Black sandal", "Rs 799", "No"]]})
    _main(lambda: bar._card(table, None))
    time.sleep(1)
    studio.region("frames/plan-50", *stage)
    time.sleep(1.6)
    studio.take("card-table", bar.panel, bar._pane.panel)
    day = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    events = [(day + timedelta(minutes=a), day + timedelta(minutes=a + b), what, False) for a, b, what in (
        (0, 30, "Team stand-up"), (180, 60, "Lunch with Priya"), (300, 45, "Design review"), (510, 60, "Badminton"))]
    _main(lambda: fill("aaj ka plan kya hai"))
    _main(lambda: bar._card(cards.agenda(events, 0, day - timedelta(hours=1)), None))
    time.sleep(1.5)
    studio.take("card-day", bar.panel, bar._pane.panel)
    _main(bar._pane.hide)

    # a step that needs a yes: the real gate stops it, and the real card asks
    engine.backend.front = engine.backend._apps["Shop"]
    write("click Buy now", "ask")
    _main(lambda: bar.ask("click Buy now"))
    time.sleep(1.6)
    studio.region("frames/ask-50", *stage)
    studio.take("question", bar.panel, bar.card)
    _main(lambda: bar.settle(False))
    time.sleep(2.5)
    _main(lambda: bar._reply(""))

    # the small icon: what it hears, what it does, and that it is done
    engine.backend.front = engine.backend._apps["Editor"]
    _main(lambda: bar.resize("mini"))
    _main(lambda: bar.orb.setFrameOrigin_((space.width / 2 + 90, space.height / 2 - 30)))
    still = (space.width / 2 - 240, space.height / 2 - 160, 480, 320)
    _main(lambda: bar._mood("listening"))
    time.sleep(0.6)
    studio.region("frames/voice-00", *still)
    words = ["youtube", "pe", "lofi", "chalao"]
    for n in range(1, len(words) + 1):
        _main(lambda n=n: bar._show_heard(" ".join(words[:n])))
        time.sleep(0.35)
        studio.region(f"frames/voice-{n:02d}", *still)
    _main(lambda: bar.ask("youtube pe lofi chalao"))
    for n in range(12):
        time.sleep(0.05)
        studio.region(f"frames/voice-{10 + n}", *still)
        if n == 6:
            studio.take("icon", bar.orb, bar.caption.panel)
    time.sleep(1)
    _main(bar.caption.hide)
    _main(lambda: bar.orb.orderOut_(None))

    # the window
    engine.history.rows = kept
    _main(lambda: bar.open_window("home"))
    for _ in range(80):
        if bar._window._ready:
            break
        time.sleep(0.1)
    win = bar._window._win
    _main(lambda: win.setFrameOrigin_(((space.width - 940) / 2, (space.height - 660) / 2)))
    for theme in ("light", "dark"):
        _main(lambda theme=theme: studio.light(theme))
        _main(lambda: win.makeKeyAndOrderFront_(None))
        for page in ("home", "history", "models") if theme == "light" else ("home",):
            _main(lambda page=page: bar._window.tell({"open": page}))
            time.sleep(1.5)
            studio.take(f"window-{page}" + ("-dark" if theme == "dark" else ""), win, room=40)
    print("done", flush=True)
    os._exit(0)


def main() -> None:
    set_up_mac()
    screen = sharp_screen()  # it is there for as long as we hold on to it
    (OUT / "frames").mkdir(parents=True, exist_ok=True)
    cfg = config.Config(home=HOME, offline=True, model=MODEL, tray="mini", watch=False)
    engine = Engine(exam.world(), skills=Skills(), history=History(HOME / "history.jsonl"), memory=Memory(HOME / "memory.md"), machine=exam.MACHINE,
                    me=Me(name="Asha Rao", about="Designer in Pune. I mostly use Chrome, Slack and Figma.", wants="Keep answers short", sign="Thanks, Asha"))
    now = int(time.time())
    for text in ASKED:
        engine.run(text)
    for n, row in enumerate(reversed(engine.history.rows)):
        row["at"] = now - 60 * (2 + n * 7 + n * n)  # as if they had been asked over the last hours
    bar = Bar(engine, cfg)

    def go() -> None:
        try:
            shoot(bar, engine)
        except BaseException as e:
            print(f"FAILED {type(e).__name__}: {e}", flush=True)
            os._exit(1)

    threading.Thread(target=go, daemon=True).start()
    AppHelper.callLater(280, os._exit, 1)
    AppHelper.runEventLoop(installInterrupt=True)
    del screen


if __name__ == "__main__":
    sys.exit(main())
