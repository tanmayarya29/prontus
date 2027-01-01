# ruff: noqa: E501 (one phrase per line)
"""How well and how fast it hears, measured on this Mac: prontus test --voice

macOS speaks everyday requests with its Indian voices, in silence and into files. They go through the same ears as the microphone
does, at the speed of speech. Counted are the words that came out wrong and the time from the last sound to the finished request.
"""

from __future__ import annotations

import queue
import re
import statistics
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

PHRASES = [  # voice, what is said, what should be written
    ("Rishi", "Open Google Chrome", ""), ("Rishi", "Close the current tab", ""), ("Rishi", "Pause the YouTube video", ""), ("Rishi", "Play tum mile on YouTube", ""),
    ("Rishi", "Click on settings", ""), ("Rishi", "Open V S Code", "open vs code"), ("Rishi", "Format the code", ""), ("Rishi", "Send this message", ""), ("Rishi", "Scroll down", ""),
    ("Rishi", "Remind me to call the bank at five", ""), ("Rishi", "Write a binary search program in Python", ""), ("Rishi", "Search for wireless headphones on Amazon", ""),
    ("Rishi", "Go to LinkedIn and open my messages", ""), ("Rishi", "What is on my screen", ""), ("Rishi", "Summarize this page and send it to Rahul", ""),
    ("Lekha", "आज का मौसम कैसा है", "aaj ka mausam kaisa hai"), ("Lekha", "वॉल्यूम थोड़ा कम करो", "volume thoda kam karo"), ("Lekha", "यूट्यूब खोलो और अरिजीत के गाने चलाओ", "youtube kholo aur arijit ke gaane chalao"),
    ("Lekha", "राहुल को मैसेज करो कि मैं लेट हो जाऊंगा", "rahul ko message karo ki main late ho jaunga"), ("Lekha", "डाउनलोड्स फोल्डर खोलो", "downloads folder kholo"),
]
_SAME = {"5": "five", "summarise": "summarize", "gane": "gaane", "msg": "message"}


def _words(text: str) -> list[str]:
    return [_SAME.get(w, w) for w in re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()]


def speak(voice: str, text: str, folder: str):
    import numpy as np

    path = Path(folder) / "x.wav"
    subprocess.run(["/usr/bin/say", "-v", voice, "-o", str(path), "--data-format=LEI16@16000", text], check=True, timeout=30, capture_output=True)
    with wave.open(str(path)) as f:
        sound = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768
    loud = np.flatnonzero(np.abs(sound) > 0.01)  # without the silence before and after, so that the time is honest
    return sound[loud[0]:loud[-1]] if len(loud) else sound


def run(home: Path, language: str, silence: float, is_quick, names: list[str], second: bool = True, show=print) -> dict:
    import numpy as np
    from rapidfuzz.distance import Levenshtein

    from prontus import careful, voice

    got: queue.Queue = queue.Queue()
    ear = voice.Listener(voice.make_recognizer(home, language), on_partial=lambda t: None, on_final=lambda t: got.put((time.monotonic(), t)), is_quick=is_quick,
                         silence=silence, language=language, names=names)
    if second and careful.installed(home):
        ear.careful = careful.Careful(home, names)
    room, rows = np.random.default_rng(0), []
    begins: list[float] = []  # when the words were known, and a model could begin
    ear.on_pause = lambda text: begins.append(time.monotonic()) if text else None
    ear._on.set()
    ear._deaf = lambda: ""  # the sound is put in by hand, so no microphone can have gone quiet
    threading.Thread(target=ear._listen, daemon=True).start()
    with tempfile.TemporaryDirectory() as folder:
        for name, text, want in PHRASES:
            try:
                sound = speak(name, text, folder)
            except (subprocess.SubprocessError, OSError):
                show(f"  skipped, no voice called {name}: {text}")
                continue
            sound = np.concatenate([np.zeros(8000, np.float32), sound, np.zeros(16000 * 5, np.float32)])
            sound = (sound + room.normal(0, 0.0015, len(sound))).astype(np.float32)
            over = (len(sound) - 16000 * 5) / 16000
            start, answer = time.monotonic(), None
            begins.clear()
            for i in range(0, len(sound) - 640, 640):
                time.sleep(max(0.0, start + i / 16000 - time.monotonic()))
                ear._audio.put(sound[i:i + 640])
                if not got.empty():
                    answer = got.get()
                    break
            at, heard = answer or (start + over + 5, "")
            wanted = _words(want or text)
            wrong = Levenshtein.distance(wanted, _words(heard))
            rows.append({"wrong": wrong, "words": len(wanted), "ms": round((at - start - over) * 1000),
                         "begins": round((min([*begins[-1:], at]) - start - over) * 1000), "said": want or text, "heard": heard, "ears": list(ear.both)})
            show(f"  {'ok  ' if not wrong else 'miss'}  {rows[-1]['ms']:5d} ms  {want or text}" + (f"   -> {heard}" if wrong else ""))
            while not ear._audio.empty():
                ear._audio.get_nowait()
            time.sleep(0.4)
            while not got.empty():
                got.get()
    ear._on.clear()
    right, times = sum(not r["wrong"] for r in rows), [r["ms"] for r in rows]
    begin = round(statistics.median(r["begins"] for r in rows)) if rows else 0
    return {"begins_ms": begin, "right": right, "total": len(rows), "word_errors": round(sum(r["wrong"] for r in rows) / max(1, sum(r["words"] for r in rows)), 3),
            "typical_ms": round(statistics.median(times)) if times else 0, "slowest_ms": max(times, default=0), "rows": rows}
