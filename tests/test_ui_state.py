"""Unit tests for the pure-Python UI state reducer and bar/look invariants."""

from __future__ import annotations

import ast
import re
from importlib.resources import files

import pytest

from prontus.ui_state import Activity, HealthFlags, Modal, Shell, UIState, is_current, reduce


def test_ui_state_has_no_appkit_imports():
    source = files("prontus").joinpath("ui_state.py").read_text()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in {"AppKit", "Foundation", "Quartz", "objc", "PyObjCTools"}
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in {"AppKit", "Foundation", "Quartz", "objc", "PyObjCTools"}


def test_shell_transitions_and_generation_tokens():
    s0 = UIState()
    assert s0.shell is Shell.WIDE_PASSIVE and s0.shell_gen == 0

    s1 = reduce(s0, "shell.show", keyboard=True)
    assert s1.shell is Shell.WIDE_KEY and s1.shell_gen == 1
    assert not is_current(s1, "shell", s0.shell_gen)
    assert is_current(s1, "shell", s1.shell_gen)

    # No-op keeps generation token steady.
    assert reduce(s1, "shell.show", keyboard=True) is s1

    s2 = reduce(s1, "shell.mini")
    assert s2.shell is Shell.MINI and s2.shell_gen == 2

    s3 = reduce(s2, "shell.hide")
    assert s3.shell is Shell.HIDDEN and s3.shell_gen == 3

    s4 = reduce(s3, "shell.set", shell="wide_passive")
    assert s4.shell is Shell.WIDE_PASSIVE and s4.shell_gen == 4


def test_activity_transitions_held_and_pointer_tokens():
    s0 = UIState()
    s1 = reduce(s0, "activity.set", activity=Activity.THINKING)
    assert s1.activity is Activity.THINKING and s1.mood == "thinking" and s1.activity_gen == 1
    assert s1.pointer_gen == 0

    s2 = reduce(s1, "activity.hold", on=True)
    assert s2.held is True and s2.activity_gen == 2
    assert reduce(s2, "activity.hold", on=True) is s2

    # Starting a pointer flight bumps pointer_gen.
    s3 = reduce(s2, "pointer.start")
    flight_token = s3.pointer_gen
    assert flight_token == 1

    # Finishing clears held AND invalidates any in-flight pointer token.
    s4 = reduce(s3, "activity.set", activity=Activity.DONE)
    assert s4.activity is Activity.DONE and s4.held is False
    assert not is_current(s4, "pointer", flight_token)

    # Stale reset using old activity_gen is ignored.
    stale_reset = reduce(s4, "activity.rest", token=s1.activity_gen)
    assert stale_reset is s4

    # Current reset returns to listening when mic_on else idle.
    s5 = reduce(s4, "activity.rest", token=s4.activity_gen)
    assert s5.activity is Activity.IDLE
    s6 = reduce(s5, "health.set", mic_on=True)
    assert s6.activity is Activity.LISTENING
    s7 = reduce(s6, "activity.set", activity="stopped")
    s8 = reduce(s7, "activity.rest", token=s7.activity_gen)
    assert s8.activity is Activity.LISTENING


@pytest.mark.parametrize("modal", [
    Modal.SAFETY_CONFIRM,
    Modal.ASK_WORDS,
    Modal.CONSENT_SHARE,
    Modal.CONSENT_ONLINE_EAR,
    Modal.VOICE_ENROLL,
])
def test_live_muted_derived_from_modal_slot(modal):
    s0 = UIState()
    assert not s0.live_muted

    s1 = reduce(s0, "modal.open", modal=modal, now=100.0, timeout=60.0)
    assert s1.modal is modal
    assert s1.live_muted is True
    assert s1.mood == "asking"

    s2 = reduce(s1, "modal.close", modal=modal, token=s1.modal_gen)
    assert s2.modal is Modal.NONE
    assert s2.live_muted is False


