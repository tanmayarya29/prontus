# ruff: noqa: E501, SIM905 (lists of names)
"""A second, slower ear. The first one writes while somebody speaks; this one reads the whole phrase again when they pause.

Model: Qwen3-ASR 0.6B, int8, on this Mac like the first. It takes a list of names, so it knows the apps that are here. On 22 spoken
requests in Indian English and Hindi it was wrong half as often (9 words in a hundred instead of 17), and where the two differ the
better reading is chosen by plain rules. Nothing waits for it that is already clear: "scroll down" has long been done by then.

Which names it is given matters a lot, and more is worse: with every app on the Mac 14 words in a hundred were wrong, with six everyday
names 9. "Tum hi ho" is only understood when it is among them. So it gets those six, and with each phrase the few unusual names that
are on the screen or were just talked about.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from prontus import hinglish
from prontus.hindi import WORDS, negated
from prontus.power import first_in_line

MODEL = "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"
PARTS = {"conv_frontend": "conv_frontend.onnx", "encoder": "encoder.int8.onnx", "decoder": "decoder.int8.onnx", "tokenizer": "tokenizer"}
ROOM = 4 << 30       # bytes that have to stay free on the disk
LONGEST = 28 * 16000
ALWAYS = ("YouTube", "Gmail", "WhatsApp", "LinkedIn", "GitHub", "ChatGPT", "Claude", "VS Code", "Google Chrome", "Arijit Singh")
FEW = ("YouTube", "WhatsApp", "VS Code", "Claude", "LinkedIn", "Gmail")
NEAR = 7             # names from the screen for one phrase
_MISHEARD = (        # what this model makes of everyday Hinglish, time and again
    (re.compile(r"^(?:haille|hail+e?|hale|plea|ple|lay|le|pray|played|clay|flay|pele)\s+(?=(?!the\b).+\b(?:on|pe|par) (?:youtube|spotify)\b)", re.I), "Play "),
    (re.compile(r"\bkham (?=kar)", re.I), "kam "), (re.compile(r"\bthora\b", re.I), "thoda"), (re.compile(r"\bsamra+j(?= kar)", re.I), "summarize"),
    (re.compile(r"\bala+m(?= (?:laga|set|band|bhar))", re.I), "alarm"), (re.compile(r"(?<=\w )(?:holo|kolo|khulo)$", re.I), "kholo"),
    (re.compile(r"\b(chrome|safari|youtube|whatsapp|slack|spotify|notes|gmail|settings|code|claude|github|linkedin|folder|app|file|page|tab) hello$", re.I), r"\1 kholo"),
)
_GREETS = re.compile(r"^(?:oh |hey |hi |say |write |type |and |bolo |likho )*hello$|\b(?:say|write|type|said|send|bolo|likho|bol do) (?:\w+ )?hello$", re.I)


def folder(home: Path) -> Path:
    return home / "models" / MODEL


def installed(home: Path) -> bool:
    return all((folder(home) / f).exists() for f in PARTS.values())


_ONE = threading.Lock()


def fetch(home: Path) -> bool:
    """Once, in the background: 840 MB."""
    with _ONE:
        return installed(home) or _fetch(home)


def _fetch(home: Path) -> bool:
    (home / "models").mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(home).free < ROOM + (2 << 30):
        return False
    from prontus.voice import download

    download(MODEL, folder(home))
    return installed(home)


def _known(words: list[str], names: set[str]) -> float:
    good = sum(hinglish._real(w) or w in _HINDI or w in names for w in words)
    return good / max(len(words), 1)


_HINDI = frozenset({*hinglish.HINDI.values(), *WORDS.values(), *"ek do teen char chaar paanch panch chhe che saat aath nau das gyarah barah pandrah bees tees aadha dedh dhai sawa saade "
                                                                       "one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty hundred am pm".split()})


def _listed(text: str, names: tuple[str, ...]) -> bool:
    """The model was given the names of apps to listen for, and at times recites that list instead of what was said."""
    left = " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "
    whole, hits = len(left.split()), 0
    for name in sorted({n.lower() for n in (*names, *FEW, *ALWAYS, "google")}, key=len, reverse=True):
        name = re.sub(r"[^a-z0-9]+", " ", name).strip()
        if name and f" {name} " in left:
            hits += left.count(f" {name} ")
            left = left.replace(f" {name} ", " ")
    return hits >= 3 and len(left.split()) <= 0.25 * whole


def recited(text: str, hints: tuple[str, ...]) -> bool:
    """The same, for the list this very phrase was read with: it also holds names from the screen, which change all the time.
    A recital runs down the list in its order. Somebody naming three apps of their own accord seldom does, and says more around them."""
    words = re.findall(r"\w+", text.lower())
    named = [re.findall(r"\w+", h.lower()) for h in hints]
    at, run, covered, longest, total = 0, 0, 0, 0, 0
    while at < len(words):
        for n, name in enumerate(named):
            if name and words[at:at + len(name)] == name:
                run = run + 1 if covered and n == covered else 1
                covered, at, total, longest = n + 1, at + len(name), total + len(name), max(longest, run)
                break
        else:
            covered, at = 0, at + 1
    return longest >= 4 and total >= 0.8 * len(words)


_DOES = re.compile(r"\b(?:kholo|khol do|karo|kar do|chalao|likho|batao|dikhao|bhejo|band)$", re.I)


def mended(text: str) -> str:
    kept = text
    for wrong, right in _MISHEARD:
        text = wrong.sub(right, text)
    return kept if _GREETS.search(kept) else text


@lru_cache(maxsize=1)
def _everyday() -> frozenset[str]:
    """The dictionary that comes with macOS. Words it writes with a capital are names."""
    try:
        return frozenset(w for w in Path("/usr/share/dict/words").read_text().split() if w[:1].islower())
    except OSError:
        return frozenset()


def _name(word: str) -> bool:
    word = word.lower().strip("'’-")
    return len(word) > 2 and not hinglish._real(word) and word not in _everyday() and word.removesuffix("s") not in _everyday()


_RUN = re.compile(r"(?:(?<=\s)|^)[A-Z][A-Za-z'’-]+(?: [A-Z][A-Za-z'’-]+){0,3}(?![\w.@])")


def unusual(texts: Iterable[str], most: int = NEAR) -> list[str]:
    """The names in there that a speech model cannot know: "Emraan Hashmi", "Doraemon". Everyday words it writes well without help."""
    out: dict[str, str] = {}
    for text in texts:
        text = re.sub(r"[\"“][^\"”]{1,40}[\"”] to mean", " ", " ".join(text.split())[:400])  # how it was misheard last time
        for piece in re.split(r"[|:,()\[\]\"“”•·/–—!?…;]|\s-\s|\.(?:\s|$)", text):
            for run in _RUN.findall(piece):
                words = run.split()
                if any(_name(w) for w in words):
                    out.setdefault(run.lower(), run)
                    if len(out) >= most:
                        return list(out.values())
    return list(out.values())


def choose(first: str, second: str, names: tuple[str, ...], certain: Callable[[str], bool]) -> str:
    """The better of what the two ears heard."""
    second = mended(re.sub(r"[.।]+$", "", hinglish.write(second, names)).strip())
    if not second or hinglish.odd(second) or _listed(second, names):
        return first
    if not first:
        return second
    a, b = (re.findall(r"[a-z0-9']+", t.lower()) for t in (first, second))
    if a == b:
        return second
    if len(b) < len(a) and a[:len(b)] == b:
        return first  # it stopped too soon
    if negated(first) != negated(second):  # a lost "don't" turns a request into its opposite, so the one that has it counts
        return first if negated(first) else second
    if len(b) > len(a) and b[:len(a) - 1] == a[:-1] and b[len(a) - 1].startswith(a[-1]):
        return second  # the first ear had not caught up: "open v" of "open vs code"
    if _DOES.search(second) and not _DOES.search(first) and len(b) > len(a):
        return second  # the first ear lost the verb, and with it the request
    clear = certain(first), certain(second)
    if clear[1] and not clear[0]:
        return second
    if clear[0] and not clear[1] and sum(map(len, a)) >= 0.85 * sum(map(len, b)):  # much shorter means that words are missing
        return first
    known = {w.lower() for n in names for w in n.split()}
    return second if len(b) >= 0.6 * len(a) and _known(b, known) >= _known(a, known) - 0.05 else first


@contextmanager
def _hushed():
    """The model prints five lines of advice for every phrase. Errors still come back as exceptions."""
    kept, nowhere = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 2)
    try:
        yield
    finally:
        os.dup2(kept, 2)
        os.close(kept)
        os.close(nowhere)


class Careful:
    def __init__(self, home: Path, names: list[str], threads: int = 4):
        import sherpa_onnx

        first_in_line()  # the threads of the model are born here, and take after this one

        self.names = tuple(dict.fromkeys([*ALWAYS, *names]))
        parts = {part: str(folder(home) / name) for part, name in PARTS.items()}
        self._rec = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(**parts, num_threads=threads, hotwords=", ".join(FEW), max_total_len=1024)  # room for half a minute
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="careful", initializer=first_in_line)
        self._lock = threading.Lock()
        self.near: Callable[[], list[str]] = list  # the names around right now

    def _hints(self) -> str:
        try:
            near = self.near()
        except Exception:  # a help, never a reason to fail
            near = []
        return ", ".join(dict.fromkeys([*FEW, *near]))

    def _read(self, audio) -> str:
        with self._lock, _hushed():
            stream = self._rec.create_stream()
            hints = self._hints()
            if hasattr(stream, "set_option"):
                stream.set_option("hotwords", hints)
            stream.accept_waveform(16000, audio[-LONGEST:])
            self._rec.decode_stream(stream)
            text = stream.result.text.strip()
        # On noise the model reads out the names it was given. That is not something anybody said.
        return "" if recited(text, tuple(hints.split(", "))) else text

    def start(self, pieces: list) -> Future:
        import numpy as np

        return self._pool.submit(self._read, np.concatenate(pieces))
