# ruff: noqa: E501 (conditions that belong together stay on one line)
"""Offline speech to text that writes while you are still speaking.

Model: NVIDIA Nemotron streaming 0.6B, int8, run by sherpa-onnx on the CPU. Audio is never saved or sent anywhere.
"""

from __future__ import annotations

import queue
import re
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path

from prontus import hinglish
from prontus.careful import Careful, choose
from prontus.hinglish import odd
from prontus.listen import asks_for, unfinished
from prontus.mic import ClearMic
from prontus.online import WAIT, doubtful
from prontus.power import first_in_line
from prontus.turn import trails_off

ENGLISH = "sherpa-onnx-nemotron-speech-streaming-en-0.6b-160ms-int8-2026-04-25"
MANY = "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11"  # Hindi, English and 17 more
MODELS = {"english": ENGLISH, "hindi": MANY, "both": MANY}
CODES = {"english": "en", "hindi": "hi", "both": "auto"}
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{name}.tar.bz2"
FILES = {"encoder": "encoder.int8.onnx", "decoder": "decoder.int8.onnx", "joiner": "joiner.int8.onnx", "tokens": "tokens.txt"}
RATE = 16000
RUN_IN = 0.3  # compared on 16 spoken requests: with less or more, first words went missing
KEEP = 25 * 30  # pieces of 40 ms: the last half minute
LONGEST = 14.0  # seconds of sound without a pause before it is taken for a song
LONG_REQUEST = 60.0  # but this much for somebody who is clearly asking for something
QUICK_SILENCE = 0.26  # enough after "scroll down", which cannot mean anything longer


def model_dir(home: Path, language: str = "english") -> Path:
    return home / "models" / MODELS[language]


def installed(home: Path, language: str = "english") -> bool:
    return all((model_dir(home, language) / f).is_file() for f in FILES.values())


def install(home: Path, language: str = "english", progress: Callable[[int, int], None] = lambda done, total: None) -> Path:
    target = model_dir(home, language)
    if installed(home, language):
        return target
    download(target.name, target, progress)
    for other in {ENGLISH, MANY} - {target.name}:  # 650 MB each, and only one is ever used
        shutil.rmtree(target.parent / other, ignore_errors=True)
    return target


def download(name: str, target: Path, progress: Callable[[int, int], None] = lambda done, total: None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        archive = Path(tmp) / "model.tar.bz2"
        with urllib.request.urlopen(URL.format(name=name), timeout=60) as res, archive.open("wb") as out:  # noqa: S310
            total, done = int(res.headers.get("content-length") or 0), 0
            while chunk := res.read(1 << 20):
                out.write(chunk)
                done += len(chunk)
                progress(done, total)
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        shutil.rmtree(target, ignore_errors=True)
        (Path(tmp) / name).rename(target)


def make_recognizer(home: Path, language: str = "english"):
    import sherpa_onnx

    folder = model_dir(home, language)
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        **{part: str(folder / name) for part, name in FILES.items()}, num_threads=2, sample_rate=RATE,
        feature_dim=80, decoding_method="greedy_search")


_NAMES = re.compile(r"(?:please )?(?:search|play|find|look up|google)\b", re.I)


def patience(text: str, silence: float, seconds: float = 0.0) -> float:
    """How long a pause has to be before the request is over. Somebody explaining a longer task stops to think now and then."""
    words = max(len(text.split()), int(seconds * 2.4))  # the words may still be on their way
    if trails_off(text):
        return silence + 1.8  # "open the umm": they are thinking, not finished
    if 2 <= words < 5 and unfinished(text):
        return silence + 1.2
    if words >= 5 and unfinished(text):
        return silence + 1.6
    if words < 5 and _NAMES.match(text):
        return silence + 0.6  # a title is on its way, and people stop before saying it
    return silence + (0.9 if words >= 16 else 0.65 if words >= 9 else 0.0)


# With only these and the names of apps in it, a quick command was surely heard right. "Volume thoda ka" and "download school" also look
# like commands, but are halves of others, and the second ear knows better.
_PLAIN = frozenset("""open close quit scroll up down left right top bottom page go back forward next previous play pause stop resume mute unmute
volume sound brightness increase decrease full max louder quieter a little bit the this it to my and please new tab window refresh reload undo redo copy
paste cut save find select all enter escape zoom in out hide minimise minimize maximise maximize lock screenshot screen dark light mode on off
kholo khol do band karo kar kam zyada badhao ghatao neeche upar thoda aur chalao chala roko agla pichla wapas jao app folder downloads documents desktop""".split())  # noqa: SIM905


