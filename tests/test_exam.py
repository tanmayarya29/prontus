"""The wide test, and everything it leans on. The part that needs a model runs on the owner's Mac: prontus test."""

import re

import pytest

from prontus import exam
from prontus.answers import Answers
from prontus.correct import Corrector
from prontus.engine import Engine
from prontus.guide import Guide
from prontus.hindi import negated, refused, to_english
from prontus.history import History
from prontus.machine import Machine
from prontus.memory import Lessons
from prontus.personal import Me, reminder, spoken, when
from prontus.planners.auto import Auto
from prontus.planners.base import Ask, End, PlannerError, render, to_step
from prontus.recall import Recall
from prontus.safety import Verdict, judge
from prontus.system import check, describe, parse
from prontus.types import Element, Snapshot, Step


@pytest.mark.parametrize("case", [c for c in exam.CASES if c.instant], ids=lambda c: c.say)
def test_everyday_requests_need_no_model(case):
    row = exam.run(None, [case]).rows[0]
    assert row["ok"], row


def test_the_test_can_fail():
    assert not exam.run(None, [exam.Case("x", "open notes", exam.did("open Slack"), instant=True)]).passed


# ---- autocorrect

@pytest.mark.parametrize("said, did", [
    ("opun notes", "open Notes"), ("sreenshot", "system screenshot"), ("scrol donw", "scroll down"), ("chorme kholo", "open Google Chrome"),
    ("vloume kam karo", "system volume down"), ("mute teh sound", "system mute"), ("cick export", "click Export"),
])
def test_slips_are_put_right(said, did):
    mac = exam.world()
    assert Engine(mac).run(said).ok and mac.log[-1] == did


@pytest.mark.parametrize("said", ["share this", "call mummy", "next", "close the deal with ravi", "shave", "start the car"])
def test_real_words_are_not_corrected_into_commands(said):
    mac = exam.world()
    Engine(mac).run(said)
    assert mac.log == []


def test_the_owners_own_text_is_never_corrected():
    fix = Corrector(["Notes"]).fix
    assert fix("serch youtube for lofi beets") == "search youtube for lofi beets"
    assert fix("type helo wrold") is None


# ---- do not

@pytest.mark.parametrize("said", ["chrome mat kholo", "don't open notes", "type mat karo", "send mat karo", "क्रोम मत खोलो", "do not delete it"])
def test_do_not_means_nothing_happens(said):
    mac = exam.world()
    result = Engine(mac).run(said)
    assert result.ok and mac.log == [] and refused(said)


def test_a_do_not_inside_a_longer_request_goes_to_a_model(script, done):
    planner = script([done])
    Engine(exam.world(), planner).run("open mail but don't send anything")
    assert planner.asks and negated("open mail but don't send anything")
    assert not refused("do not disturb settings") or to_english("x") is None


# ---- learning

def test_a_taught_command_runs_and_can_be_forgotten(tmp_path):
    mac, lessons = exam.world(), Lessons(tmp_path / "lessons.json")
    engine = Engine(mac, lessons=lessons)
    assert "Learned" in engine.run("when I say good night, turn on dark mode and mute").message
    assert engine.run("Good night!").ok and mac.log == ["system dark on", "system mute"]
    assert Lessons(tmp_path / "lessons.json").means("good night") and (tmp_path / "lessons.json").stat().st_mode & 0o777 == 0o600
    engine.run("forget the command good night")
    assert lessons.means("good night") is None


def test_a_correction_is_remembered():
    mac = exam.world()
    engine = Engine(mac)
    assert not engine.run("open the flux thing").ok
    engine.run("no, I meant open slack")
    mac.log.clear()
    engine.run("open the flux thing")
    assert mac.log == ["open Slack"]


def test_a_taught_command_still_asks_before_something_risky():
    mac, asked = exam.world(), []
    engine = Engine(mac, confirm=lambda reason, step: asked.append(reason) or False)
    engine.lessons.teach("clean up", "empty the trash")
    engine.run("clean up")
    assert asked and "press cmd+shift+delete" not in mac.log


def test_wrong_is_not_repeated_and_goes_to_the_stronger_model(script, done):
    store, planner = Recall(":memory:"), script([Step("press", keys="down"), done], [done])
    engine = Engine(exam.world(), planner, store)
    engine.run("get to the part i always want")
    assert store.all()
    engine.run("that's wrong")
    assert not store.all() and engine.history.rows[-2]["good"] is False
    engine.run("get to the part i always want")
    assert planner.asks[-1].hard


