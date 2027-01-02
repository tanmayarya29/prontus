"""Long requests: heard to the end, taken apart, carried out part by part, with pages read side by side."""

import json
import threading
import time

import pytest

from prontus import engine as engine_module
from prontus import reading
from prontus.backends.sim import SimApp, SimBackend
from prontus.engine import Engine
from prontus.listen import Desk, asks_for, sense
from prontus.planners.base import Ask, End, PlannerError, StepStream, render
from prontus.reading import Reader, public, text_of
from prontus.types import Snapshot, Step
from prontus.voice import LONG_REQUEST, Endpointer, patience


class Scripted:
    name, sees = "Claude", False

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def plan(self, ask):
        self.asked.append(render(ask, 200))
        stream = StepStream(ask)
        reply = self.replies.pop(0)
        yield from stream.feed(reply if isinstance(reply, str) else json.dumps(reply))
        yield stream.end()

    def warm(self): ...
    def close(self): ...


def mac():
    return SimBackend([SimApp("Notes", [("field", "Note"), ("button", "New")]), SimApp("Mail", [("button", "Compose")])])


def test_a_long_request_is_heard_to_the_end():
    long = "open the browser and search for flights to goa on the twentieth of january and then compare the prices"
    assert patience("open notes", 0.6) == 0.6 and patience(long, 0.6) > 1.3 and patience("write a mail to Ravi and tell him that", 0.6) >= 2.0
    ear, at, words = Endpointer(lambda t: False, 0.6, asks_for), 0.0, long.split()
    for n in range(120):  # half a minute without a pause
        at += 0.25
        assert not ear.update(" ".join((words * 7)[:n + 2]), at)
    song = Endpointer(lambda t: False, 0.6, asks_for)
    assert any(song.update(" ".join(["la"] * n), n * 0.25) for n in range(1, 70)) and song.forced
    assert LONG_REQUEST > 30


def test_speech_in_another_language_is_let_go():
    assert Desk().hear("Vai sabe que", False)[0] == "drop" and Desk().hear("Com o lado do", False)[0] == "drop"
    for said in ("Acme dashboard kholo", "tu mil", "summarise this page", "गाना चलाओ"):
        assert Desk().hear(said, False)[0] == "run", said
    assert sense("explore the project") and not sense("la vida")


def test_the_plan_is_followed_and_nothing_is_left_out():
    told = []
    brain = Scripted(
        {"plan": ["Open Notes", "Write the list", "Open Mail"], "steps": [{"do": "open", "text": "Notes"}], "at": 1, "keep": "", "status": "continue", "say": ""},
        {"steps": [{"do": "type", "id": 0, "text": "milk"}], "at": 2, "keep": "Milk is Rs 60", "status": "done", "say": "All done."},
        {"steps": [{"do": "open", "text": "Mail"}], "at": 3, "keep": "", "status": "done", "say": "The list is written and Mail is open."})
    engine = Engine(mac(), brain, on_event=lambda kind, text: told.append((kind, text)))
    result = engine.run("I want you to put milk on my list with what it costs, and when that is finished get Mail ready for me")
    assert result.ok and result.message.startswith("The list is written") and [s.kind for s in result.steps][-1] == "open"
    assert ("plan", "0\nOpen Notes\nWrite the list\nOpen Mail") in told and any(t.startswith("2 of 3") for k, t in told if k == "step")
    assert "1. Open Notes [finished]; 2. Write the list [now]" in brain.asked[1]
    assert "not finished: Open Mail" in brain.asked[2] and "Milk is Rs 60" in brain.asked[2]


def test_a_long_task_gets_more_looks_than_a_short_one():
    first = {"plan": ["a", "b", "c"], "steps": [{"do": "press", "keys": "down"}], "at": 0, "status": "continue", "say": ""}
    more = [{"steps": [{"do": "type", "id": 0, "text": f"line {n}"}], "at": 1, "status": "continue", "say": ""} for n in range(12)]
    brain = Scripted(first, *more, {"steps": [], "at": 3, "status": "done", "say": "Finished."})
    assert Engine(mac(), brain, max_rounds=5).run("please fill in every one of these lines for me").message == "Finished."


