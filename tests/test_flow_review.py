"""What the review of the request flow found: waiting for the stronger model, times of day, writing versus typing,
and Stop while a picture is being drawn."""

import threading
import time

import pytest

from prontus import system
from prontus.engine import Engine
from prontus.exam import world
from prontus.hindi import to_english
from prontus.painter import Painter
from prontus.planners.auto import Auto
from prontus.planners.base import Ask, End
from prontus.reflex import Reflex
from prontus.turn import once
from prontus.types import Snapshot


class Slow:
    sees = True

    def __init__(self, name, wait):
        self.name, self.wait = name, wait

    def plan(self, ask):
        time.sleep(self.wait)
        yield End("done", self.name)

    def warm(self): ...
    def close(self): ...


def test_a_hard_request_waits_for_the_stronger_model_to_begin():
    auto = Auto(Slow("local", 0.05), Slow("Claude", 1.4), fast=[Slow("Gemini", 0.05)], battery=lambda: False)
    assert [x.say for x in auto.plan(Ask("write a kind reply to Priya", Snapshot("Notes")))] == ["Claude"]


def test_an_easy_request_does_not_wait():
    auto = Auto(Slow("local", 1.4), Slow("Claude", 1.4), fast=[Slow("Gemini", 0.05)], battery=lambda: False)
    auto._wait[id(auto.quick)] = 0.1  # the model on this Mac has been the quickest, so it goes first
    assert [x.say for x in auto.plan(Ask("sort this out", Snapshot("Notes")))] == ["Gemini"]


@pytest.mark.parametrize("said, meant", [
    ("raat 12 baje alarm laga do", "set an alarm for 12 am"),
    ("raat 2 baje alarm laga do", "set an alarm for 2 am"),
    ("raat 9 baje alarm laga do", "set an alarm for 9 pm"),
    ("dopahar 12 baje alarm laga do", "set an alarm for 12 pm"),
    ("kal shaam 5 baje alarm laga do", "set an alarm for 5 pm tomorrow"),
    ("kal 11 baje alarm laga do", "set an alarm for 11 tomorrow"),
])
def test_hindi_times(said, meant):
    assert to_english(said, []) == meant


def _at(monkeypatch, hour):
    now = time.struct_time((2027, 1, 5, hour, 0, 0, 1, 5, 0))
    monkeypatch.setattr(system.time, "localtime", lambda *a: now)


def test_tomorrow_never_rings_today(monkeypatch):
    _at(monkeypatch, 10)
    assert system.parse("set an alarm for 5 pm tomorrow") is None  # more than a day away, which a timer cannot do
    assert system.parse("set an alarm for 9 am tomorrow") == f"timer {23 * 3600}"
    assert system.parse("wake me at 6 tomorrow") == f"timer {20 * 3600}"
    assert system.parse("set an alarm for 5 pm") == f"timer {7 * 3600}"


@pytest.mark.parametrize("said", [
    "type a short email to my boss saying I'm sick", "type an apology to Ravi", "play my latest voice memo",
    "play the recording", "play a game", "play chess",
])
def test_not_taken_without_a_model(said):
    assert Reflex(["Notes", "Chess"]).parse(said, Snapshot("Notes")) is None


@pytest.mark.parametrize("said", ["type hello there", "type a message", "play tum hi ho", "play the beatles"])
def test_still_taken_without_a_model(said):
    assert Reflex(["Notes", "Chess"]).parse(said, Snapshot("Notes"))


def test_stop_ends_a_drawing_and_no_second_model_is_asked():
    started, asked = threading.Event(), []

    class Endless:
        def cancel(self):
            self.stopped.set()

        def __init__(self):
            self.stopped = threading.Event()

        def write(self, system, blocks, said):
            started.set()
            self.stopped.wait(5)
            raise OSError("killed")

    painter = Painter([Endless().write, lambda *a: asked.append(1) or "<svg/>"], render=lambda svg: b"")
    out = []
    worker = threading.Thread(target=lambda: out.append(painter.draw("draw a boat")))
    worker.start()
    assert started.wait(2)
    painter.cancel()
    worker.join(2)
    assert not worker.is_alive() and out == [""] and not asked