def test_do_it_again():
    mac = exam.world()
    engine = Engine(mac)
    engine.run("volume up")
    engine.run("do it again")
    engine.run("phir se karo")
    assert mac.log == ["system volume up"] * 3


def test_history_keeps_no_secrets_and_can_be_off(tmp_path):
    engine = Engine(exam.world(), history=History(tmp_path / "h.jsonl"))
    for said in ("volume up", "type my password is hunter2", "remember that my card is 4111 1111 1111 1111"):
        engine.run(said)
    text = re.sub(r'"at": \d+', "", (tmp_path / "h.jsonl").read_text())  # the time of day can spell 4111 by itself
    assert "volume up" in text and "hunter2" not in text and "4111" not in text and (tmp_path / "h.jsonl").stat().st_mode & 0o777 == 0o600
    engine.history.on = False
    engine.run("volume down")
    assert len(History(tmp_path / "h.jsonl").rows) == 1
    engine.history.clear()
    assert (tmp_path / "h.jsonl").read_text() == ""


# ---- steering, stopping, asking

def test_more_words_steer_the_running_task(mac, done):
    class Slow:
        asks = []

        def plan(self, ask):
            self.asks.append(ask)
            if len(self.asks) == 1:
                yield Step("press", keys="down")
                yield Step("press", keys="up")
            yield done

        def warm(self): ...
        def close(self): ...

    engine, real = Engine(mac, Slow()), mac.perform

    def perform(step, element):
        real(step, element)
        if step.keys == "down":
            assert engine.add("no, the red one")

    mac.perform = perform
    assert engine.run("find the one that i was looking at yesterday evening").ok
    assert mac.log == ["press down"] and "no, the red one" in render(Slow.asks[1])
    assert not engine.add("nothing is running")


def test_stop_ends_an_open_question(mac):
    import threading
    import time

    closed, engine = [], None

    def ask(reason, step):
        engine.stop()
        time.sleep(3)
        return True

    engine = Engine(mac, confirm=ask)
    engine.withdraw = lambda: closed.append(1)
    mac.front = mac._apps["Mail"]
    began = time.monotonic()
    assert not engine.run("click send").ok and time.monotonic() - began < 1 and closed and mac.log == []
    assert threading.active_count() < 50


def test_opening_an_app_that_never_appears_is_not_called_done(mac, monkeypatch):
    monkeypatch.setattr("prontus.engine.LAUNCH", 0.2)
    mac.launch_delay = 60
    assert not Engine(mac).run("open Safari").ok


def test_the_pointer_hears_of_every_step_and_is_never_sent_to_a_made_up_place(mac):
    seen = []
    engine = Engine(mac, on_target=lambda step, rect: seen.append((step.kind, rect)))
    engine.run("open notes and type hello")
    engine.run("volume up")
    assert [kind for kind, _ in seen] == ["open", "type", "system"] and seen[0][1] is None and seen[2][1] is None


# ---- models

class Model:
    sees = True

    def __init__(self, name, *rounds):
        self.name, self.rounds, self.asks = name, list(rounds), []

    def plan(self, ask):
        self.asks.append(ask)
        for item in self.rounds.pop(0):
            if isinstance(item, Exception):
                raise item
            yield item

    def warm(self): ...
    def close(self): ...


def test_easy_requests_stay_local_and_hard_ones_do_not(done):
    snap = Snapshot("Notes")
    easy, strong = Model("local", [Step("press", keys="up"), done]), Model("Claude", [End("done", "Hi")])
    auto = Auto(easy, strong, battery=lambda: False)
    list(auto.plan(Ask("sort this out", snap)))
    assert auto.used == "local" and not strong.asks
    list(auto.plan(Ask("write a kind reply to Priya", snap)))
    assert auto.used == "Claude"


def test_the_stronger_one_takes_over_when_the_first_is_stuck_or_down():
    snap = Snapshot("Notes")
    for first in ([End("ask", "What?")], [PlannerError("could not be read")]):
        strong = Model("Claude", [End("done", "Here")])
        assert [x.say for x in Auto(Model("local", first), strong, battery=lambda: False).plan(Ask("sort this out", snap))] == ["Here"]


