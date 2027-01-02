"""What Prontus says it opened."""

import time

from prontus import usage
from prontus.engine import Engine
from prontus.exam import world
from prontus.history import History


def rows(*steps, ok=True, at=None):
    return [{"said": "x", "ok": ok, "at": at or time.time(), "steps": list(steps)}]


def test_apps_and_site_names_are_counted_and_nothing_else_of_the_address():
    apps, sites = usage.opened(rows("Open Notes", "Open Notes", "Go to https://www.youtube.com/results?search_query=private+thing", "Type 4 characters")
                               + rows("Open Slack", ok=False))
    assert (dict(apps), dict(sites)) == ({"Notes": 2}, {"youtube.com": 1})
    assert "private" not in usage.told(rows("Go to https://a.com/?q=private"))


def test_only_the_days_asked_for():
    old = rows("Open Notes", at=time.time() - 3 * 86400)
    assert "not opened" in usage.told(old)
    assert "Notes (1)" in usage.told(old, 7)


def test_it_answers_when_asked():
    engine = Engine(world(), history=History())
    engine.run("open notes")
    for asked in ("what have you opened", "which apps did you open today", "kya khola"):
        assert "Notes" in engine.run(asked).message, asked


def test_a_site_opened_through_the_engine_is_listed():
    engine = Engine(world(), history=History())
    for said in ("open youtube", "search youtube for lofi"):
        engine.run(said)
    assert "youtube.com (2)" in engine.run("what have you opened").message


def test_the_model_on_this_mac_is_reminded_to_answer_a_question():
    from prontus.planners.base import Ask
    from prontus.planners.http import Ollama

    planner = Ollama("qwen3.5:4b-mlx", "http://127.0.0.1:1")

    def told(said):
        return planner._body(Ask(said, world().snapshot()))["messages"][1]["content"]

    for said in ("how much is my electricity bill", "pro plan kitne ka hai", "what time does Priya want to meet", "बिजली का बिल कितना है"):
        assert "This is a question" in told(said), said
    assert "This is a question" not in told("open the message from Priya")