@pytest.mark.parametrize("held, words, shown", [(False, "what time is it", True), (True, "volume down", True), (False, "the match was great", False)])
def test_something_quick_said_aloud_beside_a_task(monkeypatch, held, words, shown):
    pytest.importorskip("AppKit")
    from types import SimpleNamespace

    from prontus import bar

    later, holds, answered = [], [], []
    monkeypatch.setattr(bar.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    engine = SimpleNamespace(task="find me headphones", held=held, hold=holds.append, add=lambda w: later.append(w) or True,
                             aside=lambda w: "Volume down" if "volume" in w else "",
                             answers=SimpleNamespace(reply=lambda w: "It is 10:00" if "time" in w else ""))
    me = SimpleNamespace(engine=engine, _listener=SimpleNamespace(speaker=True), sharing=SimpleNamespace(live=False, took=lambda w: None), status=SimpleNamespace(setStringValue_=lambda t: None),
                         _show_heard=lambda t: None, _show_aside=answered.append, _jobs=SimpleNamespace(put=later.append),
                         _try_aside=lambda w: "Volume down" if "volume" in w else "")
    me._aside_said = lambda *a: bar.Bar._aside_said(me, *a)
    bar.Bar._break_in(me, words, False)
    assert bool(answered) is shown and not later
    if shown:
        assert holds == []  # neither a pause they asked for nor the task is touched


@pytest.mark.parametrize("said, meant", [
    ("type karo mujhe ghar jana hai", "type “mujhe ghar jana hai”"),
    ("type karo ek baar aur", "type “ek baar aur”"),
    ("youtube pe tum se hi chalao", "search youtube for tum se hi"),
    ("rahul ko whatsapp pe message karo ki mujhe kal ek file chahiye", "message rahul on whatsapp saying mujhe kal ek file chahiye"),
    ("awaaz thodi kam karo", "volume down"),
    ("paanch minute ka timer lagao", "set a timer for 5 minutes"),
    ("subah saat baje ka alarm lagao", "set an alarm for 7 am"),
    ("is tab ko band karo", "close tab"),
])
def test_hinglish_keeps_their_words(said, meant):
    assert to_english(said, []) == meant


def test_hello_is_only_misheard_kholo_after_something_one_opens():
    from prontus.careful import mended

    assert mended("chrome hello") == "chrome kholo" and mended("youtube hello") == "youtube kholo"
    for said in ("play adele hello", "open hello", "reply with hello", "say hello"):
        assert mended(said) == said


def test_the_end_of_a_word_is_not_left_in_the_streaming_ear():
    pytest.importorskip("numpy")
    from prontus import voice

    live = voice._Live.__new__(voice._Live)
    fed, live.text = [], "volu"
    live.feed = lambda piece: fed.append(len(piece))
    live.rest = lambda how: None
    live._ear = type("Ear", (), {"_rec": type("R", (), {"is_ready": lambda self, s: False})()})()
    live._stream = None
    live.finish()
    assert sum(fed) >= voice.RATE // 2


@pytest.mark.parametrize("said, meant", [
    ("likho alarm teen baje", "type “alarm teen baje”"),
    ("ravi ko whatsapp pe message karo ki alarm teen baje ka hai", "message ravi on whatsapp saying alarm teen baje ka hai"),
    ("note bana do please doodh lana", "take a note doodh lana"),
])
def test_number_words_to_be_sent_or_typed_stay_as_said(said, meant):
    assert to_english(said, []) == meant


@pytest.mark.parametrize("said", ["type a message for you is waiting", "type a note to self", "type a reply to all is not needed"])
def test_literal_dictation_is_still_typed(said):
    assert Reflex([]).parse(said, Snapshot(""))[0].kind == "type"


@pytest.mark.parametrize(("heard", "meant"), [("open google chrome open google chrome", "open google chrome"), ("Open Chrome. Open Chrome.", "Open Chrome"),
                                             ("youtube kholo youtube kholo", "youtube kholo"), ("scroll down scroll down", "scroll down scroll down"),
                                             ("type hello hello", "type hello hello"), ("press tab, press tab", "press tab, press tab"),
                                             ("go to next tab, go to next tab", "go to next tab, go to next tab"),
                                             ("open new window open new window", "open new window open new window")])
def test_a_command_said_again_is_done_once(heard, meant):
    assert once(heard) == meant


class Diary:
    def __init__(self):
        self.kept = []

    def remind(self, what, moment):
        self.kept.append(what)
        return True


def test_a_reminder_passes_the_gate(monkeypatch):
    mac, asked = world(), []
    mac.diary = Diary()
    engine = Engine(mac, confirm=lambda why, step: asked.append(step.kind) or False)
    engine.confirm_all = True
    assert not engine.run("remind me to call mum").ok
    assert (asked, mac.diary.kept) == (["remind"], [])


def test_an_unexpected_fault_does_not_lose_the_request(monkeypatch):
    engine = Engine(world())
    monkeypatch.setattr(engine, "_run", lambda *a: (_ for _ in ()).throw(KeyError("private words")))
    result = engine.run("open notes")
    assert not result.ok and "KeyError" in result.message and "private" not in result.message


def test_an_old_stop_does_not_refuse_a_reminder():
    mac = world()
    mac.diary = Diary()
    engine = Engine(mac)
    engine.stop()
    assert engine.run("remind me to call mum").ok and mac.diary.kept == ["call mum"]
