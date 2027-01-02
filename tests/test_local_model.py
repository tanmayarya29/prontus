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
    ear._wait, ear._deaf = -1.0, lambda: ""  # Windows counts time in 15 ms steps, so "after no time" may never come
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


def _listen(monkeypatch, audio, words):
    """The real listening loop with a pretend model and clock. `words(i)` is what the first model has after i pieces of 40 ms."""
    from concurrent.futures import Future

    from prontus import voice

    at, clock, finals, reading = [0], [1000.0], [], []  # reading: the second one, and when it is done
    monkeypatch.setattr(voice.time, "monotonic", lambda: clock[0])
    ear = voice.Listener(None, on_partial=lambda t: None, on_final=lambda t: finals.append((at[0] * 0.04, t)), is_quick=lambda t: False)

    class Audio:
        def get(self, timeout=0):
            if at[0] >= len(audio):
                ear._on.clear()
                raise voice.queue.Empty
            at[0] += 1
            clock[0] += 0.04
            if reading and at[0] >= reading[0][1] and not reading[0][0].done():
                reading[0][0].set_result(reading[0][2])
            ear._came = ear._real = clock[0]
            return audio[at[0] - 1]

        def qsize(self):
            return 0

        def empty(self):
            return True

    class Live:
        level = True
        text = property(lambda self: words(at[0]))

        def __init__(self, ear, pieces): ...
        def feed(self, piece): ...
        def rest(self, on): ...
        def end(self): ...

        def finish(self):
            return self.text

    class Second:
        names = ()

        def start(self, pieces):
            f = Future()
            reading[:] = [(f, at[0] + 8, words(at[0]))]  # it takes a third of a second
            return f

    monkeypatch.setattr(voice, "_Live", Live)
    ear._audio, ear.careful = Audio(), Second()
    ear._on.set()
    ear._listen()
    return finals


SAID = "please write a note saying the meeting is moved to friday because the room is taken and tell everyone".split()  # noqa: SIM905


def _said(i):
    return " ".join(SAID[:max(0, (i - 30) // 5)])


def _audio(*parts):
    import numpy as np

    rng = np.random.default_rng(1)
    return [p for level, count in parts for p in _pieces(level, count, rng)]


def test_a_cough_does_not_split_the_request_after_it(monkeypatch):
    audio = _audio((0.0008, 30), (0.5, 2), (0.06, 150), (0.0008, 80))
    assert len(_listen(monkeypatch, audio, _said)) == 1


def test_speaking_more_softly_does_not_end_the_request(monkeypatch):
    audio = _audio((0.0008, 30), (0.08, 40), (0.022, 100), (0.0008, 80))
    finals = _listen(monkeypatch, audio, _said)
    assert len(finals) == 1 and finals[0][0] > 170 * 0.04


def test_talk_across_the_room_ends_the_request_and_stays_out_of_it(monkeypatch):
    """The second reading begins although the other talk has gaps, and later words are not taken into the request."""
    television = [part for _ in range(40) for part in ((0.009, 3), (0.0008, 2))]
    audio = _audio((0.0008, 30), (0.08, 40), *television)

    def words(i):
        return "write a note about the meeting" if i < 106 else "write a note about the meeting tonight on the news"

    finals = _listen(monkeypatch, audio, words)
    assert finals and finals[0][0] < 5.0 and finals[0][1] == "write a note about the meeting"
