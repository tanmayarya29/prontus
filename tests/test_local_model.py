"""The model on this Mac: the faults that made it fail or start cold on a real 16 GB Mac."""

from prontus.planners import http
from prontus.planners.base import SYSTEM


def test_warming_up_sends_a_user_message(monkeypatch):
    """A template such as MiniCPM's or Qwen's refuses a chat without one, with error 500."""
    sent = []
    model = http.Ollama("minicpm-v4.6:1b", "http://127.0.0.1:11434")
    monkeypatch.setattr(model, "_lines", lambda path, body, timeout=0: iter(sent.append(body) or ()))
    model.warm()
    assert [m["role"] for m in sent[0]["messages"]] == ["system", "user"]
    assert sent[0]["options"]["num_ctx"] == http.CTX


def test_the_instructions_fit_with_room_for_a_window():
    """Ollama refuses a request longer than num_ctx. Measured with minicpm-v4.6:1b: SYSTEM alone is 3814 tokens, 3.6 characters each."""
    assert len(SYSTEM) / 3.4 + 2500 < http.CTX


def test_a_small_model_stays_loaded_when_memory_is_tight(monkeypatch):
    """Loading it again took 3 to 7 seconds, and it holds under 2 GB."""
    monkeypatch.setattr(http, "tight", lambda: True)
    assert http.stays("minicpm-v4.6:1b") == "30m"
    assert http.stays("qwen3.5:4b-mlx") == "2m"
    assert http.stays("something-unknown:7b") == "2m"
