"""Opens the real bar, small icon, question card and main window on a real Mac, and checks that they survive. Run by CI, not pytest.

It needs no permission, because nothing outside its own windows is touched. A crash in AppKit or WebKit ends this program, which is
exactly what it is here to catch."""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["PRONTUS_HOME"] = tempfile.mkdtemp()

from PyObjCTools import AppHelper  # noqa: E402

from prontus import config, exam  # noqa: E402
from prontus.bar import Bar  # noqa: E402
from prontus.engine import Engine  # noqa: E402
from prontus.skills import Skills  # noqa: E402

done: list[str] = []


def step(name: str, action) -> None:
    box = threading.Event()

    def go() -> None:
        try:
            action()
            done.append(name)
        except Exception as e:
            print(f"FAILED {name}: {type(e).__name__}: {e}", flush=True)
            os._exit(1)
        box.set()

    AppHelper.callAfter(go)
    if not box.wait(20):
        print(f"FAILED {name}: no answer", flush=True)
        os._exit(1)
    time.sleep(0.6)
    print(f"ok {name}", flush=True)


def main() -> None:
    bar = Bar(Engine(exam.world(), skills=Skills()), config.Config(home=Path(os.environ["PRONTUS_HOME"]), offline=True))
    answers: list[str] = []

    def drive() -> None:
        time.sleep(1.5)
        for mood in ("listening", "thinking", "working", "asking", "done", "stopped", "idle"):
            step(f"mood {mood}", lambda mood=mood: bar._mood(mood))
        step("small icon", lambda: bar.resize("mini"))
        step("wide bar", bar.show)
        step("reply", lambda: bar._reply("A reply with several words in it, and a second line.\nनमस्ते", True))
        step("request", lambda: bar.ask("open notes and type hello"))
        time.sleep(2)
        assert "type hello" in bar.engine.backend.log, bar.engine.backend.log
        step("window", lambda: bar.open_window("home"))
        time.sleep(5)
        if not bar._window._ready:
            print("FAILED window: its page never answered", flush=True)
            os._exit(1)
        for page in ("history", "teach", "apps", "models", "settings", "setup"):
            step(f"page {page}", lambda page=page: bar._window.tell({"open": page}))
        web = bar._window._web

        def read() -> None:
            web.evaluateJavaScript_completionHandler_("document.getElementById('page').innerText", lambda text, error: answers.append(str(text)))

        step("read the page", read)
        time.sleep(1)
        if not answers or "Control your Mac" not in answers[0]:
            print(f"FAILED page: {answers}", flush=True)
            os._exit(1)
        bar.engine.me.about = "Designer in Pune"
        step("page teach again", lambda: bar._window.tell({"open": "teach"}))
        time.sleep(2)
        boxes: list[str] = []

        def filled() -> None:
            js = "[...document.querySelectorAll('textarea')].map(t => t.value).join('|')"
            web.evaluateJavaScript_completionHandler_(js, lambda text, error: boxes.append(str(text)))

        step("read the saved text back", filled)
        time.sleep(1)
        if not boxes or "Designer in Pune" not in boxes[0]:
            print(f"FAILED saved text is not shown: {boxes}", flush=True)
            os._exit(1)
        from prontus import portrait

        report = portrait.tour(bar, Path("pictures"))
        print(report, flush=True)
        if not all(v is True for v in report.values()):
            os._exit(1)
        print(f"All {len(done)} steps passed", flush=True)
        os._exit(0)

    threading.Thread(target=drive, daemon=True).start()
    AppHelper.runEventLoop(installInterrupt=True)


if __name__ == "__main__":
    sys.exit(main())
