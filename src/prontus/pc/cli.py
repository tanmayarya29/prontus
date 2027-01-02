"""The commands that differ on a PC: `up`, `do`, `app` and `doctor`. The rest of the command line is the same everywhere."""

from __future__ import annotations

import ctypes.util
import json
import os
import platform
import shutil
import sys
import threading
import time
from functools import partial

from prontus import __version__
from prontus.pc import autostart, dialog, hotkeys

# For the window (Qt) and the microphone (PortAudio): the library, and what Debian and Ubuntu call its package.
_LIBRARIES = (
    ("xcb-cursor", "libxcb-cursor0"),
    ("EGL", "libegl1"),
    ("xkbcommon-x11", "libxkbcommon-x11-0"),
    ("xcb-icccm", "libxcb-icccm4"),
    ("xcb-keysyms", "libxcb-keysyms1"),
    ("nss3", "libnss3"),
    ("portaudio", "libportaudio2"),
)


def _watch(engine, cfg, keys: dict | None = None) -> hotkeys.Takeover:
    takeover = hotkeys.Takeover(
        running=lambda: engine.interruptible, on_stop=engine.stop, keys=keys or {}, pause_on_mouse=cfg.pause_on_mouse
    )
    if not hotkeys.watch(takeover, engine.backend):
        print("On Wayland nothing can listen for Esc or the mouse. Use the Stop button, or: prontus stop", file=sys.stderr)
    return takeover


def do(args, cfg) -> int:
    from prontus.cli import _engine

    engine = _engine(cfg, partial(dialog.dialog, name=cfg.name))
    engine.emit = lambda kind, text: print(f"  {text}", flush=True) if kind == "step" else None
    _watch(engine, cfg)
    if args.after:
        time.sleep(args.after)
    result = engine.run(" ".join(args.request))
    if engine.planner:
        engine.planner.close()
    first = "" if result.ms_first_action is None else f", first action after {result.ms_first_action:.0f} ms"
    print(f"{result.message or ('Done' if result.ok else 'Stopped')}  [{result.tier}, {result.ms_total:.0f} ms{first}]")
    return 0 if result.ok else 1


def _start(engine, cfg, ask):
    """The running app without its windows: the planner warming up, and the worker with its voice."""
    from prontus import voice
    from prontus.pc.runner import Runner

    if engine.planner:

        def warm() -> None:
            try:
                engine.planner.warm()
            except Exception as e:
                print(f"Planner not ready: {e}", file=sys.stderr)

        threading.Thread(target=warm, daemon=True).start()

    def listener(heard, final, quick):
        if not voice.installed(cfg.home, cfg.language):
            return None
        return voice.Listener(
            voice.make_recognizer(cfg.home, cfg.language),
            on_partial=heard,
            on_final=final,
            is_quick=quick,
            silence=cfg.mic_silence,
            language=cfg.language,
            names=engine._names,
        )

    return Runner(engine, cfg, ask, listener)


def up(args, cfg) -> int:
    from prontus import control
    from prontus.cli import _engine

    if control.call(cfg.home, {"do": "show"}, 5):  # already running
        return 0
    try:
        from prontus.pc.ui import UI
    except ImportError as e:
        print(f'The window parts are missing ({e}). Install with: uv tool install "prontus[desktop]"', file=sys.stderr)
        return 2
    ask = partial(dialog.dialog, name=cfg.name)
    engine = _engine(cfg, ask, show=True)
    runner = _start(engine, cfg, ask)
    ui = UI(runner, cfg.name)
    actions = {"show": ui.toggle, "talk": runner.toggle_mic, "stop": runner.stop}
    _watch(engine, cfg, {combo: actions.get(what) or partial(runner.ask, what) for combo, what in cfg.keys.items()})
    server = control.serve(cfg.home, runner.handle)
    print(f"{cfg.name} is running.", flush=True)
    ui.run()
    server.close()
    if engine.planner:
        engine.planner.close()
    return 0


def host(args, cfg) -> int:
    """The engine for the native Windows app. Its keys are the app's to listen for; Esc and the mouse are watched here."""
    from prontus.cli import _engine
    from prontus.pc import host as native

    def start(engine, cfg, ask):
        runner = _start(engine, cfg, partial(ask, name=cfg.name))
        _watch(engine, cfg)
        return runner

    def make(cfg, ask):
        return _engine(cfg, partial(ask, name=cfg.name), show=True)

    return native.serve(args, cfg, make, start)


def app(args, cfg) -> int:
    if args.login:
        autostart.start_at_login(args.login == "on")
        print(f"Start at login is {args.login}.")
        return 0
    if args.no_open:
        return 0
    import subprocess

    from prontus.backends.desktop import detached

    subprocess.Popen(
        autostart.command(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached()
    )
    return 0


def doctor(args, cfg) -> int:
    from prontus import backends, voice

    report: dict = {
        "version": __version__,
        "python": platform.python_version(),
        "system": platform.platform(),
        "planner": cfg.planner,
        "model": cfg.model_name,
        "offline": cfg.offline,
    }
    ok = True

    def line(good: bool, name: str, detail: str = "") -> None:
        nonlocal ok
        ok &= good
        report[name] = {"ok": good, "detail": detail}
        print(f"{'ok  ' if good else 'FIX '} {name}{': ' + detail if detail else ''}")

    print(f"Prontus {__version__}, planner {cfg.planner} {cfg.model_name}")
    try:
        backend = backends.make()
        report["apps"] = len(backend.apps())
        line(report["apps"] > 0, "Installed apps", f"{report['apps']} found")
        for name, call in (("Look at the focus", backend.glance), ("Read the window", backend.snapshot)):
            times = []
            for _ in range(5):
                start = time.perf_counter()
                got = call()
                times.append((time.perf_counter() - start) * 1000)
            line(True, name, f"{sorted(times)[2]:.0f} ms, {len(got.elements)} items in {got.app}")
    except (Exception, SystemExit) as e:
        line(False, "Reading the screen", f"{type(e).__name__}: {e}")
    if sys.platform != "win32":
        wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland"
        print(f"-    Session: {'Wayland (clicking by name only, no Esc or mouse stop)' if wayland else 'X11'}")
        line(bool(shutil.which("zenity")), "Question dialogs", "install zenity")
        missing = [package for library, package in _LIBRARIES if not ctypes.util.find_library(library)]
        fix = f"sudo apt install {' '.join(missing)} (names differ on other distributions)" if missing else ""
        line(not missing, "System libraries", fix)
    report["voice"] = voice.installed(cfg.home, cfg.language)
    print(f"{'ok  ' if report['voice'] else '-   '} Voice{'' if report['voice'] else ': optional, run prontus voice-setup'}")
    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    return 0 if ok else 1


COMMANDS = {"up": up, "do": do, "app": app, "doctor": doctor}