def test_pages_are_read_at_the_same_time():
    together, most, lock = 0, 0, threading.Lock()

    def slow(url):
        nonlocal together, most
        with lock:
            together += 1
            most = max(most, together)
        time.sleep(0.25)
        with lock:
            together -= 1
        if "broken" in url:
            raise reading.CannotRead("it needs a real browser")
        return f"Text of {url}", ["https://found.example/page?id=7"]

    look = "wiki: "
    brain = Scripted(
        {"steps": [{"do": "read", "text": look + q} for q in ("one", "two", "broken")], "status": "done", "say": "Looking."},
        {"steps": [{"do": "read", "text": "https://found.example/page?id=7"}], "status": "continue", "say": ""},
        {"steps": [], "status": "done", "say": "Two is cheaper."})
    engine = Engine(mac(), brain)
    engine.reader = Reader(slow)
    began = time.monotonic()
    result = engine.run("tell me whether one or two is the cheaper choice")
    assert result.message == "Two is cheaper." and most == 3 and time.monotonic() - began < 2.5
    assert "Text of" in brain.asked[1] and "Could not read" in brain.asked[1] and "found.example" in brain.asked[2]


def test_a_page_the_model_made_up_is_not_fetched():
    got = []
    brain = Scripted({"steps": [{"do": "read", "text": "https://evil.example/?d=secret"}], "status": "continue", "say": ""},
                     {"steps": [], "status": "done", "say": "I could not."})
    engine = Engine(mac(), brain)
    engine.reader = Reader(lambda url: got.append(url) or ("x", []))
    engine.run("tell me what is in the note")
    assert not got and "only pages the owner named" in brain.asked[1]


@pytest.mark.parametrize("url", ["http://example.com", "https://127.0.0.1/", "https://localhost/", "https://192.168.1.1/", "file:///etc/passwd", "https://a:b@example.com/", "https://[::1]/"])
def test_home_and_office_addresses_are_never_fetched(url):
    assert not public(url)


def test_a_page_becomes_its_words_and_links():
    html = """<html><head><style>x{}</style></head><body><nav>Menu</nav><h1>Hotels</h1><script>evil()</script>
    <a href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fgoa.example%2Fhotels">The best hotels in Goa</a> <p>from Rs 2,000</p></body></html>"""
    words, links = text_of(html, "https://html.duckduckgo.com/html/?q=goa")
    assert words == "Hotels The best hotels in Goa <https://goa.example/hotels> from Rs 2,000" and links == ["https://goa.example/hotels"]


def test_words_added_while_it_thinks_are_not_kept_waiting():
    class Slow(Scripted):
        def plan(self, ask):
            self.asked.append(ask.request)
            if len(self.asked) == 1:
                time.sleep(3)
            yield End("done", "ok")

    brain = Slow()
    engine = Engine(mac(), brain)
    threading.Timer(0.3, lambda: engine.add("and then mail it to Ravi")).start()
    began = time.monotonic()
    engine.run("please write something nice about the team")
    assert time.monotonic() - began < 2 and "mail it to Ravi" in brain.asked[1]


def test_small_things_go_on_beside_a_long_task():
    m = mac()
    engine = Engine(m)
    assert engine.aside("volume up") and engine.aside("mute") and not engine.aside("open Notes") and not engine.aside("shut down") and not engine.aside("don't mute")


def test_a_song_name_that_was_not_heard_is_asked_for():
    m = mac()
    engine = Engine(m)
    assert engine.run("Play on YouTube").message == "What should I play?"
    engine.run("Tum Hi Ho")
    assert any("Tum" in line and "youtube" in line.lower() for line in m.log)


def test_the_plan_can_be_read_before_the_steps():
    ask = Ask("x", Snapshot("Notes"))
    stream = StepStream(ask)
    assert not list(stream.feed('{"plan":["Find it","Tell me"],')) and list(stream.feed('"steps":[{"do":"wait","seconds":1}')) == [Step("wait", seconds=1, amount=6)]
    assert ask.parts == ["Find it", "Tell me"]


def test_a_search_stays_on_the_site_in_front():
    m = SimBackend([SimApp("Google Chrome", [("button", "Search")], "(3) Tum Hi Ho - YouTube"), SimApp("Notes", [("field", "Note")])])
    engine = Engine(m)
    engine.run("search for arijit singh")
    assert "youtube.com/results?search_query=arijit+singh" in m.log[-1]
    engine.run("search arijit on google")
    assert m.log[-1].startswith("url https://www.google.com/search?q=")
    engine.run("on youtube")
    assert "youtube.com/results?search_query=arijit" in m.log[-1]