def test_the_local_one_takes_over_when_the_stronger_one_has_no_quota():
    auto = Auto(Model("local", [End("done", "ok")], [End("done", "ok")]), Model("Claude", [PlannerError("The free limit is used up")]))
    assert list(auto.plan(Ask("write a poem", Snapshot("Notes"))))[0].say == "ok"
    list(auto.plan(Ask("write a poem", Snapshot("Notes"))))  # and it is not asked again straight away
    assert len(auto.strong.asks) == 1


def test_an_answer_that_has_begun_is_never_given_to_the_other_model():
    auto = Auto(Model("local", [Step("press", keys="up"), PlannerError("broke")]), Model("Claude", [End("done")]), battery=lambda: False)
    with pytest.raises(PlannerError):
        list(auto.plan(Ask("sort this out", Snapshot("Notes"))))
    assert not auto.strong.asks


def test_a_busy_window_goes_to_the_faster_reader():
    full = Snapshot("Mail", elements=[Element(i, "button", f"Item {i}") for i in range(60)])
    assert Auto.hard(Ask("sort this out", full)) and not Auto.hard(Ask("sort this out", Snapshot("Mail")))


def test_typing_into_a_numbered_field_clicks_it_first():
    from prontus.planners.base import StepStream

    snap = Snapshot("Form", elements=[Element(0, "field", "Name"), Element(1, "field", "City")])
    steps = list(StepStream(Ask("city Pune", snap)).feed('{"steps":[{"do":"type","id":1,"text":"Pune"}]'))
    assert [(s.kind, s.label or s.text) for s in steps] == [("click", "City"), ("type", "Pune")]


def test_it_is_told_which_language_to_answer_in():
    snap = Snapshot("Notes")
    assert "Answer in English." in render(Ask("what is this", snap)) and "Hinglish" in render(Ask("yeh kya hai", snap))
    for said in ("quelle heure est-il à Paris", "¿qué dice esta página?", "এই পাতায় কী লেখা আছে", "このページを要約して"):
        assert "Answer in the same language as the request" in render(Ask(said, snap)), said
    assert "in Devanagari" in render(Ask("हे पान काय सांगते", snap))


def test_without_a_model_it_says_one_is_needed():
    for said, words in (("reply that Friday works", "needs a model"), ("is mail ka reply likho", "model chahiye")):
        mac = exam.world()
        mac.front = mac._apps["Mail"]
        result = Engine(mac, None, confirm=lambda *a: False).run(said)
        assert not result.ok and words in result.message, result.message


@pytest.mark.parametrize("said, words", [("date kya hai", "hai."), ("kya date hai", "hai."), ("aaj konsa din hai", "hai."), ("तारीख क्या है", "hai."), ("timer lagao 5 minute ka", "")])
def test_everyday_hinglish_needs_no_model(said, words):
    mac = exam.world()
    result = Engine(mac, None, confirm=lambda *a: False).run(said)
    assert result.ok and words in result.message, result.message
    assert mac.log == (["system timer 300"] if "timer" in said else [])


def test_offline_means_no_helper():
    from prontus import planners
    from prontus.config import Config

    assert type(planners.make(Config(helper="groq", offline=True))).__name__ == "Ollama"
    assert type(planners.make(Config(helper="claude-code", offline=False))).__name__ == "Auto"


# ---- what it knows

def test_it_knows_what_is_installed():
    m = Machine(["Google Chrome", "Safari", "Spotify", "Claude", "Codex Computer Use"], "Safari", {"claude": "x"})
    assert m.meant("my browser") == "Safari" and m.of("browser") == ["Safari", "Google Chrome"]
    assert m.ai == ["Claude", "Claude Code", "Codex"] and "Spotify" in m.about()
    say = Answers("Glide", m).reply
    assert "Codex" in say("which AI tools do I have") and "Yes" in say("do I have claude code") and "432" in say("18% of 2400")
    assert say("open notes") is None and say("time to go") is None


def test_menus_are_learned_once_without_private_ones(tmp_path):
    guide = Guide(tmp_path)
    guide.learn("Pixelmator Pro", [("Export…", "File", "cmd+alt+e"), ("secret-plan.pxd", "Open Recent", ""), ("bank.com", "History", "")])
    again = Guide(tmp_path)
    assert again.commands("Pixelmator Pro") == [("Export…", "File", "cmd+alt+e")]
    assert "cmd+alt+e" in again.about("Pixelmator Pro", "export this picture") and "bank" not in str(list(tmp_path.iterdir())[0].read_text())
    assert "cmd+shift+5" in Guide().about("Notes", "how do I record my screen")


