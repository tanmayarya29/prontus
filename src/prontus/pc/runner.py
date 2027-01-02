"""The running app on a PC, without any window: one worker for requests, voice, and what `Desk` and `control` ask of it.

Everything people see is reached through `show`, so all of this runs in a test.
"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from collections.abc import Callable

from prontus.config import PACE, Config
from prontus.eager import lead
from prontus.engine import Engine
from prontus.intent import is_no, is_stop
from prontus.types import Step


class Runner:
    def __init__(self, engine: Engine, cfg: Config, ask: Callable[[str, Step], bool], listener_factory=None):
        self.engine, self.cfg, self.allow_scripts = engine, cfg, cfg.allow_scripts
        self.show: Callable[[dict], None] = lambda event: None  # set by whatever draws the bar
        self.open_window: Callable[[], None] = lambda: None
        self.raise_bar: Callable[[], None] = lambda: None
        self.hide_bar: Callable[[], None] = lambda: None
        self.window_tell: Callable[[dict], None] = lambda event: None
        self._make_listener, self._listener, self._loading = listener_factory, None, False
        self._jobs: queue.Queue = queue.Queue()
        engine.confirm = ask
        engine.emit = self._on_event
        engine.bold = cfg.few_questions
        threading.Thread(target=self._work, daemon=True, name="worker").start()

    # ---- what the window and the hotkeys ask for

    def apply(self, cfg: Config, planner: bool = False) -> None:
        self.cfg, self.allow_scripts = cfg, cfg.allow_scripts
        self.engine.terminal, self.engine.confirm_all, self.engine.pace = cfg.terminal, cfg.confirm_all, PACE[cfg.pace]
        self.engine.few = self.engine.bold = cfg.few_questions
        self.engine.history.on = cfg.history
        if cfg.name != self.engine.name:
            self.engine.rename(cfg.name)

    def ask(self, text: str, trusted_words: bool = True, box: queue.Queue | None = None) -> None:
        """More words for a running task steer it. A complete new command replaces it, and "stop" ends it."""
        text = text.strip()[:2000]
        if not text:
            return
        if self.engine.asking:
            if trusted_words and (is_no(text) or is_stop(text)):
                self.engine.stop()
                return
            # The question on screen takes a real click, never words that could come from anybody in the room.
            self.show({"status": "Please answer the question first"})
            if box:
                box.put({"ok": False, "message": "Waiting for an answer on screen."})
            return
        stop = is_stop(text)
        if self.engine.running and trusted_words and box is None and not stop:
            if done := self.engine.aside(text):
                self.show({"status": done})
                return
            if lead(text) != text and self.engine.add(text):
                self.show({"status": f"Added: {text}"})
                return
        self.stop()
        if stop:
            self.show({"status": "Stopped.", "mood": "stopped"})
            if box:
                box.put({"ok": True, "message": "Stopped."})
            return
        self.hide_bar()  # so the app underneath is in front again and the request runs there
        self.show({"status": f"“{text}”", "reply": ""})
        self._jobs.put((text, trusted_words, box))

    def ask_from_window(self, text: str) -> None:
        threading.Timer(0.35, self.ask, [text]).start()
        self.raise_bar()

    def stop(self) -> None:
        while not self._jobs.empty():
            try:
                box = self._jobs.get_nowait()[2]
            except queue.Empty:
                break
            if box:
                box.put({"ok": False, "message": "Stopped."})
        self.engine.stop()

    def handle(self, message: dict) -> dict:
        """A message from `prontus ask`, `show` or `stop`. Runs on the control thread."""
        match message.get("do"):
            case "show":
                self.raise_bar()
            case "window":
                self.open_window()
            case "talk":
                self.toggle_mic()
            case "stop":
                self.stop()
            case "status":
                return {
                    "ok": True,
                    "accessibility": True,
                    "stop_keys": True,
                    "shortcuts": len(self.cfg.keys),
                    "scripts": self.allow_scripts,
                }
            case "ask" if not self.allow_scripts:
                return {"ok": False, "message": "Requests from scripts are off. Turn them on with: prontus scripts on"}
            case "ask" if str(message.get("text", "")).strip():
                box: queue.Queue = queue.Queue()
                self.ask(str(message["text"]), False, box)
                try:
                    return box.get(timeout=140)
                except queue.Empty:
                    return {"ok": False, "message": "Still working on it."}
            case _:
                return {"ok": False, "message": "Bad request."}
        return {"ok": True, "message": ""}

    # ---- voice

    def forget_voice(self) -> None:
        """Another language was chosen, so the next switch-on loads the right speech model."""
        if self._listener is not None and self._listener.toggle():
            self._listener.toggle()
        self._listener = None
        self.show({"status": "Microphone off", "mic": False})

    def toggle_mic(self) -> None:
        if self._loading:
            return
        if self._listener is not None:
            on = self._listener.toggle()
            self.show({"status": "Listening" if on else "Microphone off", "mic": on})
            return
        self._loading = True
        self.show({"status": "Loading the speech model…"})
        threading.Thread(target=self._load_voice, daemon=True, name="voice").start()

    def _load_voice(self) -> None:
        try:
            if self._make_listener:
                self._listener = self._make_listener(lambda text: self.show({"status": text}), self._heard, self._quick)
        except Exception as e:
            print(f"voice: {type(e).__name__}", flush=True)
            self.show({"status": "Voice could not start. Check the microphone, then try again."})
            return
        finally:
            self._loading = False
        if self._listener is None:
            self.show({"status": "Voice is not set up yet. Download it in Settings."})
            return
        self._listener.on_error = lambda text: self.show({"status": text, "mic": False})
        self.toggle_mic()

    def _heard(self, text: str) -> None:
        self.ask(text)

    def _quick(self, text: str) -> bool:
        plain = self.engine.understand(text)
        return bool(self.engine.skills.match(plain))

    # ---- the worker

    def _work(self) -> None:
        while True:
            text, trusted_words, box = self._jobs.get()
            self.show({"mood": "working", "reply": ""})
            started = time.monotonic()
            try:
                result = self.engine.run(text, trusted=trusted_words)
            except Exception as e:  # one bad request must not silence the bar for good
                # Where it broke, in our own code. Not the message: it can quote what was on screen.
                print(f"{type(e).__name__} at:\n{''.join(traceback.format_tb(e.__traceback__))}", flush=True)
                self.show({"status": f"Something went wrong: {type(e).__name__}", "mood": "stopped"})
                if box:
                    box.put({"ok": False, "message": f"{type(e).__name__}: {e}"})
                continue
            if rest := self.engine.left_over():
                self._jobs.put((lead(rest), True, None))
            if box:
                box.put({"ok": result.ok, "message": result.message or ("Done." if result.ok else "Stopped.")})
            who = self.engine.by if result.model_calls else "no model"
            self.show(
                {
                    "status": f"{'Done' if result.ok else 'Not done'}  ·  {time.monotonic() - started:.2f} s, {who}",
                    "mood": "done" if result.ok else "stopped",
                    "reply": result.message,
                    "card": result.card,
                }
            )
            self.window_tell({"finished": True})

    def _on_event(self, kind: str, text: str) -> None:
        words = {"thinking": f"Thinking with {text}…" if text else "Thinking…", "step": text}.get(kind)
        if words:
            self.show({"status": words, "mood": "thinking" if kind == "thinking" else "working"})
            self.window_tell({"now": words, "kind": kind})
