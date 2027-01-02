import re
import time
from importlib.resources import files

import pytest

from prontus import config, desk, exam
from prontus.attention import Attention
from prontus.engine import Engine
from prontus.skills import Skills
from prontus.voice import Lift


class Bar:
    def __init__(self, home):
        self.cfg, self.asked = config.Config(home=home), []
        self.engine = Engine(exam.world(), skills=Skills())

    def ask_from_window(self, text):
        self.asked.append(text)

    def stop(self): ...
    def forget_voice(self): ...

    def apply(self, cfg):
        self.cfg = cfg


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(desk.models, "installed", lambda *a: {"qwen3.5:4b-mlx"})
    monkeypatch.setattr(desk.models, "read_key", lambda name: None)
    return desk.Desk(Bar(tmp_path))


@pytest.mark.parametrize("page", ["state", "history", "teach", "apps", "models", "settings"])
def test_every_page_has_its_data(window, page):
    assert "error" not in window.call(page, {})


def test_the_window_can_only_ask_for_what_exists(window):
    for do, args in (("__init__", {}), ("nope", {}), ("ask", {"wrong": 1}), ("link", {"name": "https://evil.com"}), ("permission", {"which": "../x"}),
                     ("download", {"tag": "evil/model"}), ("set", {"name": "planner", "value": "x"}), ("set", {"name": "speak", "value": "yes"})):
        assert "error" in window.call(do, args), do


def test_settings_are_checked_written_and_applied(window, tmp_path):
    assert window.call("set", {"name": "pace", "value": "slow"})["values"]["pace"] == "slow"
    assert 'pace = "slow"' in (tmp_path / "config.toml").read_text() and window.bar.cfg.pace == "slow"
    assert "error" in window.call("set", {"name": "name", "value": "open"})
    assert any(k["does"] == "open Notes" for k in window.call("set_key", {"keys": "ctrl+alt+n", "request": "open Notes"})["keys"])


def test_a_cloud_helper_needs_a_clear_yes(window):
    assert "yes" in window.call("helper", {"name": "claude-code"})["error"] and window.bar.cfg.helper == ""
    assert "key" in window.call("helper", {"name": "groq", "allow": True})["error"]


def test_teaching_from_the_window(window):
    assert window.call("remember", {"fact": "my manager is Priya"})["facts"] == ["my manager is Priya"]
    assert window.call("remember", {"fact": "my pin is 1234"})["facts"] == ["my manager is Priya"]
    assert window.call("add_command", {"say": "good night", "means": "mute"})["taught"]
    assert window.call("me", {"name": "Asha", "evil": "x"})["message"] == "Saved." and window.bar.engine.me.name == "Asha"


def test_the_quick_test_runs_from_the_window(window):
    window.call("test", {})
    for _ in range(200):
        if "test" not in window._busy:
            break
        time.sleep(0.05)
    shown = window.call("models", {})["test"]
    assert shown["right"] == shown["total"] > 100


def test_no_emoji_is_ever_used_as_an_icon():
    for name in ("window.html", "phone.html", "bar.py", "look.py", "desk.py"):
        text = files("prontus").joinpath(name).read_text()
        assert not re.search("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]", text), name


def test_the_page_never_builds_html_from_text_and_loads_nothing():
    page = files("prontus").joinpath("window.html").read_text()
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|https?://", page)
    from prontus.shapes import DOTS, SHAPES

    assert all(len(corners) == 8 for corners in SHAPES.values()) and set(DOTS) <= set(SHAPES)  # so that any shape can turn into any other
    assert files("prontus").joinpath("app/menubar.png").is_file() and files("prontus").joinpath("app/icon.png").is_file()


# ---- listening

@pytest.mark.parametrize("said, quiet, does", [
    ("Glide, open notes", 99, "open notes"), ("hey guide open notes", 99, "open notes"), ("chrome kholo", 99, "chrome kholo"),
    ("write an email to Rahul about the plan", 99, "write an email to Rahul about the plan"), ("the second song in the list", 4, "the second song in the list"),
    ("मकातिल नहीं, आशिक हूँ", 99, None), ("Still fire you build just one touch", 99, None), ("पॉज वीडियो", 99, "पॉज वीडियो"), ("pause the video", 99, "pause the video"),
    ("did you see what she said yesterday", 99, None), ("so what did he tell you?", 99, None), ("maine khana kha liya", 99, None),
    ("I think we should go back", 3, None), ("back", 99, None), ("can you believe that", 99, None),
])
def test_other_people_and_songs_are_ignored(said, quiet, does):
    assert Attention("Glide", lambda text: False).wants(said, quiet) == does


def test_an_answer_to_our_question_counts():
    ears = Attention("Glide", lambda text: False)
    assert ears.wants("the second one", 99, asked=5) == "the second one" and ears.wants("the second one", 99) is None


