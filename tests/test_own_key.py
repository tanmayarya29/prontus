"""Someone with only a Gemini or OpenAI key, and no model on the Mac."""

import json

import pytest

from prontus import config, models, planners
from prontus.planners.base import Ask, PlannerError
from prontus.planners.http import OpenAICompatible
from prontus.types import Snapshot


def sent(monkeypatch, model, refuse=()):
    """What would go to OpenAI. Each word in `refuse` is a 400 the service answers with first."""
    bodies, left = [], list(refuse)

    def lines(self, path, body, timeout=0):
        bodies.append(body)
        if left:
            raise PlannerError(f"The model server answered with error 400: Unsupported {left.pop(0)}")
        yield "data: " + json.dumps({"choices": [{"delta": {"content": '{"steps": [], "status": "done", "say": "ok"}'}}]})

    monkeypatch.setattr(OpenAICompatible, "_lines", lines)
    list(OpenAICompatible(model, models.SERVICES["openai"].base).plan(Ask("hello", Snapshot("Notes"))))
    return bodies


def test_openai_gets_the_settings_it_accepts(monkeypatch):
    body = sent(monkeypatch, "gpt-6-luna")[0]
    assert "temperature" not in body and "max_tokens" not in body
    assert body["max_completion_tokens"] and body["reasoning_effort"] == "none"


def test_a_model_that_must_think_is_asked_again(monkeypatch):
    bodies = sent(monkeypatch, "gpt-6.2-sol", refuse=["value: 'reasoning_effort'"])
    assert len(bodies) == 2 and "reasoning_effort" not in bodies[1]


@pytest.mark.parametrize("name", ["gemini", "openai"])
def test_one_key_is_enough_with_nothing_on_the_mac(name):
    service = models.SERVICES[name]
    cfg = config.Config(planner="openai", model=service.model, base_url=service.base, offline=False)
    assert isinstance(planners.make(cfg), OpenAICompatible)
    with pytest.raises(ValueError, match="offline"):
        config.Config(planner="openai", model=service.model, base_url=service.base).check()


def test_the_paid_service_is_never_in_the_free_chain():
    assert models.SERVICES["openai"].paid
    with pytest.raises(ValueError):
        config.Config(fast="openai", offline=False).check()
