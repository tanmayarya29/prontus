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


def _pieces(level, count, rng):
    import numpy as np

    return [(rng.normal(0, level, 640)).astype(np.float32) for _ in range(count)]


def test_other_talk_in_the_room_does_not_count_as_still_speaking():
    """Measured: with a television behind the voice a request ran on for 11 seconds after the last word."""
    import numpy as np

    from prontus.voice import Lift

    rng, lift = np.random.default_rng(1), Lift()
    for piece in _pieces(0.0008, 30, rng) + _pieces(0.08, 30, rng):
        lift(piece)
    assert lift.near
    for piece in _pieces(0.012, 10, rng):  # somebody else, further away
        lift(piece)
        assert lift.voice and not lift.near
    for piece in _pieces(0.04, 5, rng):  # the speaker again, trailing off
        lift(piece)
        assert lift.near


def test_a_clear_microphone_that_failed_gets_another_turn(monkeypatch):
    import contextlib

    from prontus import voice

    ear = voice.Listener(None, on_partial=lambda t: None, on_final=lambda t: None, is_quick=lambda t: False, clear=lambda: True)
    opened = []

    @contextlib.contextmanager
    def mic(kind):
        opened.append(kind)
        if len(opened) == 3:
            ear._on.clear()
            raise SystemExit  # enough
        yield

    monkeypatch.setattr(voice, "ClearMic", lambda hear: mic("clear"))
    monkeypatch.setattr(ear, "_plain_mic", lambda again: mic("plain"))
    monkeypatch.setattr(voice, "first_in_line", lambda: None)
    monkeypatch.setattr(voice.time, "sleep", lambda s: None)
    ear._wait, ear._deaf = 0.0, lambda: ""
    real = ear._listen

    def listen():
        if len(opened) == 1:
            raise OSError("no sound came in")
        real()

    monkeypatch.setattr(ear, "_listen", listen)
    ear._audio.put(__import__("numpy").zeros(640, dtype="float32"))
    ear._on.set()
    with contextlib.suppress(SystemExit):
        ear.run()
    assert opened == ["clear", "plain", "clear"]