def test_safety_confirm_mutual_exclusion_and_countdown():
    s0 = reduce(UIState(), "bubble.show")
    assert s0.bubble_visible is True
    bubble_tok = s0.bubble_gen

    # Opening safety confirm hides bubble, hides pane, records deadline, bumps bubble_gen.
    s1 = reduce(s0, "modal.open", modal=Modal.SAFETY_CONFIRM, timeout=60.0, now=10.0)
    assert s1.card_visible is True
    assert s1.bubble_visible is False
    assert s1.pane_visible is False
    assert not is_current(s1, "bubble", bubble_tok)
    assert s1.remaining_seconds(10.0) == pytest.approx(60.0)
    assert s1.remaining_seconds(35.5) == pytest.approx(34.5)
    assert s1.remaining_seconds(99.0) == 0.0

    # Bubble and pane cannot overlap safety confirm.
    assert reduce(s1, "bubble.show") is s1
    assert reduce(s1, "pane.show") is s1

    # Lower-priority modal cannot clobber safety confirm.
    assert reduce(s1, "modal.open", modal=Modal.ASK_WORDS) is s1
    assert reduce(s1, "modal.open", modal=Modal.CONSENT_ONLINE_EAR) is s1

    # Wrong modal name or stale token cannot close safety confirm.
    assert reduce(s1, "modal.close", modal=Modal.ASK_WORDS) is s1
    assert reduce(s1, "modal.close", modal=Modal.SAFETY_CONFIRM, token=s1.modal_gen - 1) is s1

    s2 = reduce(s1, "modal.close", modal=Modal.SAFETY_CONFIRM, token=s1.modal_gen)
    assert s2.modal is Modal.NONE and s2.card_deadline is None and s2.remaining_seconds(20.0) is None

    # After closing, bubble can show again.
    s3 = reduce(s2, "bubble.show")
    assert s3.bubble_visible is True


def test_bubble_and_pane_mutual_exclusion():
    s0 = UIState()
    s1 = reduce(s0, "pane.show")
    assert s1.pane_visible and not s1.bubble_visible

    s2 = reduce(s1, "bubble.show")
    assert s2.bubble_visible and not s2.pane_visible
    old_bubble = s2.bubble_gen

    s3 = reduce(s2, "pane.show")
    assert s3.pane_visible and not s3.bubble_visible
    assert not is_current(s3, "bubble", old_bubble)

    # Stale hide cannot dismiss a newer bubble.
    s4 = reduce(s3, "bubble.show")
    assert reduce(s4, "bubble.hide", token=old_bubble) is s4
    s5 = reduce(s4, "bubble.hide", token=s4.bubble_gen)
    assert not s5.bubble_visible


def test_live_and_ambient_health_badge_priority():
    s0 = UIState(health=HealthFlags(accessibility=True, witness_active=False))
    assert s0.badge == ""

    s1 = reduce(s0, "health.set", witness_active=True)
    assert s1.badge == "witness"

    s2 = reduce(s1, "live.start", provider="ollama", app="Safari")
    assert s2.live.active and not s2.live.connected and s2.badge == "live"

    s3 = reduce(s2, "live.connected", app="Notes")
    assert s3.live.connected and s3.live.app == "Notes" and s3.badge == "live"

    # Missing Accessibility takes top badge priority.
    s4 = reduce(s3, "health.set", accessibility=False)
    assert s4.health.degraded and s4.badge == "degraded"

    # Restoring Accessibility falls back to live.
    s5 = reduce(s4, "health.set", accessibility=True)
    assert s5.badge == "live"

    # Stale live.stop token does nothing.
    assert reduce(s5, "live.stop", token=s2.live_gen) is s5
    s6 = reduce(s5, "live.stop", token=s5.live_gen)
    assert not s6.live.active and s6.badge == "witness"

    # Quota degradation outranks witness, sits below live and degraded accessibility.
    s7 = reduce(s6, "health.set", quota_degraded=True)
    assert s7.badge == "quota"
    s8 = reduce(s7, "live.start", provider="ollama", app="Safari")
    assert s8.badge == "live"
    s9 = reduce(s8, "health.set", accessibility=False)
    assert s9.badge == "degraded"


