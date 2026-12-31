"""Starting early, hearing over music, teaching on the screen, and reading apps that hide their buttons."""

import pytest

from prontus import eyes
from prontus.backends.sim import SimApp, SimBackend
from prontus.eager import Eager, harmless, lead
from prontus.engine import Engine
from prontus.planners.base import End
from prontus.reflex import Reflex
from prontus.skills import Skills
from prontus.types import Rect, Snapshot, Step
from prontus.voice import LONGEST, Endpointer

reflex, skills = Reflex(["Notes", "Google Chrome", "Slack"]), Skills()


def early():
    return Eager(lambda text: skills.match(text) or reflex.parse(text, Snapshot("")))


def say(eager, sentence):
    """The sentence word by word, as the speech model writes it."""
    words, took = sentence.split(), []
    for n in range(1, len(words) + 1):
        took += eager.hear(" ".join(words[:n]))
    return took, eager.rest(sentence)


@pytest.mark.parametrize(("said", "now", "left"), [
    ("open Gmail and summarise my last five mails", ["open Gmail"], "summarise my last five mails"),
    ("open notes then type hello there", ["open notes"], "type hello there"),
    ("volume up and open slack and tell Rahul I am late", ["volume up", "open slack"], "tell Rahul I am late"),
    ("open notes", [], "open notes"),
    ("play rock and roll", [], "play rock and roll"),
    ("tell Rahul to open notes and call me", [], "tell Rahul to open notes and call me"),
    ("search for salt and pepper", [], "search for salt and pepper"),
    ("don't open slack and stay here", [], "don't open slack and stay here"),
    ("type open notes and go", [], "type open notes and go"),
    ("shut down the mac and go home", [], "shut down the mac and go home"),
    ("save it and open notes", [], "save it and open notes"),
])
def test_it_starts_while_the_rest_is_still_being_said(said, now, left):
    assert say(early(), said) == (now, left)


def test_only_harmless_steps_are_taken_early():
    assert harmless([Step("open", text="Notes")]) and harmless([Step("url", text="https://mail.google.com")]) and not harmless([])
    for step in (Step("click", label="Send"), Step("type", text="a"), Step("press", keys="cmd+q"), Step("system", text="shut down"), Step("url", text="https://x.com/?q=a")):
        assert not harmless([step])
    assert lead("and then type hello") == "type hello" and lead("android") == "android"


def test_a_song_behind_the_voice_does_not_keep_it_waiting_for_ever():
    end, at = Endpointer(lambda text: False), 0.0
    while not end.update(f"la {at}", at):
        at += 0.3
        assert at < LONGEST + 1
    assert end.forced
    end.reset()
    assert not end.update("open notes", 100.0) and not end.update("open notes", 100.5) and end.update("open notes", 100.8) and not end.forced


def test_any_microphone_becomes_what_the_speech_model_wants():
    np = pytest.importorskip("numpy")
    from prontus.mic import PIECE, Down

    for rate in (48000, 44100, 24000, 16000):
        down, t = Down(rate), np.arange(rate * 2) / rate
        tone = (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        out = [p for i in range(0, len(tone), rate // 25) for p in down(tone[i:i + rate // 25])]
        whole = np.concatenate(out)
        assert all(len(p) == PIECE for p in out) and abs(len(whole) - 32000) < 1000
        crossings = np.sum((whole[2000:-1] < 0) & (whole[2001:] >= 0)) / ((len(whole) - 2001) / 16000)
        assert abs(crossings - 440) < 3 and 0.33 < np.sqrt(np.mean(whole[2000:] ** 2)) < 0.37
        assert np.max(np.abs(np.diff(whole[2000:]))) < 0.1  # no clicks between pieces


def test_words_in_a_picture_land_where_they_are():
    r = eyes.place((0.5, 0.75, 0.1, 0.05), Rect(100, 50, 800, 600))
    assert (round(r.x), round(r.y), round(r.w), round(r.h)) == (500, 170, 80, 30)


def test_teaching_waits_for_the_owner_to_do_each_step():
    mac = SimBackend([SimApp("Editor", [("button", "Layers"), ("button", "Mask")])])
    seen = []

    class Teacher:
        name, sees, rounds = "Teacher", False, 0

        def plan(self, ask):
            self.rounds += 1
            if self.rounds == 1:
                yield Step("point", id=0, label="Layers", role="button", text="Open the layers first")
                yield End("continue", "Click Layers.")
            else:
                assert any("owner did that" in d for d in ask.done)
                yield Step("point", id=1, label="Mask", role="button", text="Now add the mask")
                yield End("done", "That is it.")

        def warm(self): ...
        def close(self): ...

    def shown(step, rect):
        seen.append((step.label, step.text))
        if step.label == "Layers":
            mac.front.title = "Editor, layers open"  # the owner clicked it

    engine = Engine(mac, Teacher(), on_target=shown)
    real = engine._owner_did_it

    def did():
        mac.front.title = "before"
        first = mac.snapshot().signature()
        mac.front.title = "after"
        assert mac.snapshot().signature() != first
        return True

    engine._owner_did_it = did
    result = engine.run("teach me how to add a layer mask")
    assert result.ok and seen == [("Layers", "Open the layers first"), ("Mask", "Now add the mask")] and result.message == "That is it." and callable(real)
    assert all(line.startswith("point") for line in mac.log)  # it showed, and did not do


def test_live_config_defaults_and_ollama_fields():
    from prontus.config import TEMPLATE, Config

    cfg = Config()
    assert cfg.live_always is False
    assert cfg.live_provider == "auto"
    assert cfg.live_ollama_model == ""
    assert "live_always = false" in TEMPLATE
    assert 'live_provider = "auto"' in TEMPLATE
    assert 'live_ollama_model = ""' in TEMPLATE
    cfg.check()
    with pytest.raises(ValueError, match="live_provider"):
        Config(live_provider="invalid").check()
    with pytest.raises(ValueError, match="offline"):
        Config(offline=True, live_ollama_model="qwen3:8b-cloud").check()
    Config(offline=True, live_provider="ollama", live_ollama_model="qwen3.5:4b-mlx").check()
