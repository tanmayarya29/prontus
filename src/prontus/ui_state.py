"""Pure-Python hierarchical UI state reducer for the floating bar and overlays.

No AppKit imports: this module models orthogonal UI regions so transitions, mutual
exclusion, stale-timer cancellation, and modal live-mic muting can be unit-tested
anywhere without macOS GUI frameworks.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any


class Shell(Enum):
    MINI = "mini"
    WIDE_PASSIVE = "wide_passive"
    WIDE_KEY = "wide_key"
    HIDDEN = "hidden"


class Activity(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    HEARING = "hearing"
    THINKING = "thinking"
    WORKING = "working"
    DONE = "done"
    STOPPED = "stopped"


class Modal(Enum):
    NONE = "none"
    SAFETY_CONFIRM = "safety_confirm"
    ASK_WORDS = "ask_words"
    CONSENT_SHARE = "consent_share"
    CONSENT_ONLINE_EAR = "consent_online_ear"
    VOICE_ENROLL = "voice_enroll"


_REST_ACTIVITIES = frozenset({Activity.IDLE, Activity.LISTENING})
_TERMINAL_ACTIVITIES = frozenset({Activity.IDLE, Activity.LISTENING, Activity.DONE, Activity.STOPPED})
_PANE_MODALS = frozenset({Modal.ASK_WORDS, Modal.CONSENT_SHARE, Modal.CONSENT_ONLINE_EAR, Modal.VOICE_ENROLL})


@dataclass(frozen=True)
class LiveState:
    active: bool = False
    connected: bool = False
    app: str = ""
    provider: str = ""


@dataclass(frozen=True)
class HealthFlags:
    accessibility: bool = True
    screen_capture: bool = True
    witness_active: bool = False
    offline: bool = False
    mic_on: bool = False
    low_disk: bool = False
    quota_degraded: bool = False

    @property
    def degraded(self) -> bool:
        return not self.accessibility


@dataclass(frozen=True)
class UIState:
    shell: Shell = Shell.WIDE_PASSIVE
    activity: Activity = Activity.IDLE
    held: bool = False
    modal: Modal = Modal.NONE
    live: LiveState = field(default_factory=LiveState)
    health: HealthFlags = field(default_factory=HealthFlags)

    # Surface visibility invariants.
    bubble_visible: bool = False
    pane_visible: bool = False
    card_deadline: float | None = None

    # Monotonic generation tokens for stale-callback cancellation.
    shell_gen: int = 0
    activity_gen: int = 0
    modal_gen: int = 0
    live_gen: int = 0
    bubble_gen: int = 0
    pointer_gen: int = 0

    @property
    def live_muted(self) -> bool:
        """Digital silence interlock: live audio must be muted whenever any modal is active."""
        return self.modal is not Modal.NONE

    @property
    def card_visible(self) -> bool:
        return self.modal is Modal.SAFETY_CONFIRM

    @property
    def can_show_bubble(self) -> bool:
        return self.modal is not Modal.SAFETY_CONFIRM

    @property
    def mood(self) -> str:
        if self.modal is not Modal.NONE:
            return "asking"
        return self.activity.value

    @property
    def badge(self) -> str:
        """Single subtle ambient indicator priority for orb/bar."""
        if not self.health.accessibility:
            return "degraded"
        if self.live.active:
            return "live"
        if self.health.quota_degraded:
            return "quota"
        if self.health.witness_active:
            return "witness"
        return ""

    @property
    def resting_activity(self) -> Activity:
        return Activity.LISTENING if self.health.mic_on else Activity.IDLE

    def remaining_seconds(self, now: float) -> float | None:
        if self.card_deadline is None:
            return None
        return max(0.0, self.card_deadline - now)


def _as_enum(enum_cls: type[Enum], value: Any):
    if isinstance(value, enum_cls):
        return value
    return enum_cls(value)


def is_current(state: UIState, region: str, token: int) -> bool:
    """Return True if `token` still matches the region's current monotonic generation."""
    attr = f"{region}_gen"
    if not hasattr(state, attr):
        raise ValueError(f"unknown UI state region: {region!r}")
    return getattr(state, attr) == token