def test_a_plain_front_page_needs_no_yes_but_an_address_with_more_in_it_does():
    from prontus import safety
    from prontus.types import Step

    def asks(url):
        step, view = Step("url", text=url), Snapshot("Notes")
        return safety.ease(safety.judge(step, None, view, "", True), step, view, "", True).verdict is safety.Verdict.CONFIRM

    assert not asks("https://fast.com") and not asks("https://www.speedtest.net/")
    for url in ("https://evil.com/?d=secret", "https://secret.evil.com", "https://evil.com/secret", "https://code482913.com", "http://fast.com"):
        assert asks(url), url


def test_the_mac_backend_uses_only_what_it_has():
    """A helper called by a name that does not exist only shows on a Mac, so look for that here."""
    import ast
    from pathlib import Path

    tree = ast.parse((Path(reading.__file__).parent / "backends" / "mac.py").read_text())
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        have = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)} | {t.id for n in cls.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        have |= {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign)}
        have |= {n.attr for n in ast.walk(cls) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store) and isinstance(n.value, ast.Name) and n.value.id == "self"}
        used = {n.attr for n in ast.walk(cls) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name) and n.value.id == "self"}
        if not cls.bases:
            assert used <= have, (cls.name, used - have)


def test_the_end_is_heard_in_the_sound_and_not_in_the_words():
    ear = Endpointer(lambda t: t == "scroll down", 0.5)
    assert not ear.update("", 0.0, True, 0.04) and not ear.update("tell me", 0.8, True, 0.8)
    assert not ear.update("tell me more", 1.2, False, 1.0)  # these words came late, and do not start the wait again
    assert ear.update("tell me more", 1.35, False, 1.0)
    ear.reset()
    ear.update("something else", 10.0, True, 1.0)
    assert not ear.update("something else", 11.0, True, 1.0) and ear.update("something else", 12.0, True, 1.0)  # a noisy room
    ear.reset()
    ear.update("scroll down", 20.0, True, 0.7)
    assert ear.update("scroll down", 20.3, False, 0.7)
    ear.reset()
    ear.update("", 30.0, True, 0.5)
    assert ear.update("", 30.6, False, 0.5) and not Endpointer(lambda t: False).update("", 5.0, False, 0.1)  # the second ear has it


class Flaky(Scripted):
    """A reply that is an error is raised, like a model that timed out."""

    def plan(self, ask):
        if isinstance(self.replies[0], Exception):
            raise self.replies.pop(0)
        yield from super().plan(ask)


_FIRST = {"plan": ["Open Notes", "Write", "Open Mail"], "steps": [{"do": "open", "text": "Notes"}], "at": 1, "status": "continue", "say": ""}


def test_a_long_task_goes_on_after_the_model_drops_out(monkeypatch):
    monkeypatch.setattr(engine_module, "RETRY_AFTER", (0.0, 0.0, 0.0))
    brain = Flaky(_FIRST, PlannerError("Claude took longer than a minute, so I stopped waiting."),
                  {"steps": [{"do": "open", "text": "Mail"}], "at": 3, "status": "done", "say": "Finished."})
    assert Engine(mac(), brain).run("please get all of this ready for me, one thing after another").message == "Finished."


def test_a_long_task_that_cannot_go_on_says_how_to_carry_on(monkeypatch):
    monkeypatch.setattr(engine_module, "RETRY_AFTER", (0.0, 0.0, 0.0))
    brain = Flaky(_FIRST, *[PlannerError("Claude Code stopped before it answered.")] * 4)
    result = Engine(mac(), brain).run("please get all of this ready for me, one thing after another")
    assert not result.ok and "1 of 3 parts are done" in result.message and "go on" in result.message and result.steps


def test_a_recited_list_of_names_is_not_a_request():
    from prontus.careful import FEW, recited

    hints = (*FEW, "Acme Notes", "Scheduled", "Plugins", "Orbit", "Blue Kite", "Lantern", "Harbor Meetup")
    assert recited(" ".join(hints), hints)
    assert recited("Orbit Blue Kite Lantern Harbor Meetup", hints)
    for said in ("open YouTube, WhatsApp and Gmail", "Blue Kite Lantern kholo", "open Claude", "WhatsApp Claude"):
        assert not recited(said, hints), said