def plain(text: str, names: tuple[str, ...]) -> bool:
    known = {w for n in names for w in re.findall(r"\w+", n.lower())}
    words = re.findall(r"\w+", text.lower())
    return bool(words) and all(w in _PLAIN or w in known or w.isdigit() for w in words)


def going_on(text: str) -> bool:
    """More is on its way for certain: "search for", "and then"."""
    return unfinished(text) or len(text.split()) < 5 and bool(_NAMES.match(text))


class Endpointer:
    """Decides when a request is over. Short closed commands end sooner than open sentences."""

    def __init__(self, is_quick: Callable[[str], bool | float], silence: float = 0.7,
                 asks: Callable[[str], bool] = lambda text: False):
        self._is_quick, self._silence, self._asks = is_quick, silence, asks
        self._text, self._changed, self._heard = "", 0.0, 0.0
        self._began, self.forced = 0.0, False

    def update(self, text: str, now: float, voice: bool | None = None, seconds: float = 0.0) -> bool:
        """`voice` is whether somebody can be heard at this moment, and `seconds` for how long they have been speaking. The sound tells
        when they stopped; the words come later, much later on a tired battery. Without `voice` only the words are looked at."""
        if (text or voice) and not self._began:
            self._began = self._heard = now
        if text != self._text:
            self._text, self._changed = text, now
            # With a song or a film behind the voice there is never a pause, so do not wait for one for ever.
            spent = now - self._began
            self.forced = bool(text) and spent > LONGEST and (spent > LONG_REQUEST or not self._asks(text))
            if self.forced or voice is None:
                return self.forced
        if not text and seconds < 0.3:
            return False
        self.forced = False
        if voice:
            self._heard = now
        quiet = now - (self._changed if voice is None else self._heard)
        if voice and text:  # sound that brings no words is the room, and does not hold things up for long
            quiet = now - self._changed - 1.3
        if quiet >= patience(text, self._silence, seconds):
            return True
        # A clear command does not wait. True is one nothing can be added to, a number is for one that is complete but might go on.
        wait = self._is_quick(text) if text and quiet >= QUICK_SILENCE else False
        return bool(wait) and quiet >= (QUICK_SILENCE if wait is True else wait)

    def behind(self, now: float) -> None:
        """The words are still being worked out, so that none came lately means nothing."""
        self._changed = now

    def reset(self) -> None:
        self._text, self._began = "", 0.0

    def done_soon(self, text: str) -> bool:
        """A clear, harmless command: it is carried out at once, as it was heard."""
        return self._is_quick(text) is True


