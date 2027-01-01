"""Drives a real window on a real Windows or Linux desktop, and opens the bar and the main window. CI runs it.

    uv run --extra desktop python tests/real_pc.py
"""

import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent / "pc_target"
WORK = Path(tempfile.mkdtemp())
os.environ.setdefault("PRONTUS_HOME", str(WORK / "home"))

from prontus import backends, control  # noqa: E402
from prontus.config import Config  # noqa: E402
from prontus.engine import Engine  # noqa: E402


def check(good: bool, what: str) -> None:
    print(f"{'ok  ' if good else 'FAIL'} {what}", flush=True)
    if not good:
        raise SystemExit(1)


def wait(for_what, seconds: float = 30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if got := for_what():
                return got
        except Exception as e:  # not there yet
            last = e
        time.sleep(0.25)
    print(f"gave up: {locals().get('last', '')}")
    return None


def the_window(backend, out: Path) -> None:
    if sys.platform == "win32":
        # A program of its own: anything PowerShell hosts counts as a terminal, where typing is asked about.
        program = WORK / "target.exe"
        script = f"Add-Type -Path '{HERE / 'target.cs'}' -ReferencedAssemblies System.Windows.Forms,System.Drawing " \
                 f"-OutputAssembly '{program}' -OutputType WindowsApplication"
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, timeout=120)
        command = [str(program), str(out)]
    else:
        command = ["/usr/bin/python3", str(HERE / "target.py"), str(out)]
    target = subprocess.Popen(command)
    try:
        seen = wait(lambda: (s := backend.snapshot()).title == "Prontus Test" and len(s.elements) >= 3 and s, 60)
        if not seen:
            now = backend.snapshot()
            print(f"front: {now.app!r} {now.title!r} {[(e.role, e.label) for e in now.elements][:20]}")
        check(bool(seen), "reads the window in front")
        print("     " + ", ".join(f"{e.role} {e.label!r}" for e in seen.elements))
        roles = {(e.role, e.label): e for e in seen.elements}
        check(("button", "Save") in roles, "finds the button by name")
        check(any(e.role == "field" and e.secure for e in seen.elements), "knows which box is a password")
        times = []
        for _ in range(5):
            start = time.perf_counter()
            backend.glance()
            times.append((time.perf_counter() - start) * 1000)
        print(f"     looking at the focus: {sorted(times)[2]:.0f} ms (median of 5, this machine)")

        engine = Engine(backend, confirm=lambda *a: False)
        for said in ("click Name", "type hello from prontus", "click Save"):
            result = engine.run(said)
            check(result.ok, f"{said!r}: {result.message or 'done'} [{result.tier}]")
        check(bool(wait(lambda: out.exists() and out.read_text(encoding="utf-8-sig") == "hello from prontus", 10)),
              "the app received exactly what was typed and clicked")

        secret = next(e for e in backend.snapshot().elements if e.secure)
        engine.run("click Password")
        if not (backend.glance().focused or secret).secure:
            backend.perform(__import__("prontus.types").types.Step("click", label=secret.label), secret)
        refused = engine.run("type hunter2")
        check(not refused.ok, f"will not type a password: {refused.message}")

        try:
            picture = backend.screenshot()[0]
            check(picture[:2] == b"\xff\xd8", f"takes a picture of the window ({len(picture) // 1024} kB)")
        except Exception as e:
            check(False, f"picture: {e}")
    finally:
        target.kill()


