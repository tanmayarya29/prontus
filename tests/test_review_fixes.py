"""What the review of the local commits found. Each of these did the unsafe thing before it was fixed."""

import threading
from types import SimpleNamespace

import pytest

from prontus import live, models
from prontus.backends.sim import SimApp, SimBackend
from prontus.config import Config
from prontus.context import should_use_same_tab
from prontus.engine import Engine
from prontus.guide import Guide
from prontus.history import History
from prontus.planners.base import End
from prontus.recall import Recall
from prontus.skills import Skills
from prontus.types import Step

ISSUES = "https://github.com/issues"


def _world(front="Google Chrome", title="Issues - GitHub"):
    return SimBackend([SimApp(front, [("field", "Draft")], title), SimApp("Slack", [("field", "Message")], "general - Slack")])


@pytest.mark.parametrize("keys", ["", "same_tab"])
def test_an_address_is_never_typed_into_an_app_that_is_no_browser(script, keys):
    backend = _world("Slack", "Issues - GitHub")
    engine = Engine(backend, script([Step("url", text=ISSUES, keys=keys), End("done")]), confirm=lambda *a: True, guide=Guide())
    engine.run("could you take me over to my github issues listing")
    assert backend.log == [f"url {ISSUES}"]


def test_a_saved_plan_does_not_remember_which_tab(tmp_path):
    recall = Recall(tmp_path / "plans.db")
    assert recall.put("show my issues please", "Google Chrome", [Step("url", text=ISSUES, keys="same_tab")])
    assert [s.keys for s in recall.get("show my issues please", "Slack")] == [""]


def test_if_something_else_comes_to_the_front_during_the_question_nothing_is_typed(script):
    backend = _world()

    def confirm(*a):
        backend.front = backend._apps["Slack"]
        return True

    engine = Engine(backend, script([Step("url", text="https://github.com/some/thing?a=b"), End("done")]), confirm=confirm, guide=Guide())
    engine.run("show me that thing")
    assert not any("same_tab" in line for line in backend.log)


@pytest.mark.parametrize("request_, title", [("open github issues", "Tax form - draft"),
                                             ("open cafes near here", "Tax form - draft"),
                                             ("github issues yahan dikhao", "Tax form - draft")])
def test_an_unrelated_page_is_not_written_over(request_, title):
    assert not should_use_same_tab(request_, "Google Chrome", title, ISSUES)


def test_saying_this_tab_still_works():
    assert should_use_same_tab("open github in this tab", "Google Chrome", "Tax form - draft", ISSUES)
    assert should_use_same_tab("isi tab mein github kholo", "Google Chrome", "Tax form - draft", ISSUES)


def test_selected_text_is_not_written_to_the_history(tmp_path):
    backend = _world("Google Chrome", "Keys")
    plain = backend.glance

    def glance():
        snap = plain()
        snap.selection = "wire the money to account zebra"
        return snap

    backend.glance = glance
    history = History(tmp_path / "history.jsonl", True)
    result = Engine(backend, history=history, guide=Guide()).run("search this")
    assert result.ok and "zebra" in result.steps[0].text
    assert "zebra" not in (tmp_path / "history.jsonl").read_text()


def _text_ravi(field):
    asked = []
    backend = SimBackend([SimApp("Messages", [("field", field)], "Mum")])
    engine = Engine(backend, confirm=lambda reason, step: (asked.append(reason), False)[1], skills=Skills(), guide=Guide())
    engine.run("text Ravi saying hi")
    return backend.log, asked


@pytest.mark.parametrize("field", ["Message", "iMessage", "Text Message", "Unnamed"])
def test_return_does_not_send_the_name_into_the_chat_that_was_open(field):
    log, asked = _text_ravi(field)
    assert asked and "press return" not in log


def test_choosing_the_person_in_the_to_field_needs_no_question():
    log, asked = _text_ravi("To:")
    assert not asked and "press return" in log