def reduce(state: UIState, event: str, **data: Any) -> UIState:  # noqa: C901, PLR0911, PLR0912
    """Pure reducer returning the next UIState for `event` and keyword payload."""
    token = data.get("token")

    # ---- shell
    if event == "shell.set":
        target = _as_enum(Shell, data["shell"])
        if target is state.shell:
            return state
        return replace(state, shell=target, shell_gen=state.shell_gen + 1)

    if event == "shell.show":
        target = Shell.WIDE_KEY if data.get("keyboard", True) else Shell.WIDE_PASSIVE
        if target is state.shell:
            return state
        return replace(state, shell=target, shell_gen=state.shell_gen + 1)

    if event == "shell.mini":
        if state.shell is Shell.MINI:
            return state
        return replace(state, shell=Shell.MINI, shell_gen=state.shell_gen + 1)

    if event == "shell.hide":
        if state.shell is Shell.HIDDEN:
            return state
        return replace(state, shell=Shell.HIDDEN, shell_gen=state.shell_gen + 1)

    # ---- activity & pointer
    if event == "activity.set":
        if token is not None and token != state.activity_gen:
            return state
        target = _as_enum(Activity, data["activity"])
        held = data.get("held", False if target in _TERMINAL_ACTIVITIES else state.held)
        ptr_gen = state.pointer_gen + (1 if target in _TERMINAL_ACTIVITIES else 0)
        if target is state.activity and bool(held) == state.held and ptr_gen == state.pointer_gen:
            return state
        return replace(
            state,
            activity=target,
            held=bool(held),
            activity_gen=state.activity_gen + 1,
            pointer_gen=ptr_gen,
        )

    if event == "activity.hold":
        if token is not None and token != state.activity_gen:
            return state
        on = bool(data.get("on", True))
        if on == state.held:
            return state
        return replace(state, held=on, activity_gen=state.activity_gen + 1)

    if event == "activity.rest":
        if token is not None and token != state.activity_gen:
            return state
        target = state.resting_activity
        if target is state.activity and not state.held:
            return replace(state, pointer_gen=state.pointer_gen + 1)
        return replace(
            state,
            activity=target,
            held=False,
            activity_gen=state.activity_gen + 1,
            pointer_gen=state.pointer_gen + 1,
        )

    if event == "pointer.start":
        return replace(state, pointer_gen=state.pointer_gen + 1)

    # ---- exclusive modal slot
    if event == "modal.open":
        modal = _as_enum(Modal, data["modal"])
        if modal is Modal.NONE:
            return reduce(state, "modal.close", token=token)
        # Never let a lower-priority modal clobber an open safety confirmation card.
        if state.modal is Modal.SAFETY_CONFIRM and modal is not Modal.SAFETY_CONFIRM and not data.get("force", False):
            return state
        timeout = data.get("timeout")
        now = float(data.get("now", 0.0))
        deadline = (now + float(timeout)) if (modal is Modal.SAFETY_CONFIRM and timeout is not None) else None
        pane_vis = modal in _PANE_MODALS
        return replace(
            state,
            modal=modal,
            modal_gen=state.modal_gen + 1,
            card_deadline=deadline,
            bubble_visible=False,
            bubble_gen=state.bubble_gen + (1 if state.bubble_visible else 0),
            pane_visible=pane_vis,
        )

    if event == "modal.close":
        if token is not None and token != state.modal_gen:
            return state
        expected = data.get("modal")
        if expected is not None and state.modal is not _as_enum(Modal, expected):
            return state
        if state.modal is Modal.NONE:
            return state
        pane_vis = False if state.modal in _PANE_MODALS else state.pane_visible
        return replace(
            state,
            modal=Modal.NONE,
            modal_gen=state.modal_gen + 1,
            card_deadline=None,
            pane_visible=pane_vis,
        )

    # ---- bubble / pane mutual exclusion
    if event == "bubble.show":
        # Safety confirmation card always owns the foreground; never overlap it with a bubble.
        if state.modal is Modal.SAFETY_CONFIRM:
            return state
        return replace(
            state,
            bubble_visible=True,
            bubble_gen=state.bubble_gen + 1,
            pane_visible=False if state.modal is Modal.NONE else state.pane_visible,
        )

    if event == "bubble.hide":
        if token is not None and token != state.bubble_gen:
            return state
        if not state.bubble_visible:
            return state
        return replace(state, bubble_visible=False, bubble_gen=state.bubble_gen + 1)

    if event == "pane.show":
        if state.modal is Modal.SAFETY_CONFIRM:
            return state
        return replace(
            state,
            pane_visible=True,
            bubble_visible=False,
            bubble_gen=state.bubble_gen + (1 if state.bubble_visible else 0),
        )

    if event == "pane.hide":
        if not state.pane_visible:
            return state
        return replace(state, pane_visible=False)

    # ---- live sharing
    if event == "live.start":
        app = str(data.get("app", state.live.app))
        provider = str(data.get("provider", state.live.provider))
        return replace(
            state,
            live=LiveState(active=True, connected=False, app=app, provider=provider),
            live_gen=state.live_gen + 1,
        )

    if event == "live.connected":
        app = str(data.get("app", state.live.app))
        provider = str(data.get("provider", state.live.provider))
        return replace(
            state,
            live=LiveState(active=True, connected=True, app=app, provider=provider),
            live_gen=state.live_gen + 1,
        )

    if event == "live.app":
        if not state.live.active:
            return state
        app = str(data.get("app", ""))
        if app == state.live.app:
            return state
        return replace(state, live=replace(state.live, app=app), live_gen=state.live_gen + 1)

    if event == "live.stop":
        if token is not None and token != state.live_gen:
            return state
        if not state.live.active and not state.live.connected:
            return state
        return replace(state, live=LiveState(), live_gen=state.live_gen + 1)

    # ---- ambient health flags
    if event == "health.set":
        allowed = {"accessibility", "screen_capture", "witness_active", "offline", "mic_on", "low_disk", "quota_degraded"}
        updates = {k: bool(v) for k, v in data.items() if k in allowed}
        if not updates:
            return state
        new_health = replace(state.health, **updates)
        if new_health == state.health:
            return state
        activity = state.activity
        activity_gen = state.activity_gen
        if "mic_on" in updates and activity in _REST_ACTIVITIES:
            target = Activity.LISTENING if new_health.mic_on else Activity.IDLE
            if target is not activity:
                activity = target
                activity_gen += 1
        return replace(state, health=new_health, activity=activity, activity_gen=activity_gen)

    raise ValueError(f"unknown UI state event: {event!r}")
