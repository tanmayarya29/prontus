# ruff: noqa: E501
"""The live mode as the owner meets it: asking once, the small sign at the top of the screen, the microphone, and the way out."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time

from AppKit import NSColor, NSFont, NSMakeRect, NSScreen, NSTextField
from PyObjCTools import AppHelper

from prontus import live, look, models
from prontus.backends.mac import can_see_screen, locked
from prontus.careful import FEW
from prontus.hands import Hands
from prontus.hindi import is_hindi
from prontus.intent import ends_share, is_no, is_stop, is_yes, wants_share
from prontus.listen import Desk

HIGH, WIDE = 38, 300


class Sign:
    """Says for as long as it lasts that the screen is shared, which app is seen, and ends it with one click."""

    def __init__(self, panel, target):
        self.panel, glass = panel, look.glass(WIDE, HIGH, HIGH / 2)
        panel.setContentView_(glass)
        self._dot = look.Quartz.CALayer.layer()
        self._dot.setFrame_(((17, HIGH / 2 - 4), (8, 8)))
        self._dot.setCornerRadius_(4)
        self._dot.setBackgroundColor_(look.color(look.ACCENT).CGColor())
        glass.layer().addSublayer_(self._dot)
        self.text = NSTextField.labelWithString_("")
        self.text.setFont_(NSFont.systemFontOfSize_(13))
        self.text.setTextColor_(NSColor.whiteColor())
        self.text.setLineBreakMode_(4)
        self.text.setFrame_(NSMakeRect(34, 10, WIDE - 34 - 66, 18))
        glass.addSubview_(self.text)
        look.button(glass, "Stop", "Stop sharing", WIDE - 62, 4, 54, target, "share:")

    def show(self, words: str) -> None:
        self.text.setStringValue_(words)
        if self.panel.isVisible():
            return
        space = NSScreen.mainScreen().visibleFrame()
        self.panel.setFrame_display_(NSMakeRect(space.origin.x + (space.size.width - WIDE) / 2, space.origin.y + space.size.height - HIGH - 10, WIDE, HIGH), True)
        look.appear(self.panel)
        self.panel.orderFrontRegardless()
        if not look.still():
            beat = look.Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
            beat.setFromValue_(1.0)
            beat.setToValue_(0.35)
            beat.setDuration_(1.1)
            beat.setAutoreverses_(True)
            beat.setRepeatCount_(1e9)
            self._dot.addAnimation_forKey_(beat, "beat")

    def hide(self) -> None:
        self._dot.removeAllAnimations()
        self.panel.orderOut_(None)


class _LocalVoice:
    """Lightweight speaker handle for OllamaLive when macOS `say` speaks replies aloud."""

    def __init__(self, is_talking, stop_fn):
        self._is_talking = is_talking
        self._stop_fn = stop_fn

    @property
    def talking(self) -> bool:
        return bool(self._is_talking())

    def flush(self) -> None:
        self._stop_fn()

    def close(self) -> None:
        self._stop_fn()


class Sharing:
    def __init__(self, bar):
        self.bar, self._live, self._sign, self._starting, self._app = bar, None, None, False, ""
        self._lock = threading.Lock()
        self._file_lock = threading.Lock()
        self._gen = 0
        self._provider = ""
        self._opened = False  # the microphone was off before
        self._quietly = False  # it began by itself, so nobody needs to be told
        self._screen_only = False
        self._failed = 0
        self._mine = False    # the end was wanted
        self._whole = False   # the whole screen rather than the window in front
        self._voice_proc: subprocess.Popen | None = None
        self._voices: set[str] | None = None
        self.asking = False   # the question before the first time is open

    @property
    def on(self) -> bool:
        with self._lock:
            return self._live is not None or self._starting

    @property
    def live(self) -> bool:
        with self._lock:
            current = self._live
        return current is not None and current.on

    @property
    def provider(self) -> str:
        with self._lock:
            return self._provider

    @property
    def local(self) -> bool:
        with self._lock:
            return isinstance(self._live, live.OllamaLive)

    @property
    def stays_here(self) -> bool:
        """Whether what is being shared goes nowhere but to a model on this Mac."""
        with self._lock:
            current = self._live if isinstance(self._live, live.OllamaLive) else None
        if current is None:  # by what the session itself is talking to: the settings may just have changed
            return False
        return models.is_loopback(current._endpoint) and not current._model.endswith(("-cloud", ":cloud"))

    def _choose_provider(self) -> str:
        cfg = self.bar.cfg
        wanted = getattr(cfg, "live_provider", "auto")
        if wanted == "ollama":
            return "ollama"
        if wanted == "gemini":
            return "gemini"
        if not cfg.offline and models.read_key("gemini"):
            return "gemini"
        return "ollama"

    def _is_active(self, gen: int) -> bool:
        with self._lock:
            return self._gen == gen and self._starting

    def toggle(self) -> None:
        self.stop() if self.on else self.start()

    def answered(self, text: str) -> None:
        """What was said while the question stood there. Only a yes or a no counts: anything else is talk in the room."""
        words = text.lower().strip(" .!?")
        if is_no(text) or is_stop(text) or ends_share(text) or re.search(r"\bnot now\b|\bmat\b|\bnahi+n?\b|\bcancel\b|\bdon'?t\b", words):
            self.bar._words.put("Not now")
        elif is_yes(text) or wants_share(text) or re.fullmatch(r"(?:(?:yes|yeah|yep|haan|ha|han|ok|okay|sure|please|theek hai|go ahead|start|share|begin|do|kar|karo|do it|it|now|shuru|chalu|ji)[\s,]*){1,6}", words):
            self.bar._words.put("Share")

    def glimpse(self) -> None:
        with self._lock:
            current = self._live
        if current is not None and current.on:
            current.glimpse()

    def write(self, text: str) -> bool:
        """Forward a transcribed utterance directly to the active live session."""
        with self._lock:
            current = self._live
        if current is None or not current.on:
            return False
        current.write(text)
        return True

    def voice(self, on: bool) -> None:
        """Replies aloud, or written only, which is how it begins."""
        with self._lock:
            current = self._live
        if current is None:
            return
        if (current._speaker is not None) != on:
            if isinstance(current, live.OllamaLive):
                current.voice(_LocalVoice(self._is_speaking_local, self._hush_local) if on else None)
            else:
                current.voice(live.Speaker() if on else None)

    def _is_speaking_local(self) -> bool:
        proc = self._voice_proc
        return proc is not None and proc.poll() is None

    def _speak_local(self, text: str) -> None:
        self._hush_local()
        if not text.strip():
            return
        if self._voices is None:
            try:
                done = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, check=False, timeout=5)
                self._voices = {line.split()[0] for line in done.stdout.splitlines() if line.strip()}
            except (OSError, subprocess.TimeoutExpired):
                self._voices = set()
        wanted = "Lekha" if re.search(r"[\u0900-\u097f]", text) else "Rishi" if is_hindi(text) else ""
        voice_args = ["-v", wanted] if wanted in self._voices else []
        listener = self.bar._listener
        if listener is not None:
            with contextlib.suppress(Exception):
                listener.hush(True)
        try:
            proc = subprocess.Popen(["/usr/bin/say", *voice_args, "--", text[:400]])
        except OSError:
            if listener is not None:
                with contextlib.suppress(Exception):
                    listener.hush(False)
            return
        self._voice_proc = proc

        def after(p: subprocess.Popen = proc) -> None:
            with contextlib.suppress(Exception):
                p.wait()
            time.sleep(0.35)
            if self._voice_proc is p:
                self._voice_proc = None
                if self.bar._listener is not None:
                    with contextlib.suppress(Exception):
                        self.bar._listener.hush(False)

        threading.Thread(target=after, daemon=True, name="local say").start()

    def _hush_local(self) -> None:
        proc, self._voice_proc = self._voice_proc, None
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.terminate()
        if self.bar._listener is not None:
            with contextlib.suppress(Exception):
                self.bar._listener.hush(False)

    def _said(self) -> dict:
        path = self.bar.cfg.home / "live.json"
        with self._file_lock:
            try:
                said = json.loads(path.read_text())
                return said if isinstance(said, dict) else {}
            except (OSError, ValueError):
                return {}

    def _write_said(self, data: dict) -> None:
        path = self.bar.cfg.home / "live.json"
        tmp_path = ""
        with self._file_lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".live.", suffix=".tmp", delete=False) as tmp:
                    tmp_path = tmp.name
                    json.dump(data, tmp)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp_path, path)
                tmp_path = ""
            except OSError:
                if tmp_path:
                    with contextlib.suppress(OSError):
                        os.unlink(tmp_path)

    def _hold(self, on: bool) -> None:
        """They said stop, so it stays off, also after a new start, until they ask for it again."""
        said = self._said()
        if on or said.get("held"):
            self._write_said({**said, "held": on})

    def keep(self) -> None:
        """Always on: begins again by itself after a start, an unlocking or a lost line, unless they stopped it."""
        if not self.bar.cfg.live_always or self.on:
            return
        listener = self.bar._listener
        if self._screen_only or not (listener and listener.listening):  # never turns a microphone on that is off now
            self.watch_screen()
            return
        said = self._said()
        provider = self._choose_provider()
        if not self._said_yes(said, provider) or said.get("held"):
            return
        if provider == "gemini" and self.bar.cfg.offline:
            return
        if can_see_screen() and not locked():
            self.start(by_itself=True)

    def _again(self, why: str) -> None:
        """The line was lost or the free minutes are over. Meanwhile the ears on this Mac do the work alone."""
        self._failed += 1
        wait = 900 if "used up" in why else min(600, 4 * 3 ** min(self._failed, 5))
        AppHelper.callAfter(AppHelper.callLater, wait, self.keep)

    def start(self, whole: bool = False, by_itself: bool = False) -> None:
        self._quietly = by_itself
        self._whole = whole or self.bar.cfg.live_view == "screen"
        with self._lock:
            if self._live is not None or self._starting:
                return
            self._gen += 1
            gen = self._gen
            self._starting = True
            self._mine = False
            self._screen_only = False
        if self.bar._listener is not None and not self.asking:
            print("Asked to share the screen.", flush=True)
        threading.Thread(target=self._begin, args=(gen,), daemon=True, name="share").start()

    def _close_opened_mic(self) -> None:
        if self._opened and self.bar._listener is not None and self.bar._listener.listening:
            self._opened = False
            AppHelper.callAfter(self.bar.toggle_mic)

    def stop(self, why: str = "Stopped sharing", hold: bool = True) -> None:
        with self._lock:
            self._gen += 1
            was_starting = self._starting
            self._starting = False
            self._mine = True
            current, self._live = self._live, None
            self._provider = ""
        if self.bar._listener is not None:
            self.bar._listener.tap = None
        self._hush_local()
        if hold:
            self._hold(True)
        if current is not None:
            current.stop(why)
        elif was_starting:
            self._close_opened_mic()
            AppHelper.callAfter(self._hide)
            AppHelper.callAfter(self.bar._mood)
            self._tell(why, True)

    def hush(self) -> None:
        self._hush_local()
        with self._lock:
            current = self._live
        if current is not None:
            current.hush()

    def _tell(self, text: str, loud: bool = False) -> None:
        """`loud` is for what the owner has to know: the small icon has no line of text, so it gets a bubble."""
        AppHelper.callAfter(self.bar.status.setStringValue_, text)
        if loud:
            print(f"Sharing: {text}", flush=True)
            AppHelper.callAfter(self.bar._reply, text, False)

    def _ollama_endpoint(self) -> str:
        cfg = self.bar.cfg
        return cfg.endpoint if cfg.planner == "ollama" else "http://127.0.0.1:11434"

    def _refused(self, provider: str = "gemini") -> str:
        """Why it cannot be, in words the owner can do something with."""
        cfg = self.bar.cfg
        if locked():
            return "The Mac is locked"
        if provider == "gemini" and cfg.offline:
            return "Gemini Live needs the internet, and I am set to stay offline. Set live_provider to ollama or auto under Settings"
        if provider == "ollama" and cfg.offline and not models.is_loopback(self._ollama_endpoint()):
            return "offline = true refuses a non-local Ollama endpoint"
        return ""

    def _said_yes(self, said: dict, provider: str) -> bool:
        """Whether there is any yes that would let it begin by itself. A yes for this Mac never counts for the cloud."""
        return bool(said.get("agreed") or provider == "ollama" and (said.get("local") or said.get("away")))

    def _away(self, model: str) -> str:
        """Where an Ollama session sends the screen, when that is not this Mac."""
        if model.strip().endswith(("-cloud", ":cloud")):
            return f"Ollama's cloud ({model})"
        endpoint = self._ollama_endpoint()
        return "" if models.is_loopback(endpoint) else endpoint

    def _agreed(self, provider: str = "gemini", model: str = "") -> bool:
        """Asked once for Gemini, and once for an Ollama that is somewhere else. Starting it on this Mac is yes enough."""
        said = self._said()
        if provider == "ollama":
            away = self._away(model)
            if not away:
                if self._quietly:
                    return self._said_yes(said, provider)
                if not said.get("local"):
                    self._write_said({**said, "local": time.strftime("%Y-%m-%d")})
                return True
            key, value, notice = "away", away, live.NOTICE_AWAY.format(where=away)
            if said.get(key) == value:
                return True
        else:
            key, value, notice = "agreed", time.strftime("%Y-%m-%d"), live.NOTICE
            if said.get(key):
                return True
        if self._quietly:
            return False  # a question nobody asked for is not put up by a start that happened by itself
        self.asking = True
        try:
            answer = self.bar._ask_words(notice, ["Share", "Not now"], 180)
        finally:
            self.asking = False
        if (answer or "").strip().lower() != "share":
            return False
        self._write_said({**self._said(), key: value})
        return True

    def watch_screen(self) -> None:
        """Start screen-only live access when live_always is enabled, without turning on the microphone."""
        if not self.bar.cfg.live_always or self.on or not can_see_screen() or locked():
            return
        said = self._said()
        if said.get("held"):
            return
        provider = self._choose_provider()
        if not self._said_yes(said, provider):
            return
        if provider == "gemini" and (self.bar.cfg.offline or not models.read_key("gemini")):
            return
        self._quietly = True
        self._whole = self.bar.cfg.live_view == "screen"
        with self._lock:
            if self._live is not None or self._starting:
                return
            self._gen += 1
            gen = self._gen
            self._starting = True
            self._mine = False
            self._screen_only = True
        threading.Thread(target=self._begin, args=(gen, True), daemon=True, name="share-screen").start()

    def _begin(self, gen: int, screen_only: bool = False) -> None:
        ear = None
        session = None
        try:
            provider = self._choose_provider()
            if why := self._refused(provider):
                self._tell(why, True)
                return
            if not self.bar.permit.ensure(share=True):
                return
            if not self._is_active(gen):
                return
            key = ""
            if provider == "gemini":
                key = models.read_key("gemini") or ""
                if not key:
                    self._tell("Sharing needs a free Gemini key. Add it under Models, or switch live_provider to ollama", True)
                    AppHelper.callAfter(self.bar.open_window, "models")
                    return
            model_tag, sees, ollama_endpoint = "", False, self._ollama_endpoint()
            if provider == "ollama":
                model_tag, sees = models.pick_live_ollama(  # first, because where it runs decides what has to be asked
                    ollama_endpoint,
                    getattr(self.bar.cfg, "live_ollama_model", ""),
                    self.bar.cfg.model_name if self.bar.cfg.planner == "ollama" else "",
                )
            if not self._agreed(provider, model_tag):
                if not self._quietly:
                    self._tell("Not shared. Say “share my screen” whenever you like", True)
                return
            if not self._is_active(gen):
                return
            if not self._quietly:
                self._hold(False)  # asked for, and agreed: only now is an earlier "stop sharing" over
            if not screen_only:
                ear = self._microphone(gen)
                if ear is None:
                    if self._is_active(gen):
                        self._tell("I need the microphone for this. Open the window and choose Voice", True)
                    return
                if not self._is_active(gen):
                    self._close_opened_mic()
                    return
            self._tell("Connecting…")
            AppHelper.callAfter(self._show, None)
            engine, name = self.bar.engine, self.bar.engine.name

            def on_event(kind: str, text: str) -> None:
                self._hears(kind, text, gen)

            if provider == "ollama":
                if self._ollama_endpoint() != ollama_endpoint:  # changed while the question stood there
                    self._tell("The Ollama address changed, so I did not share. Ask me again", True)
                    return
                speaker = _LocalVoice(self._is_speaking_local, self._hush_local) if self.bar._speak else None
                session = live.OllamaLive(
                    model_tag,
                    lambda: engine.backend.view(self._whole),
                    Hands(engine),
                    on_event,
                    speaker,
                    endpoint=ollama_endpoint,
                    name=name,
                    wishes=engine.me.wants,
                    always=self.bar.cfg.live_always,
                    echo=bool(ear is not None and not ear.clear),
                    sees=sees,
                    say_fn=self._speak_local,
                    stop_say_fn=self._hush_local,
                    offline=self.bar.cfg.offline,
                )
            else:
                words = tuple(dict.fromkeys([name, *FEW, *[a for a in engine.backend.apps() if len(a) < 22][:60]]))
                session = live.Live(
                    key,
                    lambda: engine.backend.view(self._whole),
                    Hands(engine),
                    on_event,
                    live.Speaker() if self.bar._speak else None,
                    name=name,
                    words=words,
                    wishes=engine.me.wants,
                    always=self.bar.cfg.live_always,
                    echo=bool(ear is not None and not ear.clear),
                    models=tuple(dict.fromkeys([self.bar.cfg.live_model, *live.MODELS])),
                )
            with self._lock:
                if self._gen != gen or not self._starting:
                    return
                self._live = session
                self._provider = provider
            if ear is not None:
                ear.tap = self._piece
            session.start()
        except Exception as e:
            with self._lock:
                if self._gen == gen:
                    self._live = None
                    self._provider = ""
            if ear is not None:
                ear.tap = None
            if session is not None:
                with contextlib.suppress(Exception):
                    session.stop("Failed to start")
            self._close_opened_mic()
            AppHelper.callAfter(self._hide)
            self._tell(f"Sharing could not start: {type(e).__name__}: {e}", True)
        finally:
            with self._lock:
                if self._gen == gen:
                    self._starting = False

    def _microphone(self, gen: int | None = None):
        """The bar's own microphone, switched on if it is off."""
        self._opened = self.bar._listener is None or not self.bar._listener.listening
        if self._opened:
            AppHelper.callAfter(self.bar.toggle_mic)
        end = time.monotonic() + 45
        while time.monotonic() < end:
            if gen is not None and not self._is_active(gen):
                self._close_opened_mic()
                return None
            if gen is None and not self._starting:
                self._close_opened_mic()
                return None
            if self.bar._listener is not None and self.bar._listener.listening:
                return self.bar._listener
            time.sleep(0.05)
        self._close_opened_mic()
        return None

    def _piece(self, piece) -> bool:
        """True if this sound went to the live model. While a question is open the ear on this Mac listens for the answer instead: a yes to
        "send it?" is heard here, and never by way of the model that wants to send it."""
        with self._lock:
            current = self._live
        if current is None or not current.on:
            return False
        muted = (
            self.bar.engine.asking
            or self.bar._words is not None
            or self.bar.whose.lessons is not None
            or bool(getattr(self.bar, "_consent", False))
            or bool(getattr(getattr(self.bar, "_ui", None), "live_muted", False))
            or bool(getattr(self.bar, "_live_muted", False))
        )
        if muted:
            current.hear(piece * 0)  # digital silence interlock while modals/lessons are open
            return False
        current.hear(piece)
        return False  # the ears on this Mac listen as well: a plain command is quicker without a detour

    def at_once(self, request: str) -> bool:
        """A plain command while sharing: done here in a moment, and the live model is told so when it wants to do the same."""
        with self._lock:
            current = self._live
        if current is None or not current.on:
            return False
        current.done = (time.monotonic(), request)
        return True

    def took(self, words: str, at: float = 0.0) -> None:
        """This is being done on this Mac. The live model hears it too, and must not do it a second time."""
        with self._lock:
            current = self._live
        if current is not None:
            current.taken = (at or time.monotonic(), words)

    def missed(self, since: float) -> bool:
        """Whether nothing came back from the other end since then, though somebody spoke."""
        with getattr(self, "_lock", None) or contextlib.nullcontext():
            current = self._live
        return current is None or not current.on or current.answered < since

    def _hears(self, kind: str, text: str, gen: int | None = None) -> None:
        bar = self.bar
        if gen is not None:
            with self._lock:
                if self._gen != gen and kind != "off":
                    return
        match kind:
            case "on":
                AppHelper.callAfter(self._show, self._app)
                AppHelper.callAfter(bar._mood, "listening")
                self._tell("I see and hear you. Say “stop sharing” to end", not self._quietly)
                self._failed, self._mine = 0, False
                print(f"Sharing with {text}.", flush=True)
            case "app":
                self._app = text
                AppHelper.callAfter(self._show, text)
            case "heard":
                AppHelper.callAfter(bar._show_heard, text)
                if is_stop(text) and len(text.split()) < 4:
                    bar.engine.stop()
            case "said":
                AppHelper.callAfter(bar._mood, "working")
                AppHelper.callAfter(bar._say_live, text)
            case "told":
                with self._lock:
                    current = self._live
                silent = current is None or current._speaker is None
                if silent or len(text) > 90:
                    AppHelper.callAfter(bar._reply, text, False)  # it was not heard, so it stays there to be read
                AppHelper.callAfter(bar._mood, "listening")
            case "doing":
                AppHelper.callAfter(bar._mood, "working")
                self._tell(text)
            case "off":
                self._hush_local()
                with self._lock:
                    if gen is not None and self._gen != gen and (self._live is not None or self._starting):
                        return
                    self._live = None
                    self._provider = ""
                    wanted = self._mine or text == "Stopped sharing"
                    self._mine = False
                if bar._listener is not None:
                    bar._listener.tap = None
                bar._ear = Desk()
                AppHelper.callAfter(self._hide)
                if text == "Stopped sharing":
                    self._hold(True)
                if bar.cfg.live_always and not wanted and not bar.cfg.offline:
                    self._again(text)
                if self._opened and wanted and not bar.cfg.live_always:
                    self._close_opened_mic()  # as it was before
                AppHelper.callAfter(bar._mood)
                self._tell(text or "Stopped sharing", wanted or not bar.cfg.live_always or "used up" in text)

    def _show(self, app: str | None) -> None:
        """None while it connects."""
        if not self.on:
            return
        if self._sign is None:
            self._sign = Sign(self.bar._floating(NSMakeRect(0, 0, WIDE, HIGH), clicks=True), self.bar._delegate)
        self._sign.show("Connecting…" if app is None else f"Sharing {app}" if app else "Sharing, nothing to see here")

    def rehearse(self) -> dict:
        """Everything but the network, for five seconds. What would be sent is counted and thrown away."""
        with self._lock:
            if self._live is not None or self._starting:
                return {"ok": False, "message": "The screen is being shared"}
            self._gen += 1
            gen = self._gen
            self._starting = True
        sent: dict[str, int] = {"audio": 0, "video": 0}

        class Nowhere:
            waiting = 0

            def __init__(self, url, on_text, on_closed):
                self._say, self._over = on_text, on_closed

            def send(self, text: str) -> None:
                message = json.loads(text)
                if "setup" in message:
                    self._say('{"setupComplete": {}}')
                for kind in (message.get("realtimeInput") or {}):
                    sent[kind] = sent.get(kind, 0) + 1

            def close(self, code: int = 1000) -> None:
                self._over(live.Closed(code))

        seen, ear, session = "", None, None
        try:
            why = "" if can_see_screen() else "it may not see the screen"
            ear = self._microphone(gen)
            if ear is None:
                return {"ok": False, "message": "no microphone"}
            speaker = live.Speaker()
            self._quietly = True
            session = live.Live("", self.bar.engine.backend.view, Hands(self.bar.engine), lambda k, t: self._hears(k, t, gen), speaker, url="", connect=Nowhere, echo=not ear.clear)
            with self._lock:
                self._live = session
            AppHelper.callAfter(self._show, None)
            ear.tap = self._piece
            session.start()
            for _ in range(50):
                if not self._is_active(gen):
                    break
                time.sleep(0.1)
                seen = self._app or seen
            shown = self._sign is not None and bool(self._sign.panel.isVisible())
            session.stop("That was only a test")
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}
        finally:
            if ear is not None:
                ear.tap = None
            if session is not None:
                with contextlib.suppress(Exception):
                    session.stop("That was only a test")
            with self._lock:
                if self._gen == gen:
                    self._live = None
                    self._starting = False
            self._close_opened_mic()
            AppHelper.callAfter(self._hide)
        good = sent["audio"] > 20 and sent["video"] > 0 and shown
        return {"ok": good, "message": f"saw {seen or 'nothing'}, {sent['video']} pictures, {sent['audio'] / 10:.1f} s of sound, sign {'shown' if shown else 'missing'}"
                                       f"{', microphone leaves out the Mac' if ear.clear else ', plain microphone'}{', ' + why if why else ''}"}

    def _hide(self) -> None:
        if self._sign is not None:
            self._sign.hide()
