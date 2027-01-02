"""The engine behind the native Windows app (`windows/` in the repository). The app draws everything; this does the work.

They talk over the engine's own stdin and stdout, one JSON object on a line. Only the app that started the engine holds the
other ends, so no other program can ask for anything or answer a question this way. A question nobody answers is a no.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import sys
import threading
from collections.abc import Callable
from typing import IO

from prontus import __version__
from prontus.pc import OWN, desk, pages
from prontus.shapes import for_window
from prontus.types import Step

SECONDS = 45
LIMIT = 1 << 20  # more than a whole settings page sends


class Host:
    def __init__(self, out: IO[str]) -> None:
        self._out, self._lock = out, threading.Lock()
        self._asked: dict[int, queue.Queue] = {}
        self._numbers = itertools.count(1)
        self._gone = False
        self.runner = None
        self.desk = None
        self.name = "Prontus"

    def send(self, kind: str, **fields: object) -> None:
        line = json.dumps({"t": kind, **fields}, ensure_ascii=True, default=str)
        with self._lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
            except (OSError, ValueError):  # the app has closed
                self._gone = True

    def ask(self, reason: str, step: Step, name: str = "Prontus") -> bool:
        """The question before something that cannot be taken back. Anything but a clear yes from the app is a no."""
        number, box = next(self._numbers), queue.Queue()
        self._asked[number] = box
        try:
            if self._gone:
                return False
            question = f"{step.describe()}?\n\nI am asking because {reason}."[:1200]
            self.send("confirm", id=number, title=name + OWN, question=question, seconds=SECONDS)
            return box.get(timeout=SECONDS + 2) is True
        except queue.Empty:
            return False
        finally:
            self._asked.pop(number, None)

    def attach(self, runner, name: str, keys: dict[str, str]) -> None:
        self.runner, self.name = runner, name
        desk.setup()
        self.desk = desk.PcDesk(runner, tell=self.tell_window)
        runner.show = lambda event: self.send("bar", data=event)
        runner.open_window = self.open_window
        runner.raise_bar = lambda: self.send("raise", focus=True)
        runner.hide_bar = lambda: self.send("hide")
        runner.window_tell = self.tell_window
        page = pages.window_page(name, for_window(), webview2=True)
        self.send("hello", name=name, mark=OWN, version=__version__, page=page, keys=keys)

    def tell_window(self, event: dict) -> None:
        self.send("window", script=pages.as_script(event))

    def open_window(self, page: str = "") -> None:
        self.send("open", page=page)

    def handle(self, line: str) -> bool:
        """One message from the app. False when the app says to stop."""
        try:
            message = json.loads(line)
            kind = message["t"]
        except (ValueError, KeyError, TypeError):
            return True
        runner = self.runner
        if kind == "quit":
            return False
        if kind == "answer":
            if box := self._asked.get(message.get("id")):
                box.put(message.get("ok") is True)
        elif kind == "ask":
            runner.ask(str(message.get("text", "")))
        elif kind == "talk":
            runner.toggle_mic()
        elif kind == "stop":
            runner.stop()
        elif kind == "desk":
            self._desk(str(message.get("body", "")))
        return True

    def _desk(self, body: str) -> None:
        """A message from the main window's page. Answered on another thread, because some answers take a while."""
        try:
            message = json.loads(body)
            number, do, args = int(message["id"]), str(message["do"]), message.get("args") or {}
        except (ValueError, KeyError, TypeError):
            return
        if do == "ready":
            self.send("ready")
            return

        def go() -> None:
            data = self.desk.call(do, args if isinstance(args, dict) else {})
            self.tell_window({"reply": number, "data": data})

        threading.Thread(target=go, daemon=True, name=f"desk-{do}").start()

    def listen(self, source: IO[str]) -> None:
        """Until the app says quit or goes away. Then everything stops and every open question is answered no."""
        try:
            while line := source.readline(LIMIT):
                try:
                    if not self.handle(line):
                        break
                except Exception as e:  # one bad message must not end the engine
                    print(f"Host: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        finally:
            self._gone = True
            for box in list(self._asked.values()):
                box.put(False)
            if self.runner:
                self.runner.stop()


def take_over_pipes() -> tuple[IO[str], IO[str]]:
    """Keep the two pipes for ourselves. Programs the engine starts, and stray prints, must not read or write them."""
    source = os.fdopen(os.dup(0), "r", encoding="utf-8", errors="replace", newline="\n")
    out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.dup2(2, 1)
    os.close(nothing)
    if sys.platform == "win32":  # programs started from here get the handles Windows holds, not the C ones
        import ctypes
        import msvcrt
        from ctypes import wintypes

        set_handle = ctypes.windll.kernel32.SetStdHandle
        set_handle.argtypes = (wintypes.DWORD, wintypes.HANDLE)
        set_handle(-10 & 0xFFFFFFFF, msvcrt.get_osfhandle(0))
        set_handle(-11 & 0xFFFFFFFF, msvcrt.get_osfhandle(1))
    sys.stdin = open(0, encoding="utf-8", closefd=False)  # noqa: SIM115
    sys.stdout = sys.stderr
    return source, out


def serve(args, cfg, make_engine: Callable, start: Callable) -> int:
    """`prontus host`. `make_engine` and `start` are what `up` uses too, so the two behave the same."""
    from prontus import control

    source, out = take_over_pipes()
    host = Host(out)
    if control.call(cfg.home, {"do": "window"}, 5):  # another Prontus is running: two would both act on every shortcut
        host.send("busy")
        return 0
    engine = make_engine(cfg, host.ask)
    runner = start(engine, cfg, host.ask)
    host.attach(runner, cfg.name, dict(cfg.keys))
    server = control.serve(cfg.home, runner.handle)
    try:
        host.listen(source)
    finally:
        server.close()
        if engine.planner:
            engine.planner.close()
    return 0