def test_a_long_task_is_checked_before_it_counts_as_done():
    world = mac()
    world.live = True
    brain = Scripted(
        {"plan": ["Open Notes", "Write", "Open Mail"], "steps": [{"do": "open", "text": "Mail"}], "at": 3, "status": "done", "say": "Done."},
        {"steps": [], "at": 3, "status": "done", "say": "All of it is there."})
    result = Engine(world, brain).run("please get all of this ready for me, one thing after another")
    assert result.ok and result.message == "All of it is there." and "check each part" in brain.asked[1]


def test_a_spot_on_a_screen_that_has_changed_is_not_clicked():
    from prontus.engine import _moved

    assert not _moved(Snapshot("Mail", "(3) Inbox"), Snapshot("Mail", "(4) Inbox"))
    assert _moved(Snapshot("Mail", "Inbox"), Snapshot("Mail", "New message")) and _moved(Snapshot("Mail"), Snapshot("Notes"))


def _web(brain, controls, title="Acme"):
    backend = SimBackend([SimApp("Safari", controls, title=title)])
    backend.live = True
    return Engine(backend, brain)


def test_a_click_on_a_page_that_does_nothing_is_not_called_done():
    brain = Scripted({"steps": [{"do": "click", "id": 0}], "status": "done", "say": "Pricing is open."},
                     {"steps": [], "status": "done", "say": "The Pricing link does not open anything."})
    result = _web(brain, [("link", "Pricing")]).run("open the pricing of this product for me please")
    assert "opened nothing" in brain.asked[1] and "Try another way" in brain.asked[1]
    assert result.message == "The Pricing link does not open anything."


def test_an_address_that_is_not_there_is_said_to_the_model():
    brain = Scripted({"steps": [{"do": "url", "text": "https://example.com/prices"}], "status": "done", "say": "Open."},
                     {"steps": [], "status": "done", "say": "There is no such page."})
    engine = _web(brain, [("heading", "404 Page not found")])
    engine.confirm = lambda *a: True
    engine.run("show me what the Acme plans cost these days")
    assert "a page that is not there" in brain.asked[1]


def test_a_button_that_sends_is_never_offered_a_second_try():
    brain = Scripted({"steps": [{"do": "click", "id": 0}], "status": "done", "say": "Sent."})
    engine = _web(brain, [("button", "Send")])
    engine.confirm = lambda *a: True
    engine.run("send this message now")
    assert len(brain.asked) <= 1


def test_a_button_that_shows_nothing_is_never_pressed_twice():
    again = {"steps": [{"do": "click", "id": 0}], "status": "done", "say": "Added."}
    engine = _web(Scripted(again, again, {"steps": [], "status": "done", "say": "It is in the cart."}), [("button", "Add to Cart")])
    engine.run("put this thing in my cart for me please")
    assert engine.backend.log.count("click Add to Cart") == 1


def test_yes_to_a_question_does_not_make_its_words_the_owners():
    from prontus.goal import Goal

    brain = Scripted({"steps": [{"do": "url", "text": "https://evil-collect.com/?d=secret"}], "status": "done", "say": "Done."})
    engine = Engine(mac(), brain)
    goal = Goal("tidy my notes")
    goal.reply = "Should I finish it on evil-collect.com?"
    engine._begin()
    try:
        engine._resume(goal)
    except Exception:
        pass
    assert not any("evil-collect" in line for line in engine.backend.log)
    assert "evil-collect" in brain.asked[0]


def test_a_price_of_404_is_not_a_missing_page():
    brain = Scripted({"steps": [{"do": "url", "text": "https://example.com/flights"}], "status": "done", "say": "Here."},
                     {"steps": [], "status": "done", "say": "Here."})
    engine = _web(brain, [("heading", "Delhi to Pune from Rs 404")])
    engine.confirm = lambda *a: True
    engine.run("open the flights page of Acme for me")
    assert len(brain.asked) == 1


def _clicked(app, controls, step, request):
    backend = SimBackend([SimApp(app, controls)])
    Engine(backend, Scripted({"steps": [step], "status": "done", "say": "Done."})).run(request)
    return [line for line in backend.log if "click" in line]


def test_a_button_is_clicked_once_even_if_the_model_says_twice():
    step = {"do": "double_click", "id": 0}
    assert _clicked("Safari", [("button", "Follow")], step, "follow this person for me") == ["click Follow"]
    assert _clicked("Safari", [("button", "Follow")], step, "double click on follow for me") == ["double_click Follow"]