def test_the_model_is_told_who_the_owner_is(mac, script, done):
    planner = script([done])
    Engine(mac, planner, me=Me("Asha", "Designer in Pune", "short, no fuss", "Thanks, A")).run("write a note to the team about friday")
    text = render(planner.asks[0])
    assert "Asha" in text and "short, no fuss" in text and "first person" in text


# ---- the Mac's own controls

@pytest.mark.parametrize("said, command", [
    ("turn the volume up", "volume up"), ("volume 40", "volume 40"), ("set a timer for 5 minutes", "timer 300"), ("turn off wifi", "wifi off"),
    ("open my downloads", "folder downloads"), ("open bluetooth settings", "settings bluetooth"), ("volume 400", None), ("play with the kids", None),
])
def test_mac_controls(said, command):
    assert parse(said) == command


def test_only_listed_controls_exist():
    assert check("volume 101") is None and check("rm -rf") is None and check("folder ../secret") is None and check("timer 999999") is None
    with pytest.raises(PlannerError):
        to_step({"do": "system", "text": "erase disk"}, Ask("x", Snapshot("Notes")))
    assert "Timer".lower() in describe("timer 300").lower()


def test_restarting_always_asks():
    for command in ("restart", "shut down", "log out"):
        assert judge(Step("system", text=command), None, Snapshot("Notes"), command, False).verdict is Verdict.CONFIRM


@pytest.mark.parametrize("label, verdict", [("भेजें", "confirm"), ("हटाएं", "confirm"), ("送信", "confirm"), ("वापस", "allow"), ("Save", "allow")])
def test_buttons_in_other_scripts_are_not_waved_through(label, verdict):
    e = Element(0, "button", label)
    assert judge(Step("click", label=label), e, Snapshot("Notes", elements=[e]), "", True).verdict is Verdict(verdict)


# ---- times

def test_times_in_plain_words():
    from datetime import datetime

    now = datetime(2026, 12, 24, 16, 20)
    for text, moment, rest in (("call the bank at 5", (24, 17, 0), "call the bank"), ("bijli ka bill kal subah 9 baje", (25, 9, 0), "bijli ka bill"),
                               ("tea in 20 minutes", (24, 16, 40), "tea"), ("pay rent on monday evening", (28, 18, 0), "pay rent")):
        found, left = when(text, now)
        assert (found.day, found.hour, found.minute) == moment and left == rest
    assert when("buy milk", now) == (None, "buy milk") and spoken(datetime(2026, 12, 25, 9), now) == "tomorrow at 9 AM"
    assert reminder("remind me to call the bank at 5")[0] == "call the bank"


def test_a_model_cannot_put_things_in_the_calendar_without_a_yes():
    step = to_step({"do": "event", "text": "Lunch", "when": "2099-01-01 13:00"}, Ask("x", Snapshot("Notes")))
    assert judge(step, None, Snapshot("Notes"), "", True).verdict is Verdict.CONFIRM
    with pytest.raises(PlannerError):
        to_step({"do": "event", "text": "Lunch", "when": "whenever"}, Ask("x", Snapshot("Notes")))


def test_a_web_app_that_shows_up_as_its_browser_counts_as_open(mac):
    real = mac.perform
    mac.perform = lambda step, element: real(step.with_(text="Google Chrome") if step.text == "YouTube" else step, element)
    mac._apps["YouTube"] = mac._apps["Notes"]
    mac.shown_as = lambda name: "Google Chrome" if name == "YouTube" else ""
    import time

    began = time.monotonic()
    assert Engine(mac).run("open YouTube").ok and time.monotonic() - began < 1


def test_a_how_question_is_explained_and_never_done(script):
    mac = exam.world()
    engine = Engine(mac, script([Step("press", keys="cmd+q"), End("done", "Press cmd+option+escape")]))
    assert engine.run("chrome has frozen, how do I force it to quit").message and mac.log == []


def test_a_whatsapp_message_is_written_but_not_sent():
    mac = exam.world()
    from prontus.skills import Skills

    assert Engine(mac, skills=Skills()).run("whatsapp pe mummy ko likho ki main late aaunga").ok
    assert mac.log[-1] == "type main late aaunga" and "press return" in mac.log[-2]