def test_auto_usage_tracks_calls_wins_errors_and_resting():
    from prontus.planners.auto import Auto
    from prontus.planners.base import Ask, End, PlannerError
    from prontus.types import Snapshot

    class FakePlanner:
        def __init__(self, name, reply):
            self.name, self.reply, self.sees, self.about = name, reply, False, ""

        def plan(self, ask):
            if isinstance(self.reply, Exception):
                raise self.reply
            yield self.reply

        def warm(self): ...
        def close(self): ...

    quick = FakePlanner("Local", End("done", say="ok"))
    strong = FakePlanner("Cloud", PlannerError("Cloud limit reached, resets at 5:00 pm"))
    auto = Auto(quick, strong, battery=lambda: False)
    ask = Ask("open Notes", Snapshot("Finder"))
    list(auto.plan(ask))
    usage = auto.usage()
    assert usage["used"] == "Local"
    assert usage["degraded"] is False
    local_row = next(r for r in usage["models"] if r["name"] == "Local")
    assert local_row["calls"] == 1 and local_row["wins"] == 1 and local_row["errors"] == 0

    hard_ask = Ask("compare and explain this", Snapshot("Finder"), hard=True)
    list(auto.plan(hard_ask))
    usage2 = auto.usage()
    assert usage2["degraded"] is True
    cloud_row = next(r for r in usage2["models"] if r["name"] == "Cloud")
    assert cloud_row["state"] == "resting" and cloud_row["errors"] == 1 and cloud_row["remaining_s"] > 0


def test_window_html_has_timeline_scrubber_and_quota_hud():
    html = files("prontus").joinpath("window.html").read_text()
    assert "function stepTimeline(" in html
    assert "ArrowLeft" in html and "ArrowRight" in html
    assert "Usage this session" in html
    assert "Quota limited" in html
    assert "innerHTML" not in html


def test_is_current_rejects_unknown_region():
    with pytest.raises(ValueError):
        is_current(UIState(), "nonexistent", 0)


def test_bar_has_no_auto_mic_on_paths():
    bar_src = files("prontus").joinpath("bar.py").read_text()

    # Startup run() must never auto-call toggle_mic from a marker file or call sharing.keep().
    run_body = bar_src[bar_src.index("def run(self"):bar_src.index("def _renew(self")]
    assert "toggle_mic" not in run_body
    assert "sharing.keep" not in run_body
    assert "sharing.start" not in run_body

    # _renew() must not touch a listening marker file to re-enable mic on restart.
    renew_body = bar_src[bar_src.index("def _renew(self"):bar_src.index("# ---- requests")]
    assert '"listening").touch()' not in renew_body

    # Unlock in away() must never auto-call toggle_mic or sharing.keep.
    away_body = bar_src[bar_src.index("def away(self"):bar_src.index("def _learn_voice(self")]
    assert "sharing.keep" not in away_body
    unlock_branch = away_body[away_body.index("else:"):]
    assert "toggle_mic" not in unlock_branch

    # toggle_mic() while locked must never queue _was_on = True.
    mic_body = bar_src[bar_src.index("def toggle_mic(self"):bar_src.index("def _load_voice(self")]
    assert "self._was_on = True" not in mic_body


def test_bar_and_look_safety_guards_and_no_emoji():
    for name in ("ui_state.py", "bar.py", "look.py", "shapes.py"):
        text = files("prontus").joinpath(name).read_text()
        assert not re.search("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]", text), name

    look_src = files("prontus").joinpath("look.py").read_text()
    fly_body = look_src[look_src.index("def fly(self"):look_src.index("def _act(self")]
    assert "_act_turn" in fly_body
    assert "callLater(seconds * 0.8, self._act" not in fly_body

    bar_src = files("prontus").joinpath("bar.py").read_text()
    apply_body = bar_src[bar_src.index("def apply(self"):bar_src.index("def switched(self")]
    assert "cfg.offline" in apply_body and "self.sharing.stop" in apply_body and "cfg.live_always" in apply_body

    reply_body = bar_src[bar_src.index("def _reply(self"):bar_src.index("def _say(self")]
    assert "Modal.SAFETY_CONFIRM" in reply_body and "self.card.isVisible()" in reply_body

    card_body = bar_src[bar_src.index("def _show_card(self"):bar_src.index("def settle(self")]
    assert "card_timer" in card_body and "_tick_card" in card_body and "bubble.orderOut_" in card_body

    ask_body = bar_src[bar_src.index("def ask(self"):bar_src.index("def ask_from_window(self")]
    assert "_try_aside" in ask_body and "Turn.CHAT" in ask_body