def _sharing(tmp_path, monkeypatch, **config):
    pytest.importorskip("AppKit")  # sharing.py drives the Mac; the macOS jobs run these
    from prontus import sharing

    monkeypatch.setattr(sharing, "can_see_screen", lambda: True)
    monkeypatch.setattr(sharing, "locked", lambda: False)
    monkeypatch.setattr(sharing.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(models, "read_key", lambda name: "key")
    asked = []
    bar = SimpleNamespace(cfg=Config(home=tmp_path, **config), _listener=None,
                          _ask_words=lambda notice, *a: (asked.append(notice), "Share")[1])
    shared = sharing.Sharing(bar)
    began, done = [], threading.Event()
    shared._begin = lambda gen, screen_only=False: (began.append(screen_only), done.set())
    return shared, asked, began, done


local = {"live_always": True, "live_provider": "ollama", "offline": False}


def test_stop_is_kept_even_if_nothing_was_ever_agreed(tmp_path, monkeypatch):
    shared, _, began, _ = _sharing(tmp_path, monkeypatch, **local)
    shared.stop()
    assert shared._said()["held"] is True


def test_nothing_is_captured_by_itself_before_a_first_yes(tmp_path, monkeypatch):
    shared, _, began, _ = _sharing(tmp_path, monkeypatch, **local)
    shared.watch_screen()
    shared.keep()
    assert not began and not shared._starting


def test_a_yes_on_this_mac_is_not_a_yes_for_the_cloud(tmp_path, monkeypatch):
    shared, asked, _, _ = _sharing(tmp_path, monkeypatch, **local)
    assert shared._agreed("ollama", "qwen3.5:4b-mlx") and not asked
    assert "agreed" not in shared._said()
    assert shared._agreed("gemini") and asked == [live.NOTICE]


@pytest.mark.parametrize("model, base", [("gemma3:27b-cloud", "http://127.0.0.1:11434"), ("qwen3.5:4b", "http://10.0.0.9:11434")])
def test_an_ollama_somewhere_else_asks_first_and_never_by_itself(tmp_path, monkeypatch, model, base):
    shared, asked, _, _ = _sharing(tmp_path, monkeypatch, planner="ollama", base_url=base, offline=False)
    shared._write_said({"agreed": "2026-01-01", "local": "2026-01-01"})
    shared._quietly = True
    assert not shared._agreed("ollama", model) and not asked
    shared._quietly = False
    assert shared._agreed("ollama", model) and "not on this Mac" in asked[0]
    assert shared._agreed("ollama", model) and len(asked) == 1


def test_a_screen_only_session_comes_back_without_the_microphone(tmp_path, monkeypatch):
    shared, _, began, done = _sharing(tmp_path, monkeypatch, **local)
    shared._write_said({"agreed": "2026-01-01"})
    shared.watch_screen()
    assert done.wait(2)
    done.clear()
    shared._starting = False  # the line is lost
    shared.keep()
    assert done.wait(2) and began == [True, True]


def test_a_cloud_model_is_never_picked_by_itself(monkeypatch):
    monkeypatch.setattr(models, "installed", lambda *a: set())
    monkeypatch.setattr(models, "can_see", lambda *a: False)
    assert not models.pick_live_ollama(fallback="gemma3:27b-cloud")[0].endswith("-cloud")


@pytest.mark.parametrize("app, command", [("Slack", "go to random on slack"), ("WhatsApp", "whatsapp Ravi saying hi")])
def test_a_slow_search_box_does_not_send_the_name(app, command):
    asked = []
    backend = SimBackend([SimApp(app, [("field", "Message #general")], "general")])
    Engine(backend, confirm=lambda reason, step: (asked.append(reason), False)[1], skills=Skills(), guide=Guide()).run(command)
    assert asked and "press return" not in backend.log


def test_closing_a_tab_does_not_lead_to_writing_over_the_next_one(script):
    backend = _world()
    steps = [Step("press", keys="cmd+w"), Step("url", text="https://github.com"), End("done")]
    Engine(backend, script(steps), confirm=lambda *a: True, guide=Guide()).run("close this tab and open github")
    assert backend.log[-1] == "url https://github.com"


@pytest.mark.parametrize("title", ["GitHub migration notes - Google Docs - Google Chrome", "Notes on GitHub - Google Docs"])
def test_a_document_about_a_site_is_not_the_site(title):
    assert not should_use_same_tab("open github issues", "Google Chrome", title, ISSUES)


def _selecting(tmp_path, **engine):
    backend = _world("Google Chrome", "Keys")
    plain = backend.glance

    def glance():
        snap = plain()
        snap.selection = "zebra payroll"
        return snap

    backend.glance = glance
    history = History(tmp_path / "history.jsonl", True)
    made = Engine(backend, history=history, guide=Guide(), **engine)
    made.goals.path = tmp_path / "goal.json"
    return made


def _on_disk(tmp_path):
    return "".join(p.read_text() for p in tmp_path.iterdir() if p.suffix in {".json", ".jsonl"})


def test_refusing_the_dialog_does_not_write_the_selection(tmp_path):
    result = _selecting(tmp_path, confirm=lambda *a: False, confirm_all=True).run("search this")
    assert not result.ok and "zebra" in result.message.replace("+", " ")
    assert "zebra" not in _on_disk(tmp_path)


def test_a_follow_up_search_does_not_write_the_selection(tmp_path):
    engine = _selecting(tmp_path, offline=False)
    assert engine.run("search this").ok and engine.run("on youtube").ok
    assert "zebra" not in _on_disk(tmp_path)


def test_a_declined_question_does_not_undo_stop_sharing(tmp_path, monkeypatch):
    shared, _, _, _ = _sharing(tmp_path, monkeypatch, **local)
    shared.stop()
    shared.bar._ask_words = lambda *a: "Not now"
    shared._starting = True
    shared.start()
    assert shared._said()["held"] is True


def test_a_reconnect_never_turns_on_a_microphone_that_is_off(tmp_path, monkeypatch):
    shared, _, began, done = _sharing(tmp_path, monkeypatch, **local)
    shared._write_said({"agreed": "2026-01-01"})
    shared.bar._listener = SimpleNamespace(listening=False, tap=None)
    shared.keep()
    assert done.wait(2) and began == [True]


@pytest.mark.parametrize("model, endpoint, here", [("qwen3.5:4b", "http://127.0.0.1:11434", True),
                                                   ("qwen3.5:4b", "http://10.0.0.9:11434", False),
                                                   ("gemma3:27b-cloud", "http://127.0.0.1:11434", False)])
def test_offline_mode_only_leaves_a_session_on_this_mac_running(tmp_path, monkeypatch, model, endpoint, here):
    shared, _, _, _ = _sharing(tmp_path, monkeypatch, **local)
    shared._live = live.OllamaLive(model, lambda: None, None, lambda *a: None, endpoint=endpoint, sees=False)
    assert shared.stays_here is here