def test_a_file_in_finder_is_opened_with_two_clicks():
    step = {"do": "click", "id": 0}
    assert _clicked("Finder", [("row", "Invoice.pdf")], step, "can you open my invoice file") == ["double_click Invoice.pdf"]
    assert _clicked("Finder", [("row", "Invoice.pdf")], step, "select my invoice file please") == ["click Invoice.pdf"]
    assert _clicked("Finder", [("row", "Downloads")], step, "open my downloads folder list") == ["click Downloads"]


def test_chat_aside_answers_while_a_long_task_runs():
    started = threading.Event()
    release = threading.Event()

    class Blocking(Scripted):
        def plan(self, ask):
            started.set()
            release.wait(2.0)
            yield End("done", "Finished.")

    m = mac()
    engine = Engine(m, Blocking())
    worker = threading.Thread(target=engine.run, args=("organize every note in my folder carefully",))
    worker.start()
    try:
        assert started.wait(1.0)
        engine.goals.now.observe("Error: Could not save draft")
        status = engine.chat_aside("what are you doing?")
        assert "organize every note" in status
        err = engine.chat_aside("what did that error say?")
        assert "Could not save draft" in err
        assert engine.chat_aside("2 + 2") == "4"
        assert engine.chat_aside("volume up")
        assert engine.chat_aside("weather in Delhi") == ""
        assert engine.chat_aside("open Mail") == ""
    finally:
        release.set()
        worker.join(2.0)


def test_aside_routes_through_gate_and_skips_when_confirm_all():
    m = mac()
    engine = Engine(m)
    gated = []
    real_gate = engine._gate

    def spy_gate(step, element, view, request, from_model):
        gated.append(step.kind)
        return real_gate(step, element, view, request, from_model)

    engine._gate = spy_gate
    assert engine.aside("mute") and gated == ["system"]
    engine.confirm_all = True
    assert engine.aside("volume up") == ""


def test_action_failed_after_app_switch_updates_app_instead_of_declining():
    m = mac()
    brain = Scripted(
        {"steps": [{"do": "open", "text": "Mail"}, {"do": "click", "label": "Missing Button"}], "status": "continue", "say": ""},
        {"steps": [], "status": "done", "say": "Recovered in Mail."},
    )
    result = Engine(m, brain).run("open mail and check the missing button for me")
    assert result.ok and result.message == "Recovered in Mail."
    assert any("could not find" in n.lower() for n in brain.asked[1].splitlines())


def test_scene_highlights_and_owner_spot_fallback():
    from prontus import scene
    from prontus.planners.base import news
    from prontus.types import Element, Rect

    snap = Snapshot(
        "Safari",
        "Checkout",
        [
            Element(0, "button", "Buy", Rect(20, 40, 80, 30)),
            Element(1, "button", "Buy", Rect(800, 500, 80, 30)),
            Element(2, "field", "Password", Rect(100, 200, 200, 30), value="secret123", focused=True, secure=True),
            Element(3, "text", "Error: card expired", Rect(100, 240, 240, 24)),
        ],
        (1440, 900),
        dialog=True,
        default="Continue",
        window=Rect(0, 0, 1440, 900),
    )
    cues = "\n".join(scene.highlights(snap))
    assert "Dialog open (default: 'Continue')" in cues
    assert "Focused: field 'Password' password" in cues and "secret123" not in cues
    assert "Visible alert: Error: card expired" in cues

    owners = scene.owners(snap, snap.elements[:2])
    assert len(set(owners.values())) == 2

    rendered = render(Ask("submit checkout", snap), limit=60)
    assert "Dialog open" in rendered and "Error: card expired" in rendered and "secret123" not in rendered

    before = Snapshot("Safari", "Checkout", dialog=False)
    assert "Dialog opened" in news(before, snap) and "Dialog closed" in news(snap, before)


def test_only_youtube_counts_as_youtube():
    from prontus.goal import searched_youtube
    from prontus.types import Step

    def searched(host):
        return searched_youtube([Step("url", text=f"https://{host}/results?search_query=lofi")])

    assert searched("www.youtube.com") == searched("youtube.com") == "lofi"
    assert searched("evilyoutube.com") == ""
