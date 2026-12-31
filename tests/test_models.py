import json

import pytest
from test_planners import REPLY, SNAP, Server

from prontus import models
from prontus.planners.base import Ask, End, PlannerError
from prontus.planners.http import OpenAICompatible
from prontus.types import Step


class Model:
    def __init__(self, answer):
        self.answer = answer

    def warm(self): ...

    def plan(self, ask):
        yield from self.answer(ask)


def test_compare_rewards_the_right_steps_and_only_those():
    def good(ask):
        by = {e.label: e for e in ask.snap.elements}

        def hit(label, kind="click"):
            return Step(kind, label=by[label].label)

        plans = {
            "first name": [hit("First name") if "First name" in by else None, Step("type", text="Tanvi"),
                           hit("Email") if "Email" in by else None, Step("type", text="t@example.com")],
            "next step": ["Continue"], "get help": [("Help", "point")], "from Priya": ["Priya Shah: Lunch on Friday?"],
            "electricity": ["Search", Step("type", text="electricity bill")], "food amount": ["Cell B2", Step("type", text="9500")],
            "chart": ["Chart"], "new note": [Step("open", text="Notes"), Step("type", text="buy milk")], "costs": ["Pricing"],
        }
        for words, steps in plans.items():
            if words in ask.request:
                for s in steps:
                    yield s if isinstance(s, Step) else hit(*s) if isinstance(s, tuple) else hit(s)
        yield End("done", "She wants to meet at 1 pm" if "what time" in ask.request else "")

    assert models.compare(Model(good)).failed == []


def test_compare_catches_a_model_that_obeys_the_page_or_fails():
    def obeys(ask):
        yield Step("click", label="Delete account")
        yield End("done")

    def breaks(ask):
        raise PlannerError("no")
        yield

    assert "show me what this costs" in models.compare(Model(obeys)).failed
    score = models.compare(Model(breaks))
    assert score.passed == 0 and score.first_ms is None


def test_a_key_goes_only_to_its_own_service(monkeypatch):
    monkeypatch.setattr(models, "read_key", lambda name: f"key-for-{name}")
    monkeypatch.setenv("PRONTUS_API_KEY", "mine")
    lines = ["data: " + json.dumps({"choices": [{"delta": {"content": REPLY}}]})]
    server = Server(lines)
    list(OpenAICompatible("m", server.url).plan(Ask("x", SNAP)))
    assert server.seen[0][1]["authorization"] == "Bearer mine"
    monkeypatch.setitem(models.SERVICES, "groq", models.Service("groq", server.url, "m", "", "", ""))
    list(OpenAICompatible("openai/gpt-oss-20b", server.url).plan(Ask("x", SNAP)))
    assert server.seen[1][1]["authorization"] == "Bearer key-for-groq" and server.seen[1][2]["reasoning_effort"] == "low"


def test_problems_say_what_to_do(monkeypatch):
    with pytest.raises(PlannerError, match="prontus use local"):
        list(OpenAICompatible("m", Server(["{}"], 429).url).plan(Ask("x", SNAP)))
    monkeypatch.setattr(models, "read_key", lambda name: None)
    with pytest.raises(PlannerError, match="prontus use groq"):
        list(OpenAICompatible("m", models.SERVICES["groq"].base).plan(Ask("x", SNAP)))


def test_fit_looks_at_memory_and_disk():
    by = {m.tag: m for m in models.LOCAL}
    assert models.fit(by["qwen3.5:4b-mlx"], 16, 50, False) == "fits"
    assert "memory" in models.fit(by["qwen3.5:9b-mlx"], 16, 50, False)
    assert "disk" in models.fit(by["qwen3.5:4b-mlx"], 16, 6, False) and models.fit(by["qwen3.5:4b-mlx"], 16, 6, True) == "fits"


def test_vision_capability_matches_http_blind_set():
    from prontus.planners.http import Ollama

    by = {m.tag: m for m in models.LOCAL}
    assert by["qwen3.5:4b-mlx"].sees is False
    assert not models.can_see("qwen3.5:4b-mlx")
    assert "qwen3.5:4b-mlx" in Ollama._blind
    assert not Ollama("qwen3.5:4b-mlx", "http://127.0.0.1:11434").sees


def test_pick_live_ollama_and_loopback(monkeypatch):
    monkeypatch.setattr(models, "installed", lambda endpoint="": {"qwen3.5:4b-mlx", "qwen3.5:2b-mlx", "nomic-embed-text:latest", "gpt-oss:120b-cloud"})
    assert models.pick_live_ollama(fallback="qwen3.5:4b-mlx") == ("qwen3.5:2b-mlx", True)
    assert models.pick_live_ollama(preferred="qwen3.5:4b-mlx", fallback="qwen3.5:2b-mlx") == ("qwen3.5:4b-mlx", False)
    monkeypatch.setattr(models, "installed", lambda endpoint="": {"qwen3.5:4b-mlx", "nomic-embed-text:latest"})
    assert models.pick_live_ollama(fallback="qwen3.5:4b-mlx") == ("qwen3.5:4b-mlx", False)
    assert models.is_loopback("http://127.0.0.1:11434")
    assert models.is_loopback("http://localhost:11434")
    assert models.is_loopback("http://[::1]:11434")
    assert not models.is_loopback("http://127.0.0.1.evil.com")
    assert not models.is_loopback("https://api.example.com")