class Lift:
    """Brings whispers up to the level the speech model knows, and leaves normal speech alone.

    It follows how loud the room is between words, so that a silent room is not turned into loud hiss."""

    TARGET, MOST = 0.06, 24.0
    NEAR = 0.2   # of the loudness of the one speaking to us: what stays below it is other talk in the room

    def __init__(self) -> None:
        self._floor, self._level, self._gain, self._last = 0.002, 0.0, 1.0, (0.0, 0.0)
        self.loud = 0.0       # for the meter in the bar, 0 to 1
        self.begins = False   # something louder than the room, which may be the start of a word
        self.voice = False    # somebody can be heard at this moment
        self.whisper = False
        self._own = 0.0      # how loud the one speaking to us is, forgotten over a few seconds
        self._late: deque = deque(maxlen=7)  # the last quarter second, so that a cough or a door does not set it
        self.near = False    # it is them who can be heard, not a television across the room

    def __call__(self, audio):
        import numpy as np

        # Take out rumble below about 90 Hz first: fans and desks are louder than a whisper.
        x_last, y_last = self._last
        y = np.empty_like(audio)
        steady = np.concatenate(([x_last], audio[:-1]))
        diff = audio - steady
        for i in range(len(diff)):
            y_last = 0.965 * (y_last + diff[i])
            y[i] = y_last
        self._last = (float(audio[-1]) if len(audio) else x_last, float(y_last))
        level = float(np.sqrt(np.mean(y * y))) if len(y) else 0.0
        self._floor = min(level, self._floor * 1.02 + 1e-6) if level < self._floor * 3 else self._floor * 1.002
        self._floor = max(self._floor, 1e-5)
        self._level *= 0.9985  # forget slowly how loud they were, so that a whisper after a shout still counts
        self.voice = level > max(self._floor * 4, self._level * 0.11, 2.5e-4)  # as loud as somebody speaking, also the soft last word
        self.begins = level > max(self._floor * 3, 2.5e-4)
        self._late.append(level if self.voice else 0.0)
        self._own = max(self._own * 0.995, sorted(self._late)[len(self._late) // 2])
        self.near = self.voice and level > self._own * self.NEAR
        if level > self._floor * 2.5:  # somebody is speaking
            self._level = level if not self._level else 0.85 * self._level + 0.15 * level
            wanted = min(max(self.TARGET / max(self._level, 1e-5), 1.0), self.MOST)
            self._gain += (wanted - self._gain) * 0.35
            self.whisper = self._gain > 4
        self.loud = min(1.0, level * self._gain / 0.12)
        return np.tanh(y * self._gain).astype(np.float32) if self._gain > 1.05 else y


SILENT = 3.0  # seconds without any sound data at all: even an empty room gives some
CLEAR_AGAIN = 120.0, 1800.0  # when the clear microphone failed: try it again after this long, then less and less often


class Listener(threading.Thread):
    def __init__(self, recognizer, *, on_partial: Callable[[str], None], on_final: Callable[[str], None],
                 is_quick: Callable[[str], bool], silence: float = 0.7, language: str = "english", names: list[str] = (),
                 clear: Callable[[], bool] = lambda: False, asks: Callable[[str], bool] = asks_for,
                 on_pause: Callable[[str], None] = lambda text: None):
        super().__init__(daemon=True, name="listener")
        self._code = CODES[language] if MODELS[language] == MANY else ""
        self._names, self._clear = tuple(names), clear
        self._rec, self._partial, self._final = recognizer, on_partial, on_final
        self._end = Endpointer(is_quick, silence, asks)
        self._audio: queue.Queue = queue.Queue(maxsize=200)
        self._on = threading.Event()
        self.error, self.on_error = "", lambda text: None
        self.lift, self._hush = Lift(), threading.Event()
        self.careful: Careful | None = None  # a second ear, once it is there
        self.accent = None  # how this owner is usually misheard, see accent.py
        self.online = None  # one more ear for what stays unclear, if the owner allowed it, see online.py
        self.unclear = 0    # how many phrases would have needed it
        self.plain, self._came, self._real = False, 0.0, 0.0  # which microphone, when sound last came, and when it was more than zeros
        self._again, self._wait = float("inf"), CLEAR_AGAIN[0]  # when to give the clear microphone another turn
        self.tap: Callable | None = None  # gets the sound first, while the screen is shared
        self.on_known: Callable[[str], None] = lambda text: None  # told in a pause what was said so far, in the better reading
        self.whose = None   # knows the owner's voice, see whose.py
        self.speaker: bool | None = None  # whether the last request was in it; None if that is not known
        self.sound, self.seconds = [], 0.0  # the last request itself, only while learning the voice
        self._early: list = []
        self.both = "", ""  # what each ear had, for the hearing test
        self._quick, self.on_pause = is_quick, on_pause  # told of each pause, and again once the words are known
        self.took: dict = {}  # how long the last request waited, in milliseconds

    def hush(self, on: bool) -> None:
        """Deaf while we speak, so our own voice is never taken for a request."""
        (self._hush.set if on else self._hush.clear)()

    @property
    def listening(self) -> bool:
        return self._on.is_set()

    def toggle(self) -> bool:
        if self._on.is_set():
            self._on.clear()
        else:
            self._on.set()
            if not self.is_alive():
                self.start()
        return self._on.is_set()

    def _hear(self, data, frames, when, status) -> None:
        self._came_in(data)
        if self._hush.is_set() or self._tapped(data[:, 0]):
            return
        try:
            self._audio.put_nowait(data[:, 0].copy())
        except queue.Full:
            pass

    @property
    def forced(self) -> bool:
        """The last request was cut off, because the sound never paused."""
        return self._end.forced

    def _tapped(self, piece) -> bool:
        """Whether the sound went elsewhere, as it does while the screen is shared."""
        tap = self.tap
        try:
            return tap is not None and bool(tap(piece.copy()))
        except Exception as e:  # a broken line must not make the ears on this Mac deaf as well
            self.tap = None
            print(f"The sound could not be shared: {type(e).__name__}: {e}", flush=True)
            return False

    @property
    def clear(self) -> bool:
        """Whether this microphone leaves out what the Mac itself plays."""
        return bool(self._clear()) and not self.plain

    def _hear_clear(self, piece) -> None:
        self._came_in(piece)
        if not self._hush.is_set() and not self._tapped(piece):
            try:
                self._audio.put_nowait(piece)
            except queue.Full:
                pass

    def _came_in(self, piece) -> None:
        """Notes that there is sound at all, before anything is done with it."""
        self._came = time.monotonic()
        if piece.any():
            self._real = self._came

    def _deaf(self) -> str:
        """macOS stops a microphone without a word when headphones come or go, or another app takes it. Then no sound arrives, or only zeros."""
        now = time.monotonic()
        return "no sound came in" if now - self._came > SILENT else "only zeros came in" if now - self._real > 2 * SILENT else ""

    def run(self) -> None:
        first_in_line()
        fails = 0
        while True:
            self._on.wait()
            self.plain = not self._clear() or fails % 2 == 1  # after a failure the other kind has its turn
            opened = self._came = self._real = time.monotonic()
            # The plain one also hears what the Mac plays, so a request runs on for as long as a video talks. It is not for ever.
            self._again = opened + self._wait if self.plain and self._clear() else float("inf")
            if self.plain and self._clear():
                self._wait = min(self._wait * 2, CLEAR_AGAIN[1])
            try:
                # The microphone is only open while listening is on, so the orange dot tells the truth.
                with self._plain_mic(fails > 0) if self.plain else ClearMic(self._hear_clear):
                    if fails:
                        print(f"The microphone is open again, {'plain' if self.plain else 'clear'}.", flush=True)
                    self.error = ""
                    self._listen()
                fails = 0
            except Exception as e:  # whatever it is, it must not leave the owner talking to a wall
                fails = 1 if time.monotonic() - opened > 30 else fails + 1
                print(f"The {'plain' if self.plain else 'clear'} microphone stopped: {type(e).__name__}: {str(e)[:160]}", flush=True)
                if fails >= 4:
                    self.error = f"No sound from the microphone: {e}. Is another app using it, or is it muted?"
                    self.on_error(self.error)
                time.sleep(0.2 if fails < 4 else 10)
            if not self.plain and time.monotonic() - opened > 30:
                self._wait = CLEAR_AGAIN[0]  # it works again, so a later failure is tried again soon

    def _plain_mic(self, again: bool):
        import sounddevice as sd

        if again:  # it keeps an old list of devices otherwise
            sd._terminate()
            sd._initialize()
        return sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=RATE // 25, callback=self._hear)

    def _stream(self, code: str = ""):
        import numpy as np

        stream = self._rec.create_stream()
        if code := code or self._code:
            stream.set_option("language", code)
        # The model loses a word that starts right at the beginning, so it gets a moment of quiet room first.
        stream.accept_waveform(RATE, np.random.default_rng(1).normal(0, 0.0006, int(RATE * RUN_IN)).astype(np.float32))
        return stream

    def _read(self, stream) -> str:
        while self._rec.is_ready(stream):
            self._rec.decode_stream(stream)
        return self._rec.get_result(stream).strip()

    def _written(self, text: str, english: str = "") -> str:
        """In "both", Hindi comes out in English letters, the way people type it. In "hindi" it keeps its own."""
        return hinglish.pick(text, english, self._names) if self._code == "auto" else text

    def is_owner(self) -> bool | None:
        """Whether the one speaking now is the owner, as far as can be told by now."""
        if self.whose is None or not self.whose.known or not self._early:
            return None
        import numpy as np

        return self.whose.mine(np.concatenate(self._early), len(self._early) * 0.04, self.lift.whisper)

    def _sure(self, text: str) -> bool:
        """Nothing to gain from a second reading."""
        return plain(text, (*self._names, *(self.careful.names if self.careful is not None else ())))

    def _settled(self, first: str, second: str, again) -> str:
        """What was said, after the second reading. If that is late or broken the first one counts."""
        self.both = first, second
        said = first if again is None or self.careful is None or not second else choose(first, second, (*self._names, *self.careful.names), lambda t: bool(self._quick(t)))
        return self.accent.fix(said) if self.accent is not None else said

    def _unclear(self, first: str, second: str, said: str) -> bool:
        return self.careful is not None and doubtful(first, second, said, lambda t: self._sure(t) or bool(self._quick(t)))

    def _better(self, said: str, more, wait: float) -> str:
        """The reading of the ear online, if it comes in time. What it put right is learned."""
        try:
            text = more.result(timeout=max(0.3, wait))
        except Exception:  # late, or no internet
            return said
        if not text:
            return said
        if self.accent is not None:
            for heard in {said, *self.both}:
                self.accent.learn(heard, text)
        return text

    def _listen(self) -> None:
        """In a silent room nothing is worked out at all. When somebody speaks, the first model writes along on a thread of its own, as
        fast as it can. The end of the request is heard in the sound, so nothing waits for a model that has fallen behind."""
        before: deque = deque(maxlen=14)  # the half second before the first word, which is when it really starts
        live: _Live | None = None
        again, whole, since, spoke, shown, loud = None, [], 0.0, 0, "", 0
        parts: list = []  # what was read of a long request already
        more = None  # what the ear online makes of it
        who = None  # whose voice it is, once that has been worked out
        told: str | None = None  # what was said about this pause: None for nothing yet, then "" and then the words
        closing, heard = False, ""  # done speaking, while others can still be heard, and the words up to then
        self._end.reset()
        try:
            while self._on.is_set():
                try:
                    piece = self.lift(self._audio.get(timeout=0.1))
                except queue.Empty:
                    if why := self._deaf():
                        raise OSError(why) from None
                    continue
                if live is None and (why := self._deaf()):
                    raise OSError(why)
                now = time.monotonic() - self._audio.qsize() * 0.04  # when this was said, not when we got to it
                if self._hush.is_set():
                    if live is not None:
                        live, again, whole, shown = live.end(), None, [], ""
                        self._end.reset()
                    before.clear()
                    continue
                if live is None and not loud and not self.lift.begins and time.monotonic() > self._again:
                    return  # in a quiet moment: run() opens the microphone anew
                if live is None:
                    before.append(piece)
                    loud = loud + 1 if self.lift.begins else 0
                    if loud < 2:
                        continue
                    whole, spoke, since, shown, again, parts = list(before), loud, now, "", None, []
                    closing = False
                    self._early, who = list(before), None
                    live = _Live(self, whole)
                    before.clear()
                    self._end.reset()
                else:
                    whole.append(piece)
                    if len(self._early) < 200:
                        self._early.append(piece)
                    live.feed(piece)
                closing = closing and not self.lift.near  # they went on after all
                if self.lift.voice and not closing:
                    since, spoke, told, more = now, spoke + 1, None, None
                    if again is not None and len(whole) * 0.04 >= 2.5:
                        # A long request is read in pieces, one at each pause, so that at the end only the last piece is left to read.
                        parts.append(again)
                        whole = whole[-6:]
                    elif again is not None:
                        again.cancel()
                    again = None
                    live.rest(False)
                text = live.text
                if text and text != shown:
                    shown = text
                    self._partial(text)
                seconds = spoke * 0.04
                if self.careful is not None and again is None and now - since >= 0.18 and seconds >= 0.2 and not (self._sure(text) and self._end.done_soon(text)) \
                        and (seconds < 9 or now - since >= 0.5):
                    live.rest(True)  # one at a time is faster than both at once
                    again = self.careful.start(whole)  # they may be finished, so use the pause
                known = _joined([*parts, again]) if again is not None else ""
                if self.whose is not None and self.whose.known and told is None and now - since >= 0.18 and seconds >= 0.3:
                    who = self.whose.ask(self._early, seconds, self.lift.whisper)
                if now - since >= 0.18 and seconds >= 0.3:
                    # What the first ear has is right often enough to begin with. The better reading then confirms it or starts anew.
                    guess = self._settled(text, known, again) if known else text if live.level and not going_on(text) else ""
                    if more is None and known and not parts and self.online is not None and self.online.awake and self._unclear(text, known, guess):
                        import numpy as np

                        more = self.online.start(np.concatenate(whole), text, known)
                    if more is not None:
                        guess = ""  # not clear enough to begin with
                    if told is None or guess and guess != told and (known or not told):
                        told = guess
                        if _told(who) is not False:
                            self.on_pause(guess)
                            if known and guess:
                                self.on_known(guess)
                if not live.level:
                    self._end.behind(now)
                over = self._end.update(max(text, known, key=len), now, self.lift.near, seconds if self.careful is not None else 0.0)
                if over and again is None and self.careful is not None and not self.lift.near and not (live.level and self._sure(text) and self._quick(text)):
                    # Only others are heard now, so there was no pause to use for the better reading. It begins here.
                    again, closing, heard, over = self.careful.start(whole), True, text, False
                if over and again is not None and not known and not again.done() and now - since < 5 and not (live.level and self._sure(text) and self._quick(text)):
                    over = False  # the better reading is nearly there, and if they go on speaking meanwhile, all the better
                if over:
                    asked = time.monotonic()
                    if text or again is not None:
                        # What came in after they were done is the others', and does not belong to the request.
                        first = live.finish() if again is None else heard if closing else text
                        said = self._settled(first, known, again)
                        if more is not None:
                            said = self._better(said, more, WAIT - (now - since))
                        elif said and self._unclear(text, known, said):
                            self.unclear += 1
                        waited = time.monotonic() - asked
                        self.took = {"pause": round((asked - since) * 1000), "second": round(waited * 1000), "words": len(said.split())}
                        live, again = live.end(), None
                        self.speaker, self.seconds = _told(who, 1.0), seconds
                        self.sound = self._early if self.whose is not None and self.whose.lessons is not None else []
                        if said:
                            self._final(said)
                    live, again, whole, shown, loud, parts, more = live and live.end(), None, [], "", 0, [], None
                    self._end.reset()
                elif not text and again is None and now - since > 1.6:
                    live, whole, loud = live.end(), [], 0  # a door, a cough, a key
                    self._end.reset()
        finally:
            if live is not None:
                live.end()
        while not self._audio.empty():
            self._audio.get_nowait()


def _told(who, wait: float = 0.0) -> bool | None:
    """The answer about whose voice it was, if there is one by now."""
    try:
        return who.result(timeout=wait) if who is not None and (wait or who.done()) else None
    except Exception:  # late or broken: then it counts as not known
        return None


def _joined(readings: list) -> str:
    """The pieces of a request in one line, once all of them have been read."""
    out = ""
    for reading in readings:
        if not reading.done() or reading.cancelled() or reading.exception():
            return ""
        piece = reading.result().strip()
        out = out.rstrip(" .,।") + ", " + piece[:1].lower() + piece[1:] if out and piece else out or piece
    return out


class _Live(threading.Thread):
    """The first model, writing along. `text` is what it has so far."""

    def __init__(self, ear: Listener, pieces: list):
        super().__init__(daemon=True, name="writing")
        self._ear, self._go, self._over, self._resting = ear, threading.Event(), False, False
        self._lock, self.text = threading.Lock(), ""
        self._stream, self._english, self._sofar = ear._stream(), None, []
        for piece in pieces:
            self.feed(piece)
        self.start()

    def feed(self, piece) -> None:
        with self._lock:
            self._stream.accept_waveform(RATE, piece)
            if self._english is not None:
                self._english.accept_waveform(RATE, piece)
            elif self._ear._code == "auto" and self._ear.careful is None:
                self._sofar.append(piece)
                del self._sofar[:-KEEP]
        self._go.set()

    @property
    def level(self) -> bool:
        """Whether it has written everything that was said so far."""
        return not self._ear._rec.is_ready(self._stream)

    def rest(self, on: bool) -> None:
        if self._resting != on:
            self._resting = on
            self._go.set()

    def run(self) -> None:
        first_in_line()
        rec = self._ear._rec
        while not self._over:
            self._go.wait(0.5)
            self._go.clear()
            while not self._over and not self._resting and rec.is_ready(self._stream):
                rec.decode_stream(self._stream)
                self._write()

    def _write(self) -> None:
        """`english` reads the same audio a second time, and only exists without the second ear, once Hindi letters have turned up."""
        text = self._ear._rec.get_result(self._stream).strip()
        if text and self._english is None and self._sofar and odd(text):
            with self._lock:
                self._english = self._ear._stream("en")
                for piece in self._sofar:
                    self._english.accept_waveform(RATE, piece)
                self._sofar = []
        self.text = self._ear._written(text, self._ear._read(self._english) if self._english is not None else "") if text else ""

    def finish(self, patience: float = 0.6) -> str:
        """The rest of what was said, if it comes soon."""
        import numpy as np

        # A streaming model holds the last sounds back until more arrives: with none, "volume" comes out as "volu".
        self.feed(np.zeros(int(0.6 * RATE), np.float32))
        self.rest(False)
        end = time.monotonic() + patience
        while time.monotonic() < end and self._ear._rec.is_ready(self._stream):
            time.sleep(0.01)
        time.sleep(0.01)
        return self.text

    def end(self) -> None:
        self._over = True
        self._go.set()
