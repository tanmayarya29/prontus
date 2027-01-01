# ruff: noqa: E501
"""Learning how the owner is misheard, and the ear online for what stays unclear."""

import base64
import http.server
import io
import json
import os
import threading
import wave

import numpy as np
import pytest

from prontus.accent import Accent
from prontus.online import Online, doubtful
from prontus.planners.base import Ask, render
from prontus.types import Snapshot


def test_it_learns_a_slip_after_the_second_time(tmp_path, monkeypatch):
    monkeypatch.setattr("prontus.careful._everyday", frozenset)  # macOS lists "van" as a word, and other systems have no list
    a = Accent(tmp_path / "accent.json")
    assert a.learn("Open van note", "Open OneNote") and a.fix("open van note now") == "open van note now"
    a.learn("open van note and draw", "open OneNote and draw")
    assert a.fix("open van note now") == "open OneNote now"
    assert Accent(tmp_path / "accent.json").fix("Van note kholo") == "OneNote kholo"
    a.forget()
    assert a.fix("open van note") == "open van note" and not (tmp_path / "accent.json").exists()


def test_reading_aloud_counts_at_once():
    a = Accent()
    a.learn("youtube pe arijeet ka gana chalao aur volium thora kham karo", "YouTube pe Arijit ka gaana chalao aur volume thoda kam karo", sure=True)
    assert a.fix("volium kam karo") == "volume kam karo" and a.fix("arijeet ke gaane") == "Arijit ke gaane"


@pytest.mark.parametrize(("heard", "meant"), [("open the door", "close all windows"), ("play it", "pay it"), ("go do it", "go to it"), ("open notes", "Open Notes")])
def test_everyday_words_and_other_sentences_are_left_alone(heard, meant):
    a = Accent()
    a.learn(heard, meant, sure=True)
    assert a.fix(heard) == heard


def test_when_another_ear_is_worth_it():
    def no(text):
        return False

    assert doubtful("Draw me do the", "Draw me, do the moon", "Draw me, do the moon", no) or doubtful("dro doremon", "Draw me, do the moon", "Draw me, do the moon", no)
    assert doubtful("", "Open notes", "Open notes", no) and doubtful("rahul ko", "Rahul, 죽 메시지", "rahul ko", no)
    assert not doubtful("open notes", "Open Notes.", "Open Notes", no) and not doubtful("opn nots", "Open notes", "open notes", lambda t: True)


class Google(http.server.BaseHTTPRequestHandler):
    got, answer, code = [], "Draw me Doraemon.", 200

    def do_POST(self):  # noqa: N802
        type(self).got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(self.code)
        self.end_headers()
        self.wfile.write(json.dumps({"candidates": [{"content": {"parts": [{"text": self.answer}]}}]}).encode())

    def log_message(self, *a): ...


@pytest.fixture
def google():
    Google.got, Google.code, Google.answer = [], 200, "Draw me Doraemon."
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/{{}}:generateContent"
    s.shutdown()


def test_it_gets_the_phrase_and_what_is_around_it(google):
    one = Online(lambda: "k", "m", around=lambda: {"front": "Notes: Sketch", "names": ["Doraemon"], "before": "open notes"}, url=google)
    assert one.start(np.ones(1600, np.float32) * 0.1, "dro me do the", "Draw me, do the moon").result(5) == "Draw me Doraemon"
    sound, words = Google.got[0]["contents"][0]["parts"]
    with wave.open(io.BytesIO(base64.b64decode(sound["inlineData"]["data"]))) as w:
        assert (w.getframerate(), w.getnframes()) == (16000, 1600)
    assert "Doraemon" in words["text"] and "open notes" in words["text"] and "do the moon" in words["text"]
    Google.answer = "-"
    assert one.read(np.zeros(1600, np.float32), "a", "b") == ""


def test_it_rests_when_the_limit_is_used_up(google):
    Google.code = 429
    one = Online(lambda: "k", "m", url=google)
    assert one.read(np.zeros(1600, np.float32), "a", "b") == "" and not one.awake
    one.read(np.zeros(1600, np.float32), "a", "b")
    assert len(Google.got) == 1


def test_the_model_hears_the_other_reading_too():
    text = render(Ask("Draw me, do the moon", Snapshot("Notes"), also=["draw me doremon"]))
    assert "may be misheard" in text and "draw me doremon" in text