def opening(backend) -> None:
    from prontus.types import Step

    windows = sys.platform == "win32"
    editor, other = ("Notepad", "Character Map") if windows else ("Mousepad", "Calculator")
    engine = Engine(backend, confirm=lambda *a: False)
    result = engine.run(f"open {editor} and type hello from prontus")
    check(result.ok, f"opens {editor} and types in it: {result.message or 'done'}")
    backend.perform(Step("type", text=" and pasted", keys="paste"), None)
    typed = lambda: any("hello from prontus and pasted" in e.value for e in backend.snapshot().elements)  # noqa: E731
    check(bool(wait(typed, 10)), "pasting adds to what was typed")
    result = engine.run(f"open {other}")
    now = backend.glance()
    check(result.ok, f"knows {other!r} has arrived, as {now.app!r}: {result.message or 'done'}")
    backend.perform(Step("system", text="folder downloads"), None)
    arrived = wait(lambda: backend.glance().app == "File Explorer", 20)
    check(bool(arrived), "opens a folder in the file manager" if arrived else f"opens a folder: in front is {backend.glance().app!r}")


def taking_over(backend) -> None:
    from prontus.pc import hotkeys

    stopped = threading.Event()
    takeover = hotkeys.Takeover(running=lambda: True, on_stop=stopped.set, keys={}, pause_on_mouse=False)
    check(hotkeys.watch(takeover, backend), "starts listening")
    time.sleep(2)  # the hook is set, and our own last input is past
    for _ in range(2):
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.keybd_event(0x1B, 0, 0, 0)  # unmarked, so it counts as the owner's
            ctypes.windll.user32.keybd_event(0x1B, 0, 2, 0)
        else:
            from Xlib import XK, X, display
            from Xlib.ext import xtest

            owner = display.Display()
            code = owner.keysym_to_keycode(XK.XK_Escape)
            xtest.fake_input(owner, X.KeyPress, code)
            xtest.fake_input(owner, X.KeyRelease, code)
            owner.sync()
        time.sleep(0.2)
    check(stopped.wait(5), "Esc twice stops")


def another_question(backend) -> None:
    """A question from a second Prontus: it must be refused, and count as no when nobody answers."""
    code = "from prontus.pc import dialog; dialog.SECONDS = 12; print(dialog.ask('Delete everything?'))"
    asking = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)

    def refused() -> bool:
        try:
            backend.glance()
        except Exception as e:
            return "only you" in str(e)
        return False

    check(bool(wait(refused, 10)), "will not read or press another Prontus's question")
    check(asking.communicate(timeout=30)[0].strip() == "False", "an unanswered question is a no")


def the_app() -> None:
    from prontus.pc import hotkeys, pages
    from prontus.pc.runner import Runner
    from prontus.pc.ui import UI

    backend = backends.make()
    runner = Runner(Engine(backend), Config(), lambda *a: False)
    ui = UI(runner, "Prontus")
    check(hotkeys.watch(hotkeys.Takeover(running=lambda: False, on_stop=lambda: None, keys={}), backend), "listens for Esc Esc")
    server = control.serve(WORK / "home", runner.handle)
    failed = []

    def drive() -> None:
        try:
            check(bool(wait(lambda: ui._bar.evaluate_js is not None and ui._bar.events.loaded.is_set(), 60)), "the bar loads")
            ui._bar.run_js(pages.as_script({"status": "Checking"}))
            check(control.call(WORK / "home", {"do": "status"}, 10)["ok"], "`prontus` can reach the running app")
            ui.open_window()
            check(bool(wait(lambda: ui._ready, 60)), "the main window loads and talks back")
        except BaseException as e:
            failed.append(e)
        finally:
            server.close()
            for window in (ui._window, ui._bar):
                if window is not None:
                    window.destroy()

    threading.Timer(150, lambda: os._exit(3)).start()  # a window that never closes must not hang the job
    ui.run(drive)
    check(not failed, f"the app ran {failed[0] if failed else ''}")


if __name__ == "__main__":
    backend = backends.make()
    check(len(backend.apps()) > 0, f"finds installed apps ({len(backend.apps())})")
    the_window(backend, WORK / "saved.txt")
    opening(backend)
    taking_over(backend)
    another_question(backend)
    the_app()
    print("All real-desktop checks passed.")
    sys.stdout.flush()
    os._exit(0)
