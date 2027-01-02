"""The next step that is offered from habit, and what accepting or ignoring it teaches."""

from types import SimpleNamespace

import pytest

from prontus import exam
from prontus.engine import Engine
from prontus.exam import world
from prontus.history import History
from prontus.nextstep import NextStep


def history(*runs, tier="reflex", gap=10):
    """Each run is what was asked one after another; runs are hours apart."""
    made = History()
    made.rows = [{"said": said, "ok": True, "tier": tier, "at": n * 3600 + i * gap} for n, run in enumerate(runs) for i, said in enumerate(run)]
    return made


HABIT = [("open chrome", "open youtube")] * 3


def test_offers_what_usually_comes_next():
    assert NextStep(history(*HABIT), lambda said: True).after("Open Chrome.") == "open youtube"


def test_stays_quiet_without_a_habit():
    assert NextStep(history(*HABIT[:2]), lambda said: True).after("open chrome") == ""
    mixed = history(*HABIT, *[("open chrome", f"open {app}") for app in ("notes", "slack", "mail", "safari")])
    assert NextStep(mixed, lambda said: True).after("open chrome") == ""


def test_only_harmless_recent_requests_done_without_a_model():
    assert NextStep(history(*HABIT), lambda said: False).after("open chrome") == ""
    assert NextStep(history(*HABIT, tier="planner"), lambda said: True).after("open chrome") == ""
    assert NextStep(history(*HABIT, gap=1000), lambda said: True).after("open chrome") == ""
    off = history(*HABIT)
    off.on = False
    assert NextStep(off, lambda said: True).after("open chrome") == ""


def test_twice_ignored_is_not_offered_until_they_ask_for_it(tmp_path):
    step = NextStep(history(*HABIT), lambda said: True, tmp_path / "next.json")
    for _ in range(2):
        assert step.after("open chrome")
        step.passed()
    again = NextStep(history(*HABIT), lambda said: True, tmp_path / "next.json")
    assert again.after("open chrome") == ""
    assert "youtube" not in (tmp_path / "next.json").read_text()
    again.ignored = {k: 1 for k in again.ignored}
    again.after("open chrome")
    again.heard("open youtube")
    assert again.ignored == {}


def test_the_bar_takes_a_yes_only_when_nothing_else_waits_for_one():
    bar = pytest.importorskip("prontus.bar")
    engine = Engine(world())
    me = SimpleNamespace(engine=engine, next=SimpleNamespace(offered="open youtube"), _words=None)
    takes = lambda text: bar.Bar._takes_offer(me, text)  # noqa: E731
    assert takes("haan") and takes("yes") and not takes("open notes")
    me._words = object()  # a question is open, and the yes is its answer
    assert not takes("yes")
    assert bar.Bar._only_opens(me, "open notes") and bar.Bar._only_opens(me, "open youtube")
    assert not bar.Bar._only_opens(me, "scroll down") and not bar.Bar._only_opens(me, "delete this file")


def test_the_benchmark_reports_easy_and_complex_apart():
    report = exam.Report(rows=[{"instant": True, "ok": True, "ms": 10, "group": "a"}, {"instant": False, "ok": False, "ms": 900, "group": "b"}])
    assert report.levels()["Easy, no model"]["right"] == 1
    assert report.levels()["Complex, model"] == {"right": 0, "of": 1, "median_ms": 900, "p90_ms": 900, "slowest_ms": 900}
    assert "Complex, model" in exam.summary(report)