def test_a_note_for_one_app_stays_in_that_app():
    from prontus.memory import Memory

    m = Memory()
    assert m.command("In Mail, always sign with Best, Asha").startswith("In Mail I will")
    assert m.command("remember in Google Chrome open links in a new tab") and m.command("remember that my manager is Priya")
    assert m.about("reply to this", app="Mail Inbox") == ["In Mail: always sign with Best, Asha", "my manager is Priya"]
    assert m.about("open the page", app="Notes") == ["my manager is Priya"]
    assert m.command("In Mail, reply to Rahul") is None


def test_a_dry_run_touches_nothing(mac, script):
    from prontus.engine import Engine
    from prontus.planners.base import End
    from prontus.types import Step

    shown = []
    planner = script([Step("click", label="Export", role="button"), Step("press", keys="return"), End("done")])
    result = Engine(mac, planner, on_target=lambda step, rect: shown.append(step.text)).run("dry run: export this for the printer")
    assert result.ok and mac.log == [] and "1. Click" in result.message and shown == ["Click “Export”"]


def test_play_is_play_when_youtube_follows():
    from prontus.careful import mended

    assert mended("haille tum mile on youtube") == "Play tum mile on youtube" and mended("Lay the table") == "Lay the table"


def test_memory_and_lessons_hardening(tmp_path):
    import stat

    from prontus.memory import LIMIT, Lessons, Memory

    mem = Memory(tmp_path / "memory.md")
    assert mem.command("remember in mail always sign with Asha").startswith("In mail I will")
    assert mem.about("open inbox", app="Gmail") == []
    assert mem.about("reply", app="Mail") == ["In mail: always sign with Asha"]
    assert "do not keep" in mem.add("my key is AIzaSyD1234567890abcdefghij")
    assert "do not keep" in mem.add("token xoxb-123456789012-abcdefghijkl")
    assert os.name == "nt" or stat.S_IMODE((tmp_path / "memory.md").stat().st_mode) == 0o600  # Windows has no mode bits

    lessons = Lessons(tmp_path / "lessons.json")
    lessons.rate("open chrome", False)
    assert lessons.went_wrong("open chrome")
    assert not lessons.went_wrong("close chrome")
    for i in range(LIMIT + 10):
        lessons.teach(f"phrase {i}", f"open Notes {i}")
    assert len(lessons.taught) == LIMIT
    assert os.name == "nt" or stat.S_IMODE((tmp_path / "lessons.json").stat().st_mode) == 0o600


def test_history_redacts_secrets_in_requests_and_replies(tmp_path):
    from prontus.history import History
    from prontus.types import Result

    h = History(tmp_path / "history.jsonl")
    h.add("use key AIzaSyD1234567890abcdefghij", Result(True, "answer", "ok"))
    assert h.rows == []
    h.add("show config", Result(True, "answer", "token is sk-1234567890abcdef"))
    assert len(h.rows) == 1 and h.rows[0]["reply"] == "[redacted]"


def test_guide_keeps_window_menus_and_filters_generic_how(tmp_path):
    import stat

    from prontus.guide import Guide

    g = Guide(tmp_path)
    g.learn("Safari", [("Tile Window to Left", "Window", ""), ("secret.com", "History", ""), ("Recent Item", "Open Recent", "")])
    names = [n for n, _, _ in g.commands("Safari")]
    assert "Tile Window to Left" in names and "secret.com" not in names and "Recent Item" not in names
    saved = list(tmp_path.iterdir())[0]
    assert os.name == "nt" or stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert "cmd+shift+5" in g.about("Notes", "how do I record my screen")
    assert "On a Mac:" not in g.about("Notes", "move this window")


def test_match_blocks_riskier_suffix_buttons():
    from prontus.match import find
    from prontus.types import Element

    assert find("save", [Element(0, "button", "Save As")])[0] is None
    assert find("delete", [Element(0, "button", "Delete Permanently")])[0] is None
    assert find("send", [Element(0, "button", "Send Later")])[0] is None


def test_mac_chord_supports_plus_key():
    import sys

    if sys.platform != "darwin":
        return
    from prontus.backends.mac import _chord

    flags, code = _chord("ctrl+alt++")
    assert flags != 0 and code == 24