def test_whispers_are_lifted_and_normal_speech_is_not():
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(1)

    def loudness(speech):
        lift, out = Lift(), []
        for k in range(120):
            talking = (k // 15) % 2 == 1
            y = lift((rng.normal(0, 0.0008, 640) + (rng.normal(0, speech, 640) if talking else 0)).astype(np.float32))
            if k > 60 and talking:
                out.append(float(np.sqrt(np.mean(y * y))))
        return sum(out) / len(out), lift

    whisper, quiet = loudness(0.005)
    normal, loud = loudness(0.08)
    assert 0.03 < whisper < 0.12 and quiet.whisper and 0.06 < normal < 0.1 and not loud.whisper


def test_the_page_is_valid_javascript(tmp_path):
    """One bracket too many leaves the whole window blank, and nothing else would notice."""
    import re
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    import prontus

    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node")
    html = (Path(prontus.__file__).parent / "window.html").read_text()
    script = "\n".join(re.findall(r"<script[^>]*>(.*?)</script[^>]*>", html, re.S | re.I))
    (tmp_path / "page.js").write_text(re.sub(r"\{\{[a-z_]*\}\}", "{}", script))
    done = subprocess.run([node, "--check", str(tmp_path / "page.js")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[:600]


def test_setup_without_a_model_offers_one_and_does_not_wait_for_it(window):
    window._cfg.planner, window._cfg.model = "none", ""
    model = next(r for r in window.call("state", {})["ready"] if r["id"] == "model")
    assert not model["ok"] and not model["must"] and "need no model" in model["why"]


def test_setup_and_the_guide_get_this_mac_and_the_shortcuts(window):
    state = window.call("state", {})
    assert {k["does"] for k in state["keys"]} >= {"show", "talk", "stop"} and isinstance(state["mac"]["facts"], list)
    assert {"mic", "mine"} <= {r["id"] for r in state["ready"]}
    assert {"ok", "missing", "offline", "live", "live_local", "witness", "lookouts", "live_provider"} <= set(state["status"])


def test_window_theme_has_no_stale_violet_and_has_mood_parity():
    page = files("prontus").joinpath("window.html").read_text()
    assert "#17151c" not in page and "#fbfafd" not in page
    assert "#121716" in page and "#fafcfb" in page
    assert '"hearing"' in page and "this.bars" in page and "b.x = along([18, 41, 48], u)" in page
    assert "live_provider" in page and "live_ollama_model" in page
    spec = (files("prontus").joinpath("..", "..", ".claude", "agents", "ui-ux-designer.md")).read_text()
    assert "Violet" not in spec and "Teal" in spec and "#ffa62b" in spec


def test_live_settings_gracefully_handle_config_support(window):
    settings = window.call("settings", {})
    assert "live_options" in settings and "status" in settings
    if not settings["live_options"]["provider"]:
        assert "error" in window.call("set", {"name": "live_provider", "value": "ollama"})
    else:
        assert window.call("set", {"name": "live_provider", "value": "ollama"})["values"]["live_provider"] == "ollama"
        assert "error" in window.call("set", {"name": "live_provider", "value": "nope"})
    if not settings["live_options"]["model"]:
        assert "error" in window.call("set", {"name": "live_ollama_model", "value": "qwen3.5:4b-mlx"})
    else:
        assert window.call("set", {"name": "live_ollama_model", "value": "qwen3.5:4b-mlx"})["values"]["live_ollama_model"] == "qwen3.5:4b-mlx"
        assert "error" in window.call("set", {"name": "live_ollama_model", "value": "bad model; rm -rf"})


def test_models_page_lists_live_talking_ollama_models(window, monkeypatch):
    from prontus import models

    monkeypatch.setattr(models, "installed", lambda endpoint="": {"qwen2.5vl:3b", "qwen3.5:4b-mlx"})
    monkeypatch.setattr(models, "free_disk_gb", lambda: 12.0)
    monkeypatch.setattr(desk, "_ram", lambda: 32.0)  # what fits depends on the machine, and CI's has little memory
    data = window.call("models", {})
    by_tag = {m["tag"]: m for m in data["live_models"]}
    assert {"minicpm-v4.6:1b", "qwen3.5:2b-mlx", "qwen2.5vl:3b", "qwen2.5vl:7b", "qwen3.5:4b-mlx"} <= set(by_tag)
    assert by_tag["qwen2.5vl:3b"]["vision"] is True and by_tag["qwen3.5:4b-mlx"]["vision"] is False
    assert by_tag["qwen2.5vl:7b"]["fit"] == "fits" and by_tag["gemma4:e4b"]["fit"] == "not enough free disk space"
    switched = window.call("live_use", {"tag": "qwen2.5vl:3b"})
    assert switched["live_provider"] == "ollama" and switched["live_ollama_model"] == "qwen2.5vl:3b"
    assert "error" in window.call("live_use", {"tag": "not-downloaded:1b"})


def test_one_gemini_or_openai_key_is_enough(window, tmp_path, monkeypatch):
    keys = {}
    monkeypatch.setattr(desk.models, "save_key", lambda name, key: bool(keys.update({name: key})) or True)
    monkeypatch.setattr(desk.models, "read_key", keys.get)
    assert "yes" in window.call("own_key", {"name": "openai", "key": "sk-proj-abcdefghijkl"})["error"]
    assert "Paste" in window.call("own_key", {"name": "openai", "allow": True})["error"]
    page = window.call("own_key", {"name": "openai", "allow": True, "key": "sk-proj-abcdefghijkl"})
    saved = config.load(tmp_path / "config.toml")
    assert (saved.planner, saved.model, saved.offline) == ("openai", "gpt-6-luna", False)
    assert [h["id"] for h in page["helpers"] if h.get("main")] == ["openai"]
    assert "error" in window.call("fast", {"name": "openai", "on": True})
