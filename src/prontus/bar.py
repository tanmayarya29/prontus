"""The floating bar: type or talk, watch each step, and watch the arrow go where things happen."""

from __future__ import annotations

import queue
import re
import subprocess
import threading
import time
import traceback
from collections.abc import Callable

import objc
import Quartz
from AppKit import (
    NSAccessibilityAnnouncementKey,
    NSAccessibilityAnnouncementRequestedNotification,
    NSAccessibilityPostNotificationWithUserInfo,
    NSAccessibilityPriorityHigh,
    NSAccessibilityPriorityKey,
    NSAppearance,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSAttributedString,
    NSBackingStoreBuffered,
    NSColor,
    NSEvent,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSMakeRect,
    NSMenu,
    NSMenuItem,
    NSMutableAttributedString,
    NSPanel,
    NSPasteboard,
    NSScreen,
    NSStatusBar,
    NSTextField,
    NSTrackingArea,
    NSVariableStatusItemLength,
    NSView,
    NSVisualEffectView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskNonactivatingPanel,
    NSWorkspace,
)  # fmt: skip
from Foundation import NSBundle, NSDistributedNotificationCenter, NSObject, NSProcessInfo
from PyObjCTools import AppHelper
from rapidfuzz import fuzz

from prontus import app, cards, look, ui_state
from prontus.accent import Accent
from prontus.attention import Attention
from prontus.backends.mac import MARK, InputWatch, can_see_screen, idle, locked, trusted
from prontus.config import PACE, Config, set_value
from prontus.eager import Begun, Eager, harmless, lead, rest_of
from prontus.engine import Engine
from prontus.goal import changes, goes_on
from prontus.hindi import is_hindi
from prontus.intent import ALOUD, CLEARS, SILENT, ends_share, is_no, is_stop, is_yes, is_yes_to, wants_share, wants_whole
from prontus.listen import HOLD
from prontus.listen import Desk as Ear
from prontus.nextstep import NextStep
from prontus.permit import Permit
from prontus.personal import parse_moment
from prontus.power import Awake, Fresh, first_in_line, free_disk, on_battery, reopen, tight
from prontus.reflex import SITES
from prontus.safety import certain_loss
from prontus.sharing import Sharing
from prontus.told import searched, told
from prontus.turn import Turn, asks, bare, does, settled, sort, trails_off, worth_holding
from prontus.types import Rect, Snapshot, Step
from prontus.voice import going_on
from prontus.whose import FORGET, LEARN, SENTENCES, Whose
from prontus.witness import IDLE, Lookout, Witness

WIDTH, HEIGHT, MINI, CARD_WIDTH = 340, 42, 42, 420
IDLE_HINT = "Return to run. Esc twice to stop."
OFFER = 12.0  # seconds a suggestion of the next step stays
STOP_WORDS = {"stop", "stop it", "stop that", "cancel", "cancel that",
              "ruko", "bas karo", "stop now", "ruk jao", "bas", "band karo", "रुको", "रुक जाओ", "बस", "बंद करो"}
YES = {"yes", "yeah", "haan", "ha", "do it", "go ahead", "kar do", "हाँ", "हां", "कर दो"}
EVERYWHERE = NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary


class KeyPanel(NSPanel):
    # Borderless panels refuse the keyboard by default. This one takes it without making our app the active one.
    def canBecomeKeyWindow(self):
        return True


class BarDelegate(NSObject):
    def initWithBar_(self, bar):
        self = objc.super(BarDelegate, self).init()
        if self is not None:
            self.bar = bar
        return self

    def submit_(self, sender):
        text = str(sender.stringValue()).strip()
        if text:
            sender.setStringValue_("")
            self.bar.ask(text)

    def toggleBar_(self, sender):
        self.bar.toggle()

    def toggleMic_(self, sender):
        self.bar.toggle_mic()

    def toggleLogin_(self, sender):
        app.start_at_login(not app.starts_at_login())
        sender.setState_(app.starts_at_login())

    def toggleSpeak_(self, sender):
        self.bar.aloud(not self.bar._speak)
        sender.setState_(self.bar._speak)

    def window_(self, sender):
        self.bar.open_window()

    def stopNow_(self, sender):
        self.bar.stop()
        self.bar.status.setStringValue_("Stopped.")

    def share_(self, sender):
        self.bar.sharing.toggle()

    def small_(self, sender):
        self.bar.resize("mini")

    def wide_(self, sender):
        self.bar.resize("wide")

    def toggleSize_(self, sender):
        self.bar.resize("wide" if self.bar._size == "mini" else "mini")

    def closeBubble_(self, sender):
        self.bar.dismiss_bubble()

    def closeCaption_(self, sender):
        self.bar.caption.hide(now=True)

    def menuNeedsUpdate_(self, menu):
        self.bar.refresh_menu(menu)

    def switchModel_(self, sender):
        spec = str(sender.representedObject() or "")
        if spec:
            self.bar.switch_model(spec)

    def yes_(self, sender):
        event = self.bar._app.currentEvent()
        # Only a real press counts. A click that software made, ours included, carries a mark or is no mouse event at all.
        if event is not None and event.type() in {2, 25} and event.CGEvent() is not None and \
                Quartz.CGEventGetIntegerValueField(event.CGEvent(), Quartz.kCGEventSourceUserData) != MARK:
            self.bar.settle(True)

    def no_(self, sender):
        self.bar.settle(False)

    def right_(self, sender):
        self.bar.rate(True)

    def wrong_(self, sender):
        self.bar.rate(False)

    def locked_(self, note):
        self.bar.away(True)

    def unlocked_(self, note):
        self.bar.away(False)

    def switched_(self, note):
        self.bar.switched()

    def quit_(self, sender):
        AppHelper.stopEventLoop()


class Dictated(str):
    """Words to type as they are, not a request."""


class _Echo:
    """The status line of the wide bar. Its words also go to the caption beside the small icon."""

    def __init__(self, label, tell: Callable[[str], None]):
        self._label, self._tell = label, tell

    def quietly(self, text: str) -> None:
        self._label.setStringValue_(text)

    def setStringValue_(self, text: str) -> None:  # noqa: N802  the name AppKit uses
        self._label.setStringValue_(text)
        self._tell(text)


def aside(x: float, size: float, mouse_x: float, left: float, right: float) -> float:
    """Where the small icon goes so that the pointer can reach what is under it: one step to the side away from the pointer."""
    step = size + 12
    first, second = (x - step, x + step) if mouse_x >= x + size / 2 else (x + step, x - step)
    return first if left <= first <= right - size else second


class Orb(NSView):
    """The small icon. Click it to open the bar, drag it to move it. It steps aside when the pointer first comes to it, so
    that it never keeps anybody from what is under it; follow it and it stays."""

    home = None  # where it stepped aside from, until the pointer has gone

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        # entered and left, also while another app is in front
        self.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(self.bounds(), 0x01 | 0x80, self, None))

    def mouseEntered_(self, event):
        if self.home is not None or NSEvent.pressedMouseButtons():
            return  # already out of the way, or something is being dragged onto it
        window = self.window()
        here, screen = window.frame(), (window.screen() or NSScreen.mainScreen()).visibleFrame()
        self.home = (here.origin.x, here.origin.y)
        x = aside(here.origin.x, here.size.width, NSEvent.mouseLocation().x, screen.origin.x, screen.origin.x + screen.size.width)
        self._move(x, here.origin.y)
        AppHelper.callLater(0.6, self._back)

    @objc.python_method
    def _move(self, x, y):
        frame = self.window().frame()
        self.window().setFrame_display_animate_(NSMakeRect(x, y, frame.size.width, frame.size.height), True, not look.still())

    @objc.python_method
    def _back(self):
        if self.home is None:
            return
        mouse, frame = NSEvent.mouseLocation(), self.window().frame()
        near = any(abs(mouse.x - x - frame.size.width / 2) < 90 and abs(mouse.y - y - frame.size.height / 2) < 90
                   for x, y in (self.home, (frame.origin.x, frame.origin.y)))
        if near and self.window().isVisible():
            AppHelper.callLater(0.6, self._back)
            return
        home, self.home = self.home, None
        self._move(*home)

    def isAccessibilityElement(self):
        return True

    def accessibilityRole(self):
        return "AXButton"

    def accessibilityLabel(self):
        return f"Open {self.bar.engine.name}"

    def accessibilityPerformPress(self):
        self.bar.show()
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        self.was, self.at, self.moved = self.window().frame().origin, NSEvent.mouseLocation(), False

    def mouseDragged_(self, event):
        now = NSEvent.mouseLocation()
        dx, dy = now.x - self.at.x, now.y - self.at.y
        self.moved = self.moved or abs(dx) + abs(dy) > 4
        if self.moved:
            self.home = None  # dragged: where it is put is where it belongs
            self.window().setFrameOrigin_((self.was.x + dx, self.was.y + dy))

    def mouseUp_(self, event):
        if not self.moved:
            if self.home is not None:  # it had stepped aside: back to its place, so that clicks never walk it across the screen
                self.window().setFrameOrigin_(self.home)
                self.home = None
            self.bar.show()


_SHOW_CARD = re.compile(r"(?:show|open|bring back|bring)(?: me)?(?: the| that| my| last)*(?: card| list| table)(?: again| back)?|(?:card|list) (?:wapas |phir se |fir se )?(?:dikhao|dikha do|lao)", re.I)
_NTH = {"first": 0, "1": 0, "1st": 0, "pehla": 0, "pehli": 0, "second": 1, "2": 1, "2nd": 1, "two": 1, "dusra": 1, "doosra": 1, "dusri": 1, "third": 2, "3": 2, "3rd": 2, "three": 2,
        "teesra": 2, "fourth": 3, "4": 3, "four": 3, "fifth": 4, "5": 4, "five": 4, "last": -1}
_AGAINST = re.compile(r"\b(?:not|no|neither|none|don'?t|nahi|mat|other|except|moment|wait)\b", re.I)


def pick_choice(words: str, choices: list[str]) -> str:
    """The choice that was meant: by its number, or by enough of its words. Empty if none, if two fit, or if it was turned down."""
    said = re.sub(r"[^\w ]", "", words.lower()).split()
    if not choices or not said or _AGAINST.search(words) or len(said) > 8:
        return ""
    if len(said) <= 4 and (nth := next((_NTH[w] for w in said if w in _NTH), 0 if said == ["one"] else None)) is not None and nth < len(choices):
        return choices[nth]
    fits = sorted(((fuzz.token_set_ratio(" ".join(said), c.lower()), c) for c in choices), reverse=True)
    if fits[0][0] < 80 or len(fits) > 1 and fits[0][0] - fits[1][0] < 8:
        return ""
    return fits[0][1]


class Bar:
    def __init__(self, engine: Engine, cfg: Config, listener_factory=None):
        self.engine, self.cfg, self._make_listener, self._speak = engine, cfg, listener_factory, cfg.speak
        self._listener, self._loading, self._voice, self._voices = None, False, None, None
        self._mood_turn = self._bubble_turn = self._idle_turn = self._card_turn = None
        self._window, self._size = None, "wide"
        self._pane, self._pinned, self._last_card = None, [], None  # the card on screen, those that were pinned, and the last answer
        self._ui = ui_state.UIState(
            health=ui_state.HealthFlags(
                accessibility=trusted(),
                screen_capture=can_see_screen(),
                offline=cfg.offline,
            )
        )
        self._mic_requested = self._locked_with_mic = False
        self._words: queue.Queue | None = None  # filled while a task waits for an answer
        engine.ask_words = self._ask_words
        self._answer_box: queue.Queue = queue.Queue()
        self._opened_at = self._asked_at = -1e9  # when the microphone was switched on, and when we last asked something
        engine.confirm, engine.withdraw = self._ask_owner, lambda: AppHelper.callAfter(self.settle, False)
        self._jobs: queue.Queue[tuple[str, bool, queue.Queue | None]] = queue.Queue()
        self._keys, self.allow_scripts = cfg.keys, cfg.allow_scripts
        engine.emit, engine.on_target = self._on_event, self._on_target
        self.attention = Attention(engine.name, self._is_sure, cfg.careful)
        self._eager, self._started = Eager(self._certain), False
        self._spoken = -1e9
        self._asked_why = self._part = ""
        self._ear, self._asked_step, self._awake, self._fresh = Ear(), None, Awake(), Fresh()
        self._easel = None    # where a drawing appears while it is drawn
        self._ended = -1e9  # when the last request was finished
        self._early = ""  # what was begun with before the owner had finished
        self._accent = Accent(cfg.home / "accent.json")
        self._offered = self._consent = False  # the question about the ear online
        self._local_models: list[str] = []
        self._saved_services: list[str] = []
        self._has_claude = False
        self._models_at = -1e9
        self.permit = Permit(self)
        self._witness(engine)
        engine.bold = cfg.few_questions
        if cfg.history:
            engine.goals.back(cfg.home / "goal.json")
        self._painter()
        self.sharing = Sharing(self)
        self.next = NextStep(engine.history, self._only_opens, cfg.home / "next.json")
        self.whose, self._was_on = Whose(cfg.home), False  # whose voice it is; and whether the microphone was on before the screen was locked
        self.whose.on = cfg.own_voice
        names = NSBundle.mainBundle().infoDictionary()  # or the Dock would say "python"
        try:
            names["CFBundleName"] = engine.name
        except (TypeError, AttributeError):
            pass
        NSProcessInfo.processInfo().setProcessName_(engine.name)
        self._app = NSApplication.sharedApplication()
        self._app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self._delegate = BarDelegate.alloc().initWithBar_(self)
        self._build()
        self._watch = InputWatch(running=lambda: engine.interruptible, on_stop=self.stop, pause_on_mouse=cfg.pause_on_mouse,
                                 keys={k: self._key_action(what) for k, what in self._keys.items()})
        self._watch.start()
        NSWorkspace.sharedWorkspace().notificationCenter().addObserver_selector_name_object_(
            self._delegate, "switched:", "NSWorkspaceDidActivateApplicationNotification", None)
        for what, name in (("locked:", "com.apple.screenIsLocked"), ("unlocked:", "com.apple.screenIsUnlocked")):
            NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(self._delegate, what, name, None)
        AppHelper.callLater(1, self._check_permission)
        threading.Thread(target=self._work, daemon=True, name="worker").start()
        AppHelper.callLater(20, lambda: threading.Thread(target=self._get_ready, daemon=True, name="fetch").start())

    def _dispatch(self, event: str, **kw) -> ui_state.UIState:
        self._ui = ui_state.reduce(self._ui, event, **kw)
        return self._ui

    def _witness_active(self) -> bool:
        witness = getattr(self.engine, "witness", None)
        over = getattr(witness, "_over", None)
        return bool(witness is not None and not (over is not None and over.is_set()) and self.cfg.watch and can_see_screen() and not locked())

    def _sync_badge(self) -> None:
        mic_on = self._listener is not None and self._listener.listening
        planner = getattr(self.engine, "planner", None)
        quota_fn = getattr(planner, "usage", None)
        quota_degraded = bool(quota_fn().get("degraded")) if callable(quota_fn) else False
        self._dispatch(
            "health.set",
            accessibility=trusted(),
            screen_capture=can_see_screen(),
            witness_active=self._witness_active(),
            offline=self.cfg.offline,
            mic_on=mic_on,
            quota_degraded=quota_degraded,
        )
        if self.sharing.live and not self._ui.live.connected:
            self._dispatch(
                "live.connected",
                app=getattr(self.sharing, "_app", ""),
                provider=getattr(self.sharing, "provider", ""),
            )
        elif self.sharing.on and not self._ui.live.active:
            self._dispatch(
                "live.start",
                app=getattr(self.sharing, "_app", ""),
                provider=getattr(self.sharing, "provider", ""),
            )
        elif not self.sharing.on and self._ui.live.active:
            self._dispatch("live.stop")
        badge = self._ui.badge
        orb_tip = f"{self.engine.name}. Click to open, drag to move"
        if hasattr(self, "orb_face") and hasattr(self, "orb"):
            self.orb_face.badge(badge, self.orb.contentView(), orb_tip)
        if hasattr(self, "face") and hasattr(self, "_back"):
            self.face.badge(badge, self._back, self.engine.name)

    def _try_aside(self, text: str) -> str:
        """Answer a quick question or run a harmless side command without disturbing the active task."""
        if done := self.engine.aside(text):
            return done
        if (chat := getattr(self.engine, "chat_aside", None)) is not None and (reply := chat(text)):
            return reply
        if (answers := getattr(self.engine, "answers", None)) is not None and (reply := answers.reply(text)):
            return reply
        plain = text.lower().strip(" .!?।")
        if re.fullmatch(r"(?:what are you doing|what is running|status|progress|are you (?:done|finished)|kya kar rahe ho|kitna hua)", plain):
            task = self.engine.task or ""
            goal = self.engine.goals.now
            if goal and getattr(goal, "parts", None):
                return f"Working on {task or goal.text} ({goal.at} of {len(goal.parts)} parts done)."
            return f"Working on: {task}" if task else "Working on your request."
        return ""

    def _show_aside(self, done: str, box: queue.Queue | None = None) -> None:
        self.status.setStringValue_(done)
        if not self.card.isVisible() and done:
            self._reply(done, rate=False, short=len(done) < 42)
        if box is not None:
            box.put({"ok": True, "message": done})

    def apply(self, cfg: Config, planner: bool = False) -> None:
        """New settings from the window, without a restart."""
        prev_live_always = self.cfg.live_always
        self.cfg, self._speak, self.allow_scripts = cfg, cfg.speak, cfg.allow_scripts
        self.engine.terminal, self.engine.confirm_all, self.engine.pace = cfg.terminal, cfg.confirm_all, PACE[cfg.pace]
        self.engine.offline = cfg.offline
        self.engine.few = self.engine.bold = cfg.few_questions
        self.whose.on = cfg.own_voice
        self.engine.history.on = cfg.history
        if cfg.name != self.engine.name:
            self.engine.rename(cfg.name)
        self.attention = Attention(cfg.name, self._is_sure, cfg.careful)
        self._watch.set_keys({k: self._key_action(what) for k, what in cfg.keys.items()})
        self._watch.pause_on_mouse(cfg.pause_on_mouse)
        self._online_ear()
        self.sharing.voice(cfg.speak)
        cut_off = cfg.offline and not self.sharing.stays_here
        if self.sharing.on and (cut_off or (prev_live_always and not cfg.live_always)):
            reason = "Offline mode is on, so I stopped sharing" if cut_off else "Always-on sharing is off, so I stopped sharing"
            self.sharing.stop(reason, hold=False)  # a setting changed; nobody said "stop sharing"
            self._dispatch("live.stop")
            self.status.setStringValue_(reason)
        self._sync_badge()
        self._idle_later()

    def switched(self) -> None:
        """Another app came to the front. Get to know it now, so nobody waits for that later."""
        self.sharing.glimpse()
        if not self.engine.running:
            threading.Thread(target=self._meet, daemon=True, name="meet").start()

    def _meet(self) -> None:
        try:
            self.engine.meet()
        except Exception:  # an app that cannot be read is simply not learned
            pass

    def _certain(self, text: str) -> list[Step] | None:
        """The steps of a command that needs no model and no look at the screen."""
        plain = self.engine.understand(text)
        return self.engine.skills.match(plain) or self.engine.reflex.parse(plain, Snapshot(""))

    def _pick_out(self, text: str) -> str:
        """A clear command inside a long stretch of song or film: after our name, or the last words of it."""
        words = text.split()
        for n, word in enumerate(words):
            if n and (asked := self.attention.called(" ".join(words[n:]))) and word:
                return asked
        return next((" ".join(words[-n:]) for n in range(min(8, len(words)), 1, -1) if self._certain(" ".join(words[-n:]))), "")

    def _is_sure(self, text: str) -> bool:
        """True if this is a complete command that needs no model."""
        plain = self.engine.understand(text)
        return bool(self.engine.skills.match(plain) or self.engine.reflex.parse(plain, Snapshot("")) or
                    self.engine.lessons.means(text))

    # ---- window

    def _build(self) -> None:
        frame = NSScreen.mainScreen().visibleFrame()
        x = frame.origin.x + (frame.size.width - WIDTH) / 2
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        self.panel = KeyPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, frame.origin.y + 14, WIDTH, HEIGHT), style, NSBackingStoreBuffered, False)
        self.panel.setLevel_(Quartz.kCGFloatingWindowLevel)
        self.panel.setCollectionBehavior_(EVERYWHERE)
        self.panel.setOpaque_(False)
        self.panel.setBackgroundColor_(NSColor.clearColor())
        self.panel.setHidesOnDeactivate_(False)
        self.panel.setMovableByWindowBackground_(True)
        back = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, HEIGHT))
        back.setState_(1)
        back.setMaterial_(13)  # the dark glass of Apple's own floating panels
        back.setBlendingMode_(0)
        self._back = back
        back.setWantsLayer_(True)
        back.layer().setCornerRadius_(HEIGHT / 2)
        back.layer().setMasksToBounds_(True)
        back.layer().setBorderWidth_(0.5)
        back.layer().setBorderColor_(look.color((1, 1, 1), 0.16).CGColor())
        back.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
        look.tint(back, WIDTH, HEIGHT)
        self.panel.setContentView_(back)
        self.field = NSTextField.alloc().initWithFrame_(NSMakeRect(40, 10, WIDTH - 134, 22))
        self.field.setPlaceholderAttributedString_(NSAttributedString.alloc().initWithString_attributes_(
            f"Ask {self.engine.name}…", {NSForegroundColorAttributeName: look.color((1, 1, 1), 0.6), NSFontAttributeName: NSFont.systemFontOfSize_(13.5)}))
        self.field.setFont_(NSFont.systemFontOfSize_(13.5))
        self.field.setUsesSingleLineMode_(True)
        self.field.cell().setWraps_(False)
        self.field.cell().setScrollable_(True)
        self.field.setTarget_(self._delegate)
        self.field.setAction_("submit:")
        self.status = NSTextField.labelWithString_(IDLE_HINT)
        self.status.setFrame_(NSMakeRect(0, 0, 0, 0))
        self.status.setHidden_(True)
        self.field.setBezeled_(False)
        self.field.setDrawsBackground_(False)
        self.field.setFocusRingType_(0)
        back.addSubview_(self.field)
        back.addSubview_(self.status)
        self._buttons = [
            look.button(back, title, tip, bx, 7, 28, self._delegate, action, sign=sign, height=28, radius=14, symbol_size=11.5)
            for title, tip, bx, action, sign in (
                ("Microphone", "Microphone on or off", WIDTH - 94, "toggleMic:", "mic.fill"),
                ("Stop", "Stop. Esc twice does the same", WIDTH - 64, "stopNow:", "stop.fill"),
                ("Make small", "Shrink to the small icon", WIDTH - 34, "small:", "chevron.down"),
            )
        ]
        self.face = look.Logo(back, 10, 9, 24, self._loudness)
        self.glow = look.Glow(back, WIDTH, HEIGHT, HEIGHT / 2)
        self.orb = self._floating(NSMakeRect(frame.origin.x + frame.size.width - MINI - 16, frame.origin.y + 14, MINI, MINI), clicks=True)
        ball = Orb.alloc().initWithFrame_(NSMakeRect(0, 0, MINI, MINI))
        ball.bar = self
        ball.setToolTip_(f"{self.engine.name}. Click to open, drag to move")
        self.orb.setContentView_(ball)
        self.orb_face = look.Logo(ball, 7, 7, MINI - 14, self._loudness)
        self.orb.setHasShadow_(False)  # the logo has its own
        self.orb.setIgnoresMouseEvents_(False)  # so that the empty part around it can be clicked and dragged too

        self.bubble = self._floating(NSMakeRect(x, 0, CARD_WIDTH, 60), clicks=True)
        paper = look.glass(CARD_WIDTH, 60)
        self.bubble.setContentView_(paper)
        self.answer = NSTextField.wrappingLabelWithString_("")
        self.answer.setSelectable_(True)
        self.answer.setFont_(NSFont.systemFontOfSize_(13.5))
        paper.addSubview_(self.answer)
        self._rates = [
            look.button(paper, title, tip, CARD_WIDTH - rx, 10, 28, self._delegate, action, sign=sign, height=26, radius=8, symbol_size=12.5)
            for title, tip, rx, action, sign in (
                ("Right", "That was right", 72, "right:", "hand.thumbsup.fill"),
                ("Wrong", "That was wrong. It will not do it like that again", 38, "wrong:", "hand.thumbsdown.fill"),
            )
        ]
        self._close_bubble = look.button(
            paper, "Close", "Dismiss", CARD_WIDTH - 28, 30, 20, self._delegate, "closeBubble:",
            sign="xmark", height=20, radius=10, symbol_size=9.5,
        )

        self.card = self._floating(NSMakeRect(x, 0, CARD_WIDTH, 110), clicks=True)
        sheet = look.glass(CARD_WIDTH, 110)
        self.card.setContentView_(sheet)
        self.card_text = NSTextField.wrappingLabelWithString_("")
        self.card_text.setFont_(NSFont.systemFontOfSize_(13.5))
        sheet.addSubview_(self.card_text)
        self.card_timer = NSTextField.labelWithString_("")
        self.card_timer.setFont_(NSFont.systemFontOfSize_(11.5))
        self.card_timer.setTextColor_(NSColor.secondaryLabelColor())
        self.card_timer.setFrame_(NSMakeRect(16, 16, CARD_WIDTH - 196, 16))
        sheet.addSubview_(self.card_timer)
        self.card_bar = look.Quartz.CALayer.layer()
        self.card_bar.setFrame_(((0, 0), (CARD_WIDTH, 2)))
        self.card_bar.setBackgroundColor_(look.color(look.WARM, 0.85).CGColor())
        sheet.layer().addSublayer_(self.card_bar)
        look.button(sheet, "Don't", "Esc twice does the same", CARD_WIDTH - 176, 11, 76, self._delegate, "no:", height=28, radius=8)
        look.button(sheet, "Do it", "Only this once", CARD_WIDTH - 92, 11, 78, self._delegate, "yes:", strong=True, height=28, radius=8)

        whole = NSScreen.screens()[0].frame()
        sky = self._floating(NSMakeRect(0, 0, whole.size.width, whole.size.height), clicks=False)
        sky.setContentView_(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, whole.size.width, whole.size.height)))
        self.pointer = look.Pointer(sky)
        paper = self._floating(NSMakeRect(0, 0, whole.size.width, whole.size.height), clicks=False)
        paper.setContentView_(NSView.alloc().initWithFrame_(NSMakeRect(0, 0, whole.size.width, whole.size.height)))
        self.marks = look.Marks(paper, whole.size.width, whole.size.height)
        self.caption = look.Caption(
            self._floating(NSMakeRect(0, 0, look.Caption.WIDTH, 60), clicks=True),
            target=self._delegate,
            action="closeCaption:",
        )
        self.status = _Echo(self.status, self._captioned)
        self._mood()

        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.item.button().setImage_(look.image("menubar.png", 18, template=True))
        self.item.button().setToolTip_(self.engine.name)
        menu = NSMenu.alloc().init()
        menu.setDelegate_(self._delegate)
        self._menu_items: dict[str, object] = {}
        entries = (
            (f"Open {self.engine.name}…", "window:"),
            ("Hide Bar", "toggleBar:"),
            None,
            ("Microphone", "toggleMic:"),
            ("Live Talk", "share:"),
            ("Model", "modelSubmenu:"),
            None,
            ("Mini Icon", "toggleSize:"),
            ("Speak Replies", "toggleSpeak:"),
            ("Start at Login", "toggleLogin:"),
            None,
            (f"Quit {self.engine.name}", "quit:"),
        )
        self._model_menu = NSMenu.alloc().init()
        self._model_menu.setAutoenablesItems_(False)
        for entry in entries:
            if entry is None:
                menu.addItem_(NSMenuItem.separatorItem())
                continue
            title, action = entry
            if action == "modelSubmenu:":
                item = menu.addItemWithTitle_action_keyEquivalent_(title, None, "")
                item.setSubmenu_(self._model_menu)
            else:
                item = menu.addItemWithTitle_action_keyEquivalent_(title, action, "")
                item.setTarget_(self._delegate)
            self._menu_items[action] = item
        self.refresh_menu(menu)
        self.item.setMenu_(menu)

        # Without an Edit menu, Command-V and friends do nothing in the text box.
        main, edit_item, edit = NSMenu.alloc().init(), NSMenuItem.alloc().init(), NSMenu.alloc().initWithTitle_("Edit")
        own_item, own = NSMenuItem.alloc().init(), NSMenu.alloc().initWithTitle_(self.engine.name)
        own.addItemWithTitle_action_keyEquivalent_("Close Window", "performClose:", "w")
        own.addItemWithTitle_action_keyEquivalent_(f"Hide {self.engine.name}", "hide:", "h")
        own.addItemWithTitle_action_keyEquivalent_(f"Quit {self.engine.name}", "quit:", "q").setTarget_(self._delegate)
        main.addItem_(own_item)
        own_item.setSubmenu_(own)
        for title, action, key in (("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
                                   ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")):
            edit.addItemWithTitle_action_keyEquivalent_(title, action, key)
        main.addItem_(edit_item)
        edit_item.setSubmenu_(edit)
        self._app.setMainMenu_(main)

    @staticmethod
    def _floating(rect, clicks: bool):
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(rect, style, NSBackingStoreBuffered, False)
        panel.setLevel_(Quartz.kCGFloatingWindowLevel if clicks else Quartz.kCGScreenSaverWindowLevel)
        panel.setCollectionBehavior_(EVERYWHERE)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHidesOnDeactivate_(False)
        panel.setIgnoresMouseEvents_(not clicks)
        # macOS draws the shadow of a see-through window with a hard dark edge around everything in it. What needs one has its own.
        panel.setHasShadow_(False)
        return panel

    def _resting(self) -> str:
        return "listening" if self._listener is not None and self._listener.listening else "idle"

    def _mood(self, mood: str = "") -> None:
        """Everything that has a face or a colour changes together. Finished moods go back to resting by themselves."""
        self._mood_turn = turn = object()
        listening = self._listener is not None and self._listener.listening
        self._dispatch("health.set", mic_on=listening)
        mood = mood or self._resting()
        if mood in {"idle", "listening", "hearing", "thinking", "working", "done", "stopped"}:
            self._dispatch("activity.set", activity=mood)
        mood_gen = self._ui.activity_gen
        look.lit(self._buttons[0], listening)
        # Dimmed when there is nothing to stop. It stays enabled: Stop must never fail to work.
        speaking = self._voice is not None and self._voice.poll() is None
        busy = self.engine.running or self.engine.asking or self.sharing.on or speaking
        self._buttons[1].setAlphaValue_(0.45 if mood in {"idle", "listening"} and not busy else 1.0)
        for part in (self.face, self.glow, self.pointer, self.orb_face):
            part.set(mood)
        self._sync_badge()
        if self._window:
            self._window.tell({"mood": mood})
        if mood in {"done", "stopped"}:
            AppHelper.callLater(
                1.8,
                lambda: self._mood() if self._mood_turn is turn and ui_state.is_current(self._ui, "activity", mood_gen) else None,
            )

    # ---- cards

    def _card(self, card: dict, seconds: float | None = 45.0) -> None:
        """Show it, in the pane that is free. One that was pinned stays where it is."""
        from prontus.pane import Pane

        if self._ui.modal is ui_state.Modal.SAFETY_CONFIRM or self.card.isVisible():
            return  # never overlap an open safety confirmation card
        if self._pane is None or self._pane.pinned and self._pane.card and self._pane.card["kind"] != card["kind"]:
            if self._pane is not None:
                self._pinned = [p for p in self._pinned if p.pinned][-5:] + [self._pane]
            self._pane = Pane(self._floating(NSMakeRect(0, 0, 440, 120), clicks=True), self._card_place, self._card_does)
        self._bubble_turn = object()
        self.bubble.orderOut_(None)
        self._dispatch("bubble.hide")
        self._dispatch("pane.show")
        if card["kind"] not in {"plan", "question"}:
            self._last_card = card
        self._pane.show(cards.with_buttons(card), seconds)

    def _card_place(self, height: float):
        base = (self.orb if self._size == "mini" else self.panel).frame()
        space = NSScreen.mainScreen().visibleFrame()
        right = float(space.origin.x + space.size.width) - 440 - 16
        stacked = 24.0 * len([p for p in self._pinned if p.pinned])
        x = min(float(base.origin.x + base.size.width) - 440, right) - stacked
        y = float(base.origin.y + base.size.height) + 12 + stacked
        top = float(space.origin.y + space.size.height)
        return NSMakeRect(max(x, float(space.origin.x) + 8), y if y + height < top else max(top - height - 8, float(space.origin.y) + 8), 440, height)

    def _card_does(self, card: dict, act: str, n: int) -> None:
        """A button on a card. These are our own few actions; a card cannot bring one with it."""
        items = card.get("items") or []
        diary = getattr(self.engine.backend, "diary", None)
        match act:
            case "choice" if card.get("next"):
                self._pane.hide()
                self.ask(card["choices"][0])
            case "close" if card.get("next"):
                self.next.passed()
            case "choice":
                self._answer_words((card.get("choices") or [""])[n] if n < len(card.get("choices") or []) else "")
            case "close" if card.get("kind") == "question":
                self._answer_words(None)
            case "stop":
                self.stop()
            case "copy":
                board = NSPasteboard.generalPasteboard()
                board.clearContents()
                board.setString_forType_(cards.plain(card), "public.utf8-plain-text")
            case "type":
                self._pane.hide()
                self._jobs.put((Dictated(cards.plain(card)), True, None))
            case "notes":
                steps = [Step("open", text="Notes"), Step("press", keys="cmd+n"), Step("wait", seconds=0.5), Step("type", text=cards.plain(card))]
                threading.Thread(target=self.engine.act, args=(steps,), daemon=True).start()
            case "open_reminders" | "open_calendar":
                self.ask("open Reminders" if act == "open_reminders" else "open Calendar")
            case "link" if n < len(items) and items[n].get("url"):
                subprocess.Popen(["/usr/bin/open", items[n]["url"]])
            case "undo" if diary is not None:
                threading.Thread(target=diary.undo, daemon=True).start()
                AppHelper.callLater(0.9, self._pane.hide)
            case "remind" | "reminders" if diary is not None:
                chosen = items[n:n + 1] if act == "remind" else items

                def add() -> None:
                    good = [diary.remind(x["text"], parse_moment(x.get("when") or "")) for x in chosen]
                    AppHelper.callAfter(self.status.setStringValue_, f"Added {sum(good)} to Reminders" if any(good) else "Allow me in Privacy & Security > Reminders")

                threading.Thread(target=add, daemon=True).start()

    def _ask_words(self, question: str, choices: list[str], seconds: float) -> str | None:
        """Runs on the engine's thread, which stands still until there is an answer: said, typed or clicked."""
        box: queue.Queue = queue.Queue()
        self._words = box
        modal = (ui_state.Modal.CONSENT_SHARE if self.sharing.asking
                 else ui_state.Modal.CONSENT_ONLINE_EAR if self._consent
                 else ui_state.Modal.ASK_WORDS)
        modal_gen = self._dispatch("modal.open", modal=modal).modal_gen
        AppHelper.callAfter(self._mood, "asking")
        AppHelper.callAfter(self._card, cards.question(question, choices), None)
        AppHelper.callAfter(self.status.setStringValue_, question)
        if self._speak:
            self._say(question)
        try:
            return box.get(timeout=seconds)
        except queue.Empty:
            return None
        finally:
            self._words = None
            self._dispatch("modal.close", modal=modal, token=modal_gen)
            AppHelper.callAfter(self._question_over)

    def _painter(self) -> None:
        """The strongest model there is draws: the owner's Claude plan first, then Gemini."""
        if self.cfg.offline:
            return
        from prontus import models
        from prontus.painter import Painter, gemini
        from prontus.planners.claude_code import ClaudeCode, _find

        minds = [ClaudeCode().write] if _find() else []
        self.engine.painter = Painter([*minds, gemini(lambda: models.read_key("gemini"))])
        self.engine.painter.show = lambda svg: AppHelper.callAfter(self._draws, svg)

    def _draws(self, svg: str | None) -> None:
        """The drawing as far as it has got, with the arrow at what was just added."""
        if svg is None:
            if self._easel is not None:
                self._easel.away()
            return
        from Foundation import NSData

        from prontus import artist

        try:
            shapes, wide, high = artist.read(svg)
            data = artist.clean(svg).encode()
            image = NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(data, len(data)))
            if image is None or not image.isValid():
                return
            if self._easel is None:
                self._easel = look.Easel(self._floating(NSMakeRect(0, 0, 10, 10), clicks=False))
            left, top, k = self._easel.draw(image, wide, high)
            points = [p for line in shapes[-1].lines for p in line]
            x, y = (min(p[i] for p in points) / 2 + max(p[i] for p in points) / 2 for i in (0, 1))
            self.pointer.fly(left + min(max(x, 0), wide) * k, top - min(max(y, 0), high) * k, "draw")
        except (ValueError, IndexError):
            pass  # not readable at this moment; the next shape will be

    def aloud(self, on: bool) -> None:
        """Whether replies are spoken as well as written."""
        self._speak = self.cfg.speak = on
        set_value("speak", on)
        self.sharing.voice(on)

    def _witness(self, engine: Engine) -> None:
        """Eyes that stay open, on this Mac only."""
        backend = engine.backend
        if not hasattr(backend, "seen"):
            return

        def rests() -> bool:
            return not self.cfg.watch or not can_see_screen() or locked() or idle() > IDLE or engine.running or self.sharing.on

        engine.witness = Witness(backend.seen, backend.words_in, rests, lambda: on_battery() or tight())
        engine.look_out = self._look_out
        engine.witness.start()

    def _look_out(self, what: str) -> str:
        if not can_see_screen():
            threading.Thread(target=self.permit.ensure, daemon=True, name="permit").start()
            return "I need to see the screen for that. Switch Prontus on in the list that opens, then ask again"
        try:
            number, app = self.engine.backend.front_number()
        except Exception:
            return "There is no window in front to watch"

        def tell(text: str) -> None:
            AppHelper.callAfter(self._mood, "done")
            AppHelper.callAfter(self._reply, text, False)
            if self._speak:
                self._say(text)

        self.engine.witness.lookouts = [*self.engine.witness.lookouts[-4:], Lookout(
            what, app, lambda: None if locked() else self.engine.backend.window_frame(number), self.engine.backend.words_in, tell, time.monotonic())]
        return f"Watching this {app} window. You can go on with something else, but do not minimise it"

    def _question_over(self) -> None:
        if self._pane is not None and self._pane.card and self._pane.card["kind"] == "question":
            self._pane.hide()
            self._dispatch("pane.hide")
        if self.engine.running:
            self._mood("thinking")
        else:
            self._mood()

    def _answer_words(self, words: str | None) -> None:
        """What the owner answers. A number or a part of a choice means that choice."""
        if (box := self._words) is None:
            return
        offered = (self._pane.card or {}).get("choices") or [] if self._pane is not None else []
        if words and offered:
            words = pick_choice(words, offered) or words
        box.put(words)

    def _ask_owner(self, reason: str, step: Step) -> bool:
        """Runs on the engine's thread. Shows the card and waits. Silence, Stop and Don't all mean no."""
        while not self._answer_box.empty():
            self._answer_box.get_nowait()
        AppHelper.callAfter(self._show_card, reason, step)
        try:
            return self._answer_box.get(timeout=60) is True
        except queue.Empty:
            return False
        finally:
            AppHelper.callAfter(self._close_card, step)

    def _close_card(self, step: Step) -> None:
        if self._asked_step is not step and self.card.isVisible():
            return
        self._card_turn = object()
        self._asked_step = None
        self.card.orderOut_(None)
        self._dispatch("modal.close", modal=ui_state.Modal.SAFETY_CONFIRM)
        self._mood("working" if self.engine.running else "")

    def _tick_card(self, turn, deadline: float, total: float = 60.0) -> None:
        if self._card_turn is not turn or not self.card.isVisible():
            return
        left = max(0.0, deadline - time.monotonic())
        secs = int(left + 0.999)
        self.card_timer.setStringValue_(f"Cancels in {secs} s" if secs > 0 else "Cancelling…")
        ratio = max(0.0, min(1.0, left / total)) if total > 0 else 0.0
        look.Quartz.CATransaction.begin()
        look.Quartz.CATransaction.setDisableActions_(True)
        self.card_bar.setFrame_(((0, 0), (CARD_WIDTH * ratio, 2)))
        look.Quartz.CATransaction.commit()
        if left > 0:
            AppHelper.callLater(1.0, self._tick_card, turn, deadline, total)

    def _show_card(self, reason: str, step: Step) -> None:
        self._bubble_turn = object()
        self.bubble.orderOut_(None)
        if self._pane is not None and not self._pane.pinned:
            self._pane.hide()
            self._dispatch("pane.hide")
        now = time.monotonic()
        self._dispatch("modal.open", modal=ui_state.Modal.SAFETY_CONFIRM, timeout=60.0, now=now)
        self._card_turn = turn = object()
        self._mood("asking")
        self._asked_step, self._asked_why = step, reason
        serious = certain_loss(step) or "replace all" in reason
        text = f"{step.describe()}?\n{reason[:1].upper()}{reason[1:]}."
        if step.kind == "type":
            text += f"\n“{step.text[:400]}”"
        text = text[:820] + ("\nSay “yes, delete it” or “yes, pay”, or click. “No” leaves it." if serious else "\nSay yes or no, or click.")
        shown = NSMutableAttributedString.alloc().initWithString_attributes_(text, {NSFontAttributeName: NSFont.systemFontOfSize_(13.5), NSForegroundColorAttributeName: NSColor.labelColor()})
        first = len(text.split("\n")[0].encode("utf-16-le")) // 2  # AppKit counts in UTF-16
        shown.addAttribute_value_range_(NSFontAttributeName, NSFont.boldSystemFontOfSize_(13.5), (0, first))
        self.card_text.setAttributedStringValue_(shown)
        width = CARD_WIDTH - 36
        height = min(float(self.card_text.cell().cellSizeForBounds_(NSMakeRect(0, 0, width, 10000)).height), 320.0)
        self.card.setFrame_display_(self._above(height + 64), True)
        self.card.contentView().setFrame_(NSMakeRect(0, 0, CARD_WIDTH, height + 64))
        self.card_text.setFrame_(NSMakeRect(18, 48, width, height))
        self.card_timer.setFrame_(NSMakeRect(18, 16, CARD_WIDTH - 196, 16))
        self.card_timer.setStringValue_("Cancels in 60 s")
        self.card_bar.setBackgroundColor_(look.color(look.WARM if serious else look.ACCENT, 0.85).CGColor())
        look.Quartz.CATransaction.begin()
        look.Quartz.CATransaction.setDisableActions_(True)
        self.card_bar.setFrame_(((0, 0), (CARD_WIDTH, 2)))
        look.Quartz.CATransaction.commit()
        self.caption.hide()
        self.status.setStringValue_("Waiting for your answer")
        look.appear(self.card)
        self.card.orderFrontRegardless()
        # The card never takes the keyboard, so that a Return on its way cannot answer it. VoiceOver is told instead.
        NSAccessibilityPostNotificationWithUserInfo(self.card, NSAccessibilityAnnouncementRequestedNotification,
                                                    {NSAccessibilityAnnouncementKey: text, NSAccessibilityPriorityKey: NSAccessibilityPriorityHigh})
        AppHelper.callLater(1.0, self._tick_card, turn, now + 60.0, 60.0)

    def settle(self, yes: bool) -> None:
        self._answer_box.put(yes)

    def rate(self, good: bool) -> None:
        self.status.setStringValue_("Thanks." if good else "Tell me what you meant")
        self._reply(self.engine.feedback(good), rate=False)

    def _put_away(self) -> None:
        """A plan or a question that is over goes, unless it was pinned. Answers stay for as long as they were given."""
        if self._pane is not None and not self._pane.pinned and self._pane.card and self._pane.card["kind"] in {"plan", "question"}:
            self._pane.hide()
            self._dispatch("pane.hide")

    def _captioned(self, text: str) -> None:
        """Mirror status beside the mini icon, or briefly above the compact pill when active."""
        if not text or text == IDLE_HINT or self.card.isVisible() or self.bubble.isVisible():
            return
        if self._size == "mini":
            self.caption.doing(text, self.orb.frame(), 14.0 if self.engine.running else 3.2)
        else:
            self.caption.doing(text, self.panel.frame(), 14.0 if self.engine.running else 3.0, above=True)

    def _loudness(self) -> float:
        return self._listener.lift.loud if self._listener is not None else 0.0

    def _show_heard(self, text: str) -> None:
        self._dispatch("activity.set", activity=ui_state.Activity.HEARING)
        self.face.hear()
        self.orb_face.hear()
        if self._window:
            self._window.tell({"mood": "hearing", "level": self._loudness()})
        self.status.quietly(text)
        if not (self.card.isVisible() or self.bubble.isVisible()):
            if self._size == "mini":
                self.caption.heard(text, self.orb.frame())
            else:
                self.caption.heard(text, self.panel.frame(), above=True)

    def _say_live(self, text: str) -> None:
        """What is being said aloud, written along."""
        shown = text if len(text) < 170 else "…" + text[-168:]
        if self._size == "mini":
            self.caption.doing(shown, self.orb.frame(), 6.0)
        else:
            self.caption.doing(shown, self.panel.frame(), 6.0, above=True)

    def _above(self, height: float):
        """Room for a card over whichever of the two is on screen, centered and never off its edges."""
        base = (self.orb if self._size == "mini" else self.panel).frame()
        space = NSScreen.mainScreen().visibleFrame()
        centered = float(base.origin.x) + (float(base.size.width) - CARD_WIDTH) / 2
        left = max(float(space.origin.x) + 8, min(centered, float(space.origin.x + space.size.width) - CARD_WIDTH - 8))
        up = float(base.origin.y) + float(base.size.height) + 10
        if up + height > float(space.origin.y + space.size.height):
            up = float(base.origin.y) - height - 10
        return NSMakeRect(left, up, CARD_WIDTH, height)

    # ---- small and wide

    def resize(self, size: str) -> None:
        if size == self._size:
            return
        self._size = size
        self._dispatch("shell.mini" if size == "mini" else "shell.show", keyboard=False)
        old, new = (self.panel, self.orb) if size == "mini" else (self.orb, self.panel)
        old.orderOut_(None)
        look.appear(new)
        new.orderFrontRegardless()
        self._sync_badge()

    def _idle_later(self) -> None:
        """In "auto", shrink to the icon once nothing has happened for a while."""
        self._idle_turn = turn = object()
        if self.cfg.tray == "mini" or (self.cfg.tray == "auto" and self.panel.isVisible()):
            def shrink() -> None:
                if self._idle_turn is turn and not self.engine.running and not self.panel.isKeyWindow():
                    self.resize("mini")
            AppHelper.callLater(2 if self.cfg.tray == "mini" else 8, shrink)
        elif self.cfg.tray == "wide" and self._size == "mini":
            self.resize("wide")

    def _refresh_local_models(self) -> None:
        if time.monotonic() - self._models_at < 30:
            return
        self._models_at = time.monotonic()

        def fetch() -> None:
            from prontus import models
            from prontus.machine import which

            endpoint = self.cfg.endpoint if self.cfg.planner == "ollama" else "http://127.0.0.1:11434"
            self._local_models = sorted(models.installed(endpoint))
            self._has_claude = bool(which("claude"))
            self._saved_services = [name for name in models.SERVICES if models.read_key(name)]

        threading.Thread(target=fetch, daemon=True, name="local-models").start()

    def _model_label(self) -> str:
        name = self.cfg.model_name or {"none": "None", "claude-code": "Claude"}.get(self.cfg.planner, self.cfg.planner)
        return name if len(name) <= 22 else name[:21] + "…"

    def switch_model(self, spec: str) -> None:
        """One-click model switch from the menu bar, preserving active goal and conversation state."""
        from prontus import models, planners
        from prontus.config import replace as cfg_replace

        kind, _, value = spec.partition(":")
        if kind == "ollama" and value:
            trial = cfg_replace(self.cfg, planner="ollama", model=value, base_url="")
            values = {"planner": "ollama", "model": value, "base_url": ""}
            label = value
        elif kind == "claude-code" and not self.cfg.offline:
            trial = cfg_replace(self.cfg, planner="claude-code", model="", base_url="")
            values = {"planner": "claude-code", "model": "", "base_url": ""}
            label = "Claude"
        elif kind == "service" and value in models.SERVICES and not self.cfg.offline:
            svc = models.SERVICES[value]
            trial = cfg_replace(self.cfg, planner="openai", model=svc.model, base_url=svc.base)
            values = {"planner": "openai", "model": svc.model, "base_url": svc.base}
            label = value.capitalize()
        else:
            return

        def go() -> None:
            try:
                planner = planners.make(trial)
                self.engine.use(planner)
                for k, v in values.items():
                    set_value(k, v)
                self.cfg = trial
                AppHelper.callAfter(self.status.setStringValue_, f"Switched to {label}")
                AppHelper.callAfter(self._sync_badge)
                if planner is not None:
                    planner.warm()
            except Exception as e:
                AppHelper.callAfter(self.status.setStringValue_, f"Could not switch model: {type(e).__name__}")

        threading.Thread(target=go, daemon=True, name="switch-model").start()

    def refresh_menu(self, menu=None) -> None:
        items = getattr(self, "_menu_items", {})
        if item := items.get("toggleBar:"):
            shown = self.panel.isVisible() or self.orb.isVisible()
            item.setTitle_("Hide Bar" if shown else "Show Bar")
        if item := items.get("toggleMic:"):
            item.setState_(1 if self._listener is not None and self._listener.listening else 0)
        if item := items.get("share:"):
            item.setState_(1 if self.sharing.on else 0)
        if item := items.get("toggleSize:"):
            item.setState_(1 if self._size == "mini" else 0)
        if item := items.get("toggleSpeak:"):
            item.setState_(1 if self._speak else 0)
        if item := items.get("toggleLogin:"):
            item.setState_(1 if app.starts_at_login() else 0)
        if (item := items.get("modelSubmenu:")) and hasattr(self, "_model_menu"):
            self._refresh_local_models()
            item.setTitle_(f"Model: {self._model_label()}")
            sub = self._model_menu
            sub.removeAllItems()
            tags = list(dict.fromkeys([
                *([self.cfg.model_name] if self.cfg.planner == "ollama" and self.cfg.model_name else []),
                *self._local_models,
            ]))
            for tag in tags:
                row = sub.addItemWithTitle_action_keyEquivalent_(f"{tag} (local)", "switchModel:", "")
                row.setTarget_(self._delegate)
                row.setRepresentedObject_(f"ollama:{tag}")
                row.setState_(1 if self.cfg.planner == "ollama" and self.cfg.model_name == tag else 0)
            from prontus import models

            if self._has_claude or self._saved_services:
                if tags:
                    sub.addItem_(NSMenuItem.separatorItem())
                if self._has_claude:
                    title = "Claude (offline)" if self.cfg.offline else "Claude"
                    row = sub.addItemWithTitle_action_keyEquivalent_(title, "switchModel:", "")
                    row.setTarget_(self._delegate)
                    row.setRepresentedObject_("claude-code:")
                    row.setEnabled_(not self.cfg.offline)
                    row.setState_(1 if self.cfg.planner == "claude-code" else 0)
                for name in self._saved_services:
                    if svc := models.SERVICES.get(name):
                        title = f"{name.capitalize()} (offline)" if self.cfg.offline else name.capitalize()
                        row = sub.addItemWithTitle_action_keyEquivalent_(title, "switchModel:", "")
                        row.setTarget_(self._delegate)
                        row.setRepresentedObject_(f"service:{name}")
                        row.setEnabled_(not self.cfg.offline)
                        row.setState_(1 if self.cfg.planner == "openai" and self.cfg.model_name == svc.model else 0)

    def dismiss_bubble(self) -> None:
        self._bubble_turn = object()
        self.bubble.orderOut_(None)
        self._dispatch("bubble.hide")

    def _reply(self, text: str, rate: bool = False, short: bool = False) -> None:
        """A bubble over the bar for anything worth reading. It can be selected and copied."""
        text = text.strip()
        self._bubble_turn = turn = object()
        if not text:
            self.bubble.orderOut_(None)
            self._dispatch("bubble.hide")
            return
        # Never overlap an open safety confirmation card.
        if self._ui.modal is ui_state.Modal.SAFETY_CONFIRM or self.card.isVisible():
            self.bubble.orderOut_(None)
            self._dispatch("bubble.hide")
            if short and self._size == "mini":
                self.caption.doing(text, self.orb.frame(), 3.5)
            else:
                self.status.quietly(text[:160])
            return
        if self._pane is not None and not self._pane.pinned and self._pane.panel.isVisible() and self._ui.modal is ui_state.Modal.NONE:
            self._pane.hide()
            self._dispatch("pane.hide")
        if short and self._size == "mini":
            self.caption.doing(text, self.orb.frame(), 3.5)
            return
        bubble_gen = self._dispatch("bubble.show").bubble_gen
        shown = text if len(text) <= 1600 else text[:1600] + "…"
        self.answer.setStringValue_(shown)
        width = CARD_WIDTH - 54
        height = min(float(self.answer.cell().cellSizeForBounds_(NSMakeRect(0, 0, width, 10000)).height), 380.0)
        extra = 34 if rate else 0
        total_h = height + 24 + extra
        for button in self._rates:
            button.setHidden_(not rate)
        self.caption.hide(now=True)
        self.bubble.setFrame_display_(self._above(total_h), True)
        self.bubble.contentView().setFrame_(NSMakeRect(0, 0, CARD_WIDTH, total_h))
        self.answer.setFrame_(NSMakeRect(18, 12 + extra, width, height))
        self._close_bubble.setFrame_(NSMakeRect(CARD_WIDTH - 28, total_h - 28, 20, 20))
        look.appear(self.bubble)
        self.bubble.orderFrontRegardless()
        seconds = 3.5 if short else min(10 + len(shown) / 14, 75)  # long enough to read
        AppHelper.callLater(
            seconds,
            lambda: self.bubble.orderOut_(None) if self._bubble_turn is turn and ui_state.is_current(self._ui, "bubble", bubble_gen) else None,
        )

    def _say(self, text: str) -> None:
        """Aloud, with a voice that fits the language, if this Mac has one."""
        if self._voices is None:
            done = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, check=False)
            self._voices = {line.split()[0] for line in done.stdout.splitlines() if line.strip()}
        wanted = "Lekha" if re.search(r"[\u0900-\u097f]", text) else "Rishi" if is_hindi(text) else ""
        voice = ["-v", wanted] if wanted in self._voices else []
        if self._listener:
            self._listener.hush(True)
        self._voice = subprocess.Popen(["/usr/bin/say", *voice, "--", text[:500]])

        def after(voice=self._voice) -> None:
            voice.wait()
            time.sleep(0.4)  # the room still rings for a moment
            if self._listener and self._voice is voice:
                self._listener.hush(False)

        threading.Thread(target=after, daemon=True).start()

    def show(self, keyboard: bool = True) -> None:
        self._size = "wide"
        self._dispatch("shell.show", keyboard=keyboard)
        self.orb.orderOut_(None)
        if not self.panel.isVisible():
            look.appear(self.panel)
        if self.engine.planner:
            threading.Thread(target=self._warm, daemon=True).start()
        if not keyboard:
            self.panel.orderFrontRegardless()
            self._sync_badge()
            return
        self.panel.makeKeyAndOrderFront_(None)
        self.panel.makeFirstResponder_(self.field)
        self._sync_badge()

    def _warm(self) -> None:
        """Load the model while the owner is still typing, so the first step does not wait for it."""
        try:
            self.engine.planner.warm()
        except Exception as e:
            print(f"Planner not ready: {e}")

    def open_window(self, page: str = "") -> None:
        if self._window is None:
            from prontus.desk import Desk
            from prontus.window import Window

            self._window = Window(Desk(self), self.engine.name)
        self._window.show(page)

    def toggle(self) -> None:
        if self.panel.isVisible() and self.panel.isKeyWindow():
            if self.cfg.tray == "wide":
                self.panel.orderOut_(None)
                self._dispatch("shell.hide")
            else:
                self.resize("mini")
        else:
            self.show()

    def _step_aside(self) -> None:
        """Give the keyboard back to the app underneath, but stay visible."""
        self.panel.orderOut_(None)
        if self._size == "wide":
            self.panel.orderFrontRegardless()

    def run(self, first: bool = False) -> None:
        self.show(keyboard=False)  # the owner may be typing in another app right now
        if first or not trusted():
            self.open_window("setup")
        self._idle_later()
        AppHelper.callLater(20, self._renew)
        # Never turn on the microphone automatically on launch. Remove any stale marker file.
        (self.cfg.home / "listening").unlink(missing_ok=True)
        if self.permit.resumed():
            self.status.setStringValue_("Screen permission is ready. Click Share when you want to start.")
        AppHelper.callLater(2, self.sharing.watch_screen)
        AppHelper.runEventLoop(installInterrupt=True)

    def _renew(self) -> None:
        """A newer version was put on this Mac: start it as soon as nothing is going on."""
        listening = self._listener is not None and self._listener.listening
        quiet = 45 if self._fresh.waited() < 120 else 10  # somebody who talks all day should get the new version too
        busy = self.engine.running or self.engine.asking or listening and time.monotonic() - self._spoken < quiet or (
            self._window is not None and self._window._win.isVisible())
        if not busy and app.APP.exists() and self._fresh.due():
            reopen(app.APP)
            NSApplication.sharedApplication().terminate_(None)
            return
        AppHelper.callLater(20 if quiet == 45 else 4, self._renew)

    # ---- requests

    def _key_action(self, what: str):
        action = {"show": self.toggle, "talk": self.toggle_mic, "stop": self.stop}.get(what, lambda: self.ask(what))
        return lambda: AppHelper.callAfter(action)

    def handle(self, message: dict) -> dict:
        """A message from `prontus ask`, `show` or `stop`. Runs on the control thread."""
        match message.get("do"):
            case "show":
                AppHelper.callAfter(self.show)
            case "window":
                AppHelper.callAfter(self.open_window)
            case "picture":
                from prontus import portrait

                folder = self.cfg.home / "pictures"
                bad = [f"{k}: {v}" for k, v in portrait.tour(self, folder).items() if v is not True]
                return {"ok": not bad, "message": f"Saved in {folder}" + (f". Not saved: {'; '.join(bad)}" if bad else "")}
            case "mic":
                from prontus import mic

                (self.cfg.home / "mic.json").unlink(missing_ok=True)
                return {"ok": True, "message": "It can hear you while music plays." if mic.works(self.cfg.home) else
                        "This Mac's echo cancelling did not work, so it uses the plain microphone. Lower the music while you speak."}
            case "share":  # a dry run: the eyes, the ear and the voice, and nothing leaves the Mac
                return self.sharing.rehearse()
            case "talk":
                AppHelper.callAfter(self.toggle_mic)
            case "stop":
                self.stop()
            case "status":
                return {"ok": True, "accessibility": trusted(), "stop_keys": self._watch.ok.is_set(),
                        "shortcuts": len(self._keys), "scripts": self.allow_scripts}
            case "ask" if not self.allow_scripts:
                return {"ok": False, "message": "Requests from scripts are off. Turn them on with: prontus scripts on"}
            case "ask" if str(message.get("text", "")).strip():
                box: queue.Queue = queue.Queue()
                AppHelper.callAfter(self.ask, str(message["text"])[:2000], False, box)
                try:
                    return box.get(timeout=140)
                except queue.Empty:
                    return {"ok": False, "message": "Still working on it."}
            case _:
                return {"ok": False, "message": "Bad request."}
        return {"ok": True, "message": ""}

    def ask(self, text: str, trusted_words: bool = True, box: queue.Queue | None = None) -> None:
        """More words for a running task steer it. A complete new command replaces it, and "stop" ends it."""
        bare = text.lower().strip(" .!,।")
        if self.engine.asking and trusted_words:
            if is_no(text) or is_stop(text):
                self.settle(False)
                return
            deed = f"{self._asked_why} {self._asked_step.describe()}" if self._asked_step is not None else ""
            if is_yes_to(text, deed):
                self.settle(True)
                return
            if is_yes(text) or bare in YES:
                if self._asked_step is not None and not (certain_loss(self._asked_step) or "replace all" in deed):
                    self.settle(True)
                else:
                    self.status.setStringValue_("Say what for, like “yes, delete it” or “yes, pay”, or click Do it")
                return
            self.status.setStringValue_("Please answer the question first")
            return
        if trusted_words and box is None and self._consent and self._words is not None:
            if is_no(text) or is_stop(text) or re.search(r"\b(?:no|nahi+n?|mat|keep)\b", bare):
                self._words.put("no")
            elif is_yes(text) or bare in YES or bare.startswith("yes"):
                self._words.put("yes")
            return
        if trusted_words and box is None and self.sharing.asking and self._words is not None:
            self.sharing.answered(text)
            return
        if trusted_words and box is None and (ends_share(text) and (self.sharing.on or self.cfg.live_always) or wants_share(text)):
            self.sharing.stop() if ends_share(text) else self.sharing.start(wants_whole(text))
            return
        if trusted_words and box is None and (told := ALOUD.fullmatch(text.strip()) or SILENT.fullmatch(text.strip())):
            on = told.re is ALOUD
            self.aloud(on)
            self._reply("I speak my replies from now on" if on else "I only write my replies from now on", False)
            return
        if trusted_words and box is None and self.marks.shown and CLEARS.fullmatch(text.strip()):
            self.marks.clear()
            return
        if trusted_words and box is None and LEARN.fullmatch(text.strip()):
            self._learn_voice()
            return
        if trusted_words and box is None and FORGET.fullmatch(text.strip()):
            self.status.setStringValue_("Your voice is deleted. I listen to everyone again" if (self._accent.forget(), self.whose.forget())[1] else "I had not learned a voice")
            return
        if trusted_words and box is None and self._takes_offer(text):
            text = self.next.offered
        stop = is_stop(text) or bare in STOP_WORDS
        if self._words is not None and trusted_words and box is None and not stop:
            offered = (self._pane.card or {}).get("choices") or [] if self._pane is not None else []
            if offered and not pick_choice(text, offered) and len(text.split()) > 9 and self.attention.called(text) is None:
                return  # talk in the room, not an answer
            if pick_choice(text, offered) or not self._is_sure(text):  # a clear new command is not an answer
                self._answer_words(text)
                return
        if trusted_words and _SHOW_CARD.fullmatch(text.strip(" .!?")) and self._last_card and not self.engine.running:
            self._card(self._last_card, None)
            return
        if self.engine.running and trusted_words and not stop and (done := self._try_aside(text)):
            # Louder, a timer, or a quick question: nothing the long task would notice.
            self._show_aside(done, box)
            return
        if self.engine.running and trusted_words and not stop and box is None and lead(text) != text.strip() and self.engine.add(text):
            self.status.setStringValue_(f"Added: {text}")
            return
        if trusted_words and not stop and box is None and not self._is_sure(text):
            turn, _ = sort(text, self.engine.task)
            if self.engine.running and turn is Turn.CHAT:
                self._jobs.put((text, trusted_words, box))  # side question waits its turn instead of hijacking or killing the task
                self.status.setStringValue_(f"Next: {text}")
                return
            if self.engine.add(text):
                self.status.setStringValue_(f"Added: {text}")
                return
        if self.engine.running and trusted_words and box is None and not stop and not self._is_sure(text):
            self._jobs.put((text, trusted_words, box))  # not a clear command, so it waits its turn instead of ending what runs
            self.status.setStringValue_(f"Next: {text}")
            return
        self.stop(cancelled=stop)
        if stop:
            self.status.setStringValue_("Stopped.")
            if box:
                box.put({"ok": True, "message": "Stopped."})
            return
        self._step_aside()
        self.status.setStringValue_(f"“{text}”")
        self._jobs.put((text, trusted_words, box))

    def ask_from_window(self, text: str) -> None:
        """Typed into the main window. That window steps aside first, so the request runs in the app underneath."""
        def go() -> None:
            if self._window:
                self._window.step_aside()
            self.show()
            self._step_aside()
            AppHelper.callLater(0.35, self.ask, text)

        AppHelper.callAfter(go)

    def _check_permission(self, asked: bool = False) -> None:
        """Ask macOS once, which also puts Prontus in the list, then wait for the owner to switch it on."""
        if trusted(prompt=not asked):
            room = free_disk()
            self._dispatch("health.set", accessibility=True, low_disk=room < 2)
            self._sync_badge()
            if room < 2:
                print(f"Only {room:.1f} GB free on the disk.", flush=True)
                self.status.setStringValue_(f"Your disk is nearly full, {room:.1f} GB left. That makes the whole Mac slow, me too")
            elif asked:
                self.status.setStringValue_("Ready. Try: open Notes and type hello")
            return
        self._dispatch("health.set", accessibility=False)
        self._sync_badge()
        self.status.setStringValue_("Switch me on in Privacy & Security: Accessibility, or Device Control on macOS 27")
        AppHelper.callLater(2, self._check_permission, True)

    def stop(self, cancelled: bool = True) -> None:
        """Stop what is running, what is waiting, and what is being said."""
        self._mic_requested = False
        while not self._jobs.empty():
            try:
                box = self._jobs.get_nowait()[2]
            except queue.Empty:
                break
            if box:
                box.put({"ok": False, "message": "Stopped."})
        was_running = self.engine.running
        self.engine.stop()
        if self.engine.painter is not None:
            self.engine.painter.cancel()
        if cancelled and not was_running and hasattr(self.engine, "note_cancel"):
            self.engine.note_cancel()
        self.sharing.hush()
        self.whose.lessons, self._early = None, ""
        self._dispatch("modal.close", modal=ui_state.Modal.VOICE_ENROLL)
        self._answer_words(None)
        if self._voice and self._voice.poll() is None:
            self._voice.terminate()
        AppHelper.callAfter(self.marks.clear)

    def _work(self) -> None:
        first_in_line()
        while True:
            text, trusted_words, box = self._jobs.get()
            AppHelper.callAfter(self._reply, "")
            AppHelper.callAfter(self._put_away)
            AppHelper.callAfter(self.marks.clear)
            AppHelper.callAfter(self._mood, "working")
            if trusted_words and box is None and not isinstance(text, Dictated):
                self.next.heard(text)
            try:
                result = self.engine.write(text) if isinstance(text, Dictated) else self.engine.run(text, trusted=trusted_words)
            except Exception as e:  # one bad request must not silence the bar for good
                # Where it broke, in our own code. Not the message: it can quote what was on screen.
                print(f"{type(e).__name__} at:\n{''.join(traceback.format_tb(e.__traceback__))}", flush=True)
                AppHelper.callAfter(self.status.setStringValue_, f"Something went wrong: {type(e).__name__}: {e}")
                if box:
                    box.put({"ok": False, "message": f"{type(e).__name__}: {e}"})
                AppHelper.callAfter(self._mood, "stopped")
                continue
            self._ended = time.monotonic()
            if rest := self.engine.left_over():
                self._jobs.put((lead(rest), True, None))  # said after the first part was finished already
            asks = result.tier in {"planner", "reflex"} and not result.ok and result.message.rstrip().endswith("?")
            # Only a question about something it had begun to do is worth waiting for. "What did you mean?" would let in any noise.
            self._asked_at = time.monotonic() if asks and (result.steps or result.tier == "reflex") else -1e9
            AppHelper.callAfter(self._mood, "asking" if asks else "done" if result.ok else "stopped")
            if self._window:
                self._window.tell({"finished": True})
            if box:
                box.put({"ok": result.ok, "message": result.message or ("Done." if result.ok else "Stopped.")})
            who = self.engine.by if result.model_calls else "no model"
            took = f"{result.ms_total / 1000:.2f} s, {who}"
            AppHelper.callAfter(self.status.setStringValue_, f"{'Your answer?' if asks else 'Done' if result.ok else 'Not done'}  ·  {took}") if self._size != "mini" or not told(text, result) else None
            short = "" if result.message or isinstance(text, Dictated) else told(text, result)
            if result.card:
                AppHelper.callAfter(self._card, {**result.card, "sub": result.card.get("sub") or result.message[:160]}, None if result.card["kind"] == "timer" else 60.0)
                if self._size == "mini":
                    AppHelper.callAfter(self.caption.doing, result.message or short or "Done", self.orb.frame(), 4.0)
            else:
                AppHelper.callAfter(self._put_away)
            AppHelper.callAfter(self._reply, "" if result.card else result.message or short, not short and result.tier not in {"answer", "memory"}, bool(short))
            AppHelper.callAfter(self._idle_later)
            if trusted_words and box is None and result.ok and not result.card and not result.message and not isinstance(text, Dictated) and self._jobs.empty():
                self._offer_next()
            self._offer_ear()
            if self._speak and result.message and result.tier != "terminal":
                self._say(result.message)

    def _only_opens(self, said: str) -> bool:
        """Whether a request does nothing but open an app or an address that is not in front already."""
        steps = self.engine.reflex.parse(self.engine.understand(said), Snapshot(""))
        return bool(steps) and all(s.kind in {"open", "url"} for s in steps) and not (steps[0].kind == "open" and steps[0].text == self.engine.backend.glance().app)

    def _offer_next(self) -> None:
        rows = self.engine.history.rows
        if not rows or not (offer := self.next.after(rows[-1]["said"])):
            return
        card = {**cards.question(f"{offer[:1].upper()}{offer[1:]}?", [offer]), "sub": "Your usual next step. Say “haan”, or pick it", "next": True}
        AppHelper.callAfter(self._card, card, OFFER)
        AppHelper.callAfter(AppHelper.callLater, OFFER, lambda: self.next.passed() if self.next.offered == offer else None)

    def _takes_offer(self, text: str) -> bool:
        """A yes to the suggestion on show, when nothing else is waiting for one."""
        if not self.next.offered or self.engine.running or self.engine.asking or self._words is not None or self.engine.goals.now and self.engine.goals.now.open:
            return False
        return is_yes(text) or text.lower().strip(" .!,।") in YES

    def _on_event(self, kind: str, text: str) -> None:
        if kind in {"thinking", "step"}:
            AppHelper.callAfter(self._mood, "thinking" if kind == "thinking" else "working")
        if kind == "plan":
            parts = text.split("\n")
            AppHelper.callAfter(self._card, cards.plan(parts[1:], int(parts[0])), None)
            return
        words = {"thinking": f"Thinking with {text}…" if text else "Thinking…", "step": text}.get(kind)
        if words:
            AppHelper.callAfter(self.status.setStringValue_, words)
            if self._window:
                AppHelper.callAfter(self._window.tell, {"now": words, "kind": kind})

    def _on_target(self, step: Step, rect: Rect | None) -> None:
        if rect is None:
            AppHelper.callAfter(self.pointer.stay, step.kind)
        else:
            top = NSScreen.screens()[0].frame().size.height
            x, y = rect.center
            if step.kind in {"type", "press"} or step.role == "field":
                x = rect.x + min(rect.w / 2, 28)  # where the text starts
            AppHelper.callAfter(self.pointer.fly, x, top - y, step.kind)
            if step.kind == "point":
                AppHelper.callAfter(self.marks.add, rect.x, top - rect.y - rect.h, rect.w, rect.h, step.text)
            elif step.kind == "draw" and step.area is not None:
                box, to = ((r.x, top - r.y - r.h, r.w, r.h) if r is not None else None for r in (step.area, step.beyond))
                AppHelper.callAfter(self.marks.draw, step.keys, box, to, step.text)

    # ---- voice

    def away(self, gone: bool) -> None:
        """The screen was locked or unlocked. A locked Mac hears nothing, and unlocking never turns the mic back on silently."""
        listening = self._listener is not None and self._listener.listening
        if gone:
            self.stop(cancelled=False)
            self.sharing.stop("The screen was locked, so I stopped sharing", hold=False)
            self._was_on = False
            self._locked_with_mic = self._locked_with_mic or listening
            if listening:
                self.toggle_mic()
        else:
            self._was_on = False
            if self._locked_with_mic:
                self._locked_with_mic = False
                self.status.setStringValue_("Microphone is off. Click the mic or press Ctrl+Option+M to listen.")
            AppHelper.callLater(2, self.sharing.watch_screen)
            self._sync_badge()

    def _learn_voice(self) -> None:
        if self._listener is None or not self._listener.listening:
            self.status.setStringValue_("Switch the microphone on first, then say “learn my voice”")
            return

        def go() -> None:
            try:  # as a bubble: the small icon has no line of text, and the first time there is a download to wait for
                AppHelper.callAfter(self._reply, "Getting ready to learn your voice…", False)
                self.whose.fetch()
                self.whose.begin()
                AppHelper.callAfter(self._show_lesson, "")
            except Exception as e:  # no internet, or no room
                AppHelper.callAfter(self._reply, f"I could not get what I need for that: {type(e).__name__}", False)

        threading.Thread(target=go, daemon=True, name="learn").start()

    def _show_lesson(self, problem: str) -> None:
        at = len(self.whose.lessons) if self.whose.lessons is not None else len(SENTENCES)
        if at < len(SENTENCES):
            self._dispatch("modal.open", modal=ui_state.Modal.VOICE_ENROLL)
        else:
            self._dispatch("modal.close", modal=ui_state.Modal.VOICE_ENROLL)
        card = cards.plan(list(SENTENCES), at)
        card |= {"title": "Read these aloud, one at a time", "sub": problem or f"{at} of {len(SENTENCES)}"}
        if at == len(SENTENCES):
            card |= {"title": "I know your voice now", "sub": "I ignore everybody else, also songs and videos. Say “forget my voice” to undo it."}
        self._card(card, None if at < len(SENTENCES) else 8.0)
        self.status.setStringValue_(problem or ("I only listen to you now" if at == len(SENTENCES) else "Read the next sentence"))

    def _lesson(self) -> None:
        import numpy as np

        sound, seconds, at = self._listener.sound, self._listener.seconds, len(self.whose.lessons or [])
        problem = self.whose.lesson(np.concatenate(sound), seconds) if sound else "Once more, please"
        if not problem and at < len(SENTENCES):  # it is known what was said, so here it learns how that sounds
            meant = SENTENCES[at].removeprefix("Now whisper: ")
            for heard in {h.lower().removeprefix("now whisper") for h in self._listener.both if h}:
                self._accent.learn(heard, meant, sure=True)
        AppHelper.callAfter(self._show_lesson, problem)

    def _stranger(self, text: str) -> bool:
        """Said by somebody else. Our name lets them ask for something, but nobody answers a question for the owner."""
        if self._listener is None or not self.whose.known or self._listener.speaker is True:
            return False
        if self.engine.asking or self._words is not None:
            return self._listener.speaker is False  # a short "haan" is hard to tell, and the question was the owner's
        return self.attention.called(text) is None

    def toggle_mic(self) -> None:
        if self._loading:
            return
        if locked() and not (self._listener is not None and self._listener.listening):
            self._was_on = False
            self.status.setStringValue_("Unlock your Mac to turn on the microphone")
            return
        if self._listener is None:
            self._loading = self._mic_requested = True
            self.status.setStringValue_("Loading the speech model…")
            threading.Thread(target=self._load_voice, daemon=True).start()
            return
        self._mic_requested = False
        on = self._listener.toggle()
        if on and self.sharing.on:
            self._listener.tap = self.sharing._piece
        elif not on and self._listener.tap is self.sharing._piece:
            self._listener.tap = None
        self._awake.listening(on)
        self._ear = Ear()
        self._opened_at = time.monotonic()  # what follows is meant for us
        self.status.setStringValue_("Listening. Whispering is fine" if on else "Microphone off")
        self.item.button().setContentTintColor_(look.color(look.ACCENT) if on else None)
        self._mood()

    def _load_voice(self) -> None:
        try:
            self._listener = self._make_listener(self._heard_part, self._heard, self._is_quick)
            if self._listener is not None:
                self._listener.on_pause, self._listener.whose, self._listener.on_known = self._paused, self.whose, self._known
                self._listener.accent = self._accent
        except Exception as e:
            self._loading = self._mic_requested = False
            AppHelper.callAfter(self.status.setStringValue_, f"Voice could not start: {e}")
            return
        self._loading = False
        if self._listener is None:
            self._mic_requested = False
            AppHelper.callAfter(self.status.setStringValue_, "Voice is not set up yet. Open the window and choose Voice")
            AppHelper.callAfter(self.open_window, "settings")
            return
        threading.Thread(target=self._sharpen, args=(self._listener,), daemon=True, name="careful").start()
        self._listener.on_error = lambda text: AppHelper.callAfter(self._mic_failed, text)
        if self._mic_requested and not locked():
            AppHelper.callAfter(self.toggle_mic)
        else:
            self._mic_requested = False

    def _get_ready(self) -> None:
        """Fetch the second ear before it is needed, if this Mac listens at all."""
        from prontus import careful, voice

        if self.cfg.careful_ear and voice.installed(self.cfg.home, self.cfg.language) and not careful.installed(self.cfg.home):
            try:
                print(f"The second ear: {'here' if careful.fetch(self.cfg.home) else 'not enough free disk space'}.", flush=True)
            except Exception as e:  # no internet; next time then
                print(f"The second ear could not be fetched: {type(e).__name__}: {e}", flush=True)

    def _sharpen(self, listener) -> None:
        """The second ear: fetched once, then loaded beside the first. Everything works without it, only less well."""
        if not self.cfg.careful_ear:
            return
        from prontus import careful

        try:
            if not careful.installed(self.cfg.home):
                AppHelper.callAfter(self.status.setStringValue_, "Getting a better ear in the background, 840 MB")
                if not careful.fetch(self.cfg.home):
                    print("The second ear needs 6 GB of free disk space.", flush=True)
                    return
            listener.careful = careful.Careful(self.cfg.home, [n for n in self.engine.backend.apps() if len(n) < 22])
            listener.careful.near = self.engine.names_near
            self._online_ear()
            print("The second ear is ready.", flush=True)
        except Exception as e:  # no internet, or an older sherpa-onnx
            print(f"The second ear could not start: {type(e).__name__}: {e}", flush=True)

    def _online_ear(self) -> None:
        """The ear online, on or off as the settings say."""
        if self._listener is None:
            return
        from prontus import models
        from prontus.online import Online

        if self.cfg.online_ear != "on" or self.cfg.offline:
            self._listener.online = None
        elif self._listener.online is None:
            self._listener.online = Online(lambda: models.read_key("gemini"), models.SERVICES["gemini"].model, self.engine.name, self._around)

    def _around(self) -> dict:
        rows = self.engine.history.rows[-2:] if self.engine.history.on else []
        view = self.engine.backend.glance()
        return {"front": f"{view.app}: {view.title[:80]}", "names": [*self.engine.names_near(), *list(self.engine.backend.apps())[:40]],
                "before": " / ".join(str(r.get("said", ""))[:120] for r in rows if time.time() - r.get("at", 0) < 600)}

    def _offer_ear(self) -> None:
        """After the second phrase that was not clear, once: may somebody better listen to those?"""
        if self._listener is None or self._listener.unclear < 2 or self.cfg.online_ear != "ask" or self.cfg.offline or self._offered or self.engine.running or self._words is not None:
            return
        self._offered = True

        def go() -> None:
            from prontus import models
            from prontus.online import NOTICE

            if not models.read_key("gemini"):
                return
            self._consent = True
            try:
                answer = (self._ask_words(NOTICE, ["Yes", "No, keep it here"], 90) or "").lower()
            finally:
                self._consent = False
            if answer:
                value = "on" if answer == "yes" else "off"
                set_value("online_ear", value)
                self.cfg.online_ear = value
                self._online_ear()
                AppHelper.callAfter(self._reply, "Good, then I will understand you better from now on" if value == "on" else "Fine, everything stays on this Mac", False)

        threading.Thread(target=go, daemon=True, name="offer").start()

    def _mic_failed(self, text: str) -> None:
        self.status.setStringValue_(text)
        self.item.button().setContentTintColor_(None)
        self._mood()

    def forget_voice(self) -> None:
        """The language changed, so load the right model next time."""
        if self._listener is not None and self._listener.listening:
            self._listener.toggle()
        self._listener = None

    def _heard_part(self, text: str) -> None:
        if not self._part and self.cfg.think_ahead and not self.engine.running and not self.engine.asking:
            self.engine.prepare()  # they began to speak: read the window now, for the names in it and for the request
        self._part = text
        if self.engine.running and not self.engine.held and not self.engine.asking and self._words is None and self.engine.task and worth_holding(text):
            self.engine.hold(True)  # "no, not th…": enough to stand still, before the sentence is over
            AppHelper.callAfter(self.status.setStringValue_, "Listening…")
            AppHelper.callAfter(AppHelper.callLater, 7.0, self._let_go, time.monotonic())
        if text.lower().strip(" .!,।") in STOP_WORDS or is_stop(text) and "wait" not in text.lower():
            # "Stop" may go on to be "stop the music", so give it a quarter of a second.
            AppHelper.callLater(0.25, lambda: self.stop() if self._part == text else None)
        self._spoken = time.monotonic()
        AppHelper.callAfter(self._show_heard, text)
        if not self.engine.asking and not self.cfg.careful and not self.engine.running and not self._ear.typing and (not self.sharing.live or does(text)):
            for part in self._eager.hear(self.attention.called(text) or text):
                if self.whose.lessons is not None or self._listener is not None and self._listener.is_owner() is False:
                    break
                self._started = True
                self.sharing.took(text)
                self._jobs.put((part, True, None))  # under way while the rest is still being said

    def _paused(self, text: str) -> None:
        """They may be done speaking. Get ready for it, without doing or showing anything."""
        if not self.cfg.think_ahead or self.engine.running or self.engine.asking or self._words is not None or self._started or self._ear.typing or self.whose.lessons is not None:
            return
        if not text or self.sharing.on and not does(text):
            self.engine.prepare()
        elif request := self.attention.wants(text, time.monotonic() - self._opened_at, time.monotonic() - self._asked_at):
            self.engine.prepare(request)

    def _known(self, text: str) -> None:
        """A pause, and it is clear what was said so far. Begin with it: until they have finished, only steps that look or go somewhere are
        carried out, and whatever else they say is added to the same task."""
        if not self.cfg.think_ahead or self.sharing.on and not does(text) or trails_off(text) or self.cfg.confirm_all or self.engine.running or self.engine.asking or self._words is not None or self._started \
                or self._early or self._ear.typing or not self._jobs.empty() or self.whose.lessons is not None or locked():
            return
        now = time.monotonic()
        request = self.attention.wants(text, now - self._opened_at, now - self._asked_at)
        if not request or len(request.split()) < 4 or going_on(request) or changes(request) or not self.engine.for_a_model(request):
            return
        if self.whose.known and not self._listener.is_owner() or not self.whose.known and idle() > 180:
            return
        self._early = text
        self.sharing.took(text)
        self.engine.open_ended()
        AppHelper.callAfter(self._show_heard, request)
        self._jobs.put((Begun(request), True, None))

    def _heard(self, text: str) -> None:
        if self._listener is not None and self._listener.took:
            print(f"Heard: {self._listener.took}", flush=True)  # times only, never the words
        self._part = ""
        if text.lower().strip(" .!,।") in STOP_WORDS or is_stop(text) and "wait" not in text.lower():
            AppHelper.callAfter(self.stop)
            self._eager.rest("")
            self._ear = Ear()
            return
        if locked():
            return
        if self.whose.lessons is not None:
            self._eager.rest("")
            self._lesson()
            return
        early, self._early = self._early, ""
        if early:
            rest = rest_of(early, text)
            if rest is not None and settled(text, self._apps()) == bare(text):
                self.engine.heard(rest)
                AppHelper.callAfter(self._show_heard, text)
                return
            self.engine.stop()  # it was the beginning of something else. Nothing but looking was done so far
            AppHelper.callAfter(self.ask, settled(self.attention.called(text) or text, self._apps()))
            return
        started, self._started = self._started, False
        if not started and self._stranger(text):
            self._eager.rest("")
            AppHelper.callAfter(self.status.setStringValue_, f"Not your voice: “{text[:50]}”. Say “{self.engine.name}” first if it was you")
            return
        text = self._eager.rest(self.attention.called(text) or text) if started else text
        if started:
            if text.strip():
                self._jobs.put((lead(text), True, None))
            return
        self._eager.rest("")
        if self._listener is not None and self._listener.forced:
            text = self._pick_out(text)
            if not text:
                return  # fourteen seconds of song with no request in it
        typing = self._ear.typing
        if not typing and not self.engine.asking and self._words is None:
            called = self.attention.called(text)
            words = settled(called or text, self._apps())
            if self.engine.running and self._break_in(words, called is not None):
                return
            if self.engine.running and self.sharing.live and not self.engine.task:
                return  # the live model is in the middle of a step, and heard this as well
            if not self.engine.running and time.monotonic() - self._ended < 9 and self.engine.goals.now and sort(words)[0] is Turn.MORE and not does(words):
                words = words if re.match(r"(?:and|also|aur|but)\b", words, re.I) else f"and {words}"  # an afterthought to what was just finished
                self.sharing.took(words)
                AppHelper.callAfter(self._show_heard, words)
                AppHelper.callAfter(self.ask, words)
                return
            text = words if called is None else f"{self.engine.name}, {words}"
        if not typing and self._takes_offer(self.attention.called(text) or text):  # "haan" to what is on offer, before it counts as a stray word
            self.sharing.took(self.next.offered)
            AppHelper.callAfter(self.ask, self.attention.called(text) or text)
            return
        if self.sharing.live and not self.engine.asking and self._words is None and not typing and does(self.attention.called(text) or text):
            self.sharing.took(text)  # something to do: this Mac is quicker at it, and the live model is told so
        elif self.sharing.live and not self.engine.asking and self._words is None:
            named = self.attention.called(text)
            text = named or text
            if LEARN.fullmatch(text.strip()) or FORGET.fullmatch(text.strip()):  # the live model has no way to do these
                self.sharing.took(text)
                AppHelper.callAfter(self.ask, text)
            elif wants_share(text) or ends_share(text) or ALOUD.fullmatch(text.strip()) or SILENT.fullmatch(text.strip()) or len(text.split()) > 1 and self._certain(text) and not changes(text) and self.sharing.at_once(text):
                AppHelper.callAfter(self.ask, text)  # everything else is the live model's
            elif getattr(self.sharing, "local", False) and named is None and not self._meant_for_us(text):
                AppHelper.callAfter(self._show_heard, f"{text[:50]}… (say “{self.engine.name}” first if you meant me)")
            elif getattr(self.sharing, "local", False) and (send := getattr(self.sharing, "write", None)) and send(text):
                pass  # forwarded straight to local OllamaLive without waiting 4s for missed()
            else:
                since = time.monotonic() - 4
                AppHelper.callAfter(AppHelper.callLater, 4.0, lambda: self._not_answered(text, since))
            return
        now = time.monotonic()
        # Nobody has touched the Mac for three minutes: what is said is mostly not for it, unless it is known to be the owner.
        self.attention.careful = self.cfg.careful or (self._listener is not None and self._listener.speaker is None and idle() > 180)
        request = self.attention.wants(text, now - self._opened_at, 0 if self.engine.asking or self._words is not None else now - self._asked_at)
        if any(p.fullmatch(text.strip()) for p in (LEARN, FORGET)) or wants_share(self.attention.called(text) or text):
            request = text
        if request is None:
            self.sharing.took("", -1e9)  # then it is the live model's after all
            AppHelper.callAfter(self._show_heard, f"{text[:50]}… (say “{self.engine.name}” first if you meant me)")
            return
        if self.engine.running and self._words is None and not self.engine.asking and not self._for_the_task(text, request):
            AppHelper.callAfter(self.status.setStringValue_, f"Busy. Say “{self.engine.name}” first to add something")
            return
        AppHelper.callAfter(self._show_heard, request)
        ears = [e for e in (self._listener.both if self._listener is not None else ()) if e and e.lower().strip(" .") != request.lower().strip(" .")]
        self.engine.also = (request, ears[:2])
        if self.engine.asking or self._words is not None:
            AppHelper.callAfter(self.ask, request)
            return
        kind, words = self._ear.hear(request, bool(self._certain(request)) or goes_on(request) or is_stop(request))
        if kind == "run":
            AppHelper.callAfter(self.ask, words)
        elif kind == "type":
            self._jobs.put((Dictated(words), True, None))
        elif kind == "press":
            self._jobs.put((f"press {words}", True, None))
        elif kind == "hold":
            AppHelper.callAfter(self.status.setStringValue_, "Go on…")
            AppHelper.callLater(HOLD, self._unfinished)
        else:
            AppHelper.callAfter(self.status.setStringValue_, {"dictate": "Typing what you say. Say “stop typing” to end", "end": "Stopped typing"}.get(kind, "Say a little more"))

    def _meant_for_us(self, text: str) -> bool:
        """The live model on this Mac acts on what it is given, and takes it for the owner's word. So it gets only what would count without it."""
        self.attention.careful = self.cfg.careful or (self._listener is not None and self._listener.speaker is None and idle() > 180)
        now = time.monotonic()
        return self.attention.wants(text, now - self._opened_at, now - self._asked_at) is not None

    def _apps(self) -> list[str]:
        return [a for a in self.engine.backend.apps() if len(a) < 22]

    def _let_go(self, since: float) -> None:
        """What sounded like "no, not that" led to nothing, so the work goes on."""
        if self.engine.held and self._spoken < since + 0.5:
            self.engine.hold(False)
        elif self.engine.held:
            AppHelper.callLater(7.0, self._let_go, time.monotonic())

    def _break_in(self, text: str, called: bool) -> bool:
        """Words while a task is running. It goes on meanwhile, and nothing they say is lost."""
        if not self.engine.task:
            return False
        turn, words = sort(text, self.engine.task)
        said = ""
        match turn:
            case Turn.HOLD:
                self.engine.hold(True)
                self.sharing.took(self.engine.task)
                AppHelper.callAfter(self.status.setStringValue_, "Paused. Say “go on”, or what to change")
                AppHelper.callAfter(self._show_heard, text)
                return True
            case Turn.NOISE | Turn.NOD | Turn.SAME:
                said = "Already on it" if turn is Turn.SAME else "Going on" if self.engine.held else ""
            case Turn.CHANGE | Turn.MORE:
                said = f"Got it: {words}"
                if not self.engine.add(words):
                    self._jobs.put((words, True, None))
            case Turn.REPLACE:
                self.sharing.took(words)
                AppHelper.callAfter(self._show_heard, words)
                AppHelper.callAfter(self._instead, words)
                return True
            case Turn.NEXT:
                if done := self._try_aside(words):
                    return self._aside_said(text, done)
                self._jobs.put((words, True, None))
                said = f"Next: {words}"
            case Turn.CHAT if called:
                if done := self._try_aside(words):
                    said = done
                    if not self.card.isVisible():
                        AppHelper.callAfter(self._reply, done, False, len(done) < 42)
                else:
                    said = f"Got it: {words}"
                    self.engine.add(words)
            case _:
                if turn is Turn.CHAT and not self.sharing.live and (reply := self._listener is not None and self._listener.speaker is True and self.engine.aside(words) or asks(words) and self.engine.answers.reply(words)):
                    return self._aside_said(text, reply)  # a question, or their known voice asking for the volume or a timer
                self.engine.hold(False)
                return not self.sharing.live  # a question for the live model, or talk in the room
        self.engine.hold(False)
        if said:
            self.sharing.took(words or self.engine.task)
            AppHelper.callAfter(self.status.setStringValue_, said)
            AppHelper.callAfter(self._show_heard, text)
        return True

    def _aside_said(self, heard: str, done: str) -> bool:
        """Something quick, done beside the task. The task, and any pause they asked for, stay as they are."""
        self.sharing.took(self.engine.task)
        AppHelper.callAfter(self._show_aside, done)
        AppHelper.callAfter(self._show_heard, heard)
        return True

    def _instead(self, words: str) -> None:
        self.stop()
        self.ask(words)

    def _not_answered(self, text: str, since: float) -> None:
        """The live line did not even hear it, so it is done from here."""
        if not self.sharing.missed(since) or self.engine.running or self.engine.asking or self._words is not None:
            return
        request = self.attention.wants(text, time.monotonic() - self._opened_at, 1e9)
        if request and (len(request.split()) > 2 or self.attention.called(text)):  # a stray word from the room is not a request
            print("The live line did not hear that, so it is done on this Mac.", flush=True)
            self.ask(request)

    def _for_the_task(self, text: str, request: str) -> bool:
        """While something runs, only words that are surely meant for it: with our name, a clear command, or a change to the task. A
        television in the room must not steer it."""
        return bool(self.attention.called(text) or self._certain(request) or is_stop(request) or lead(request) != request.strip() or changes(request))

    def _unfinished(self) -> None:
        if words := self._ear.late():
            self.ask(words)

    def _is_quick(self, text: str) -> bool | float:
        """Whether nothing longer can be meant, so there is no need to wait. "Save" may go on to be "save as PDF"."""
        steps = self._certain(text)
        if steps and steps[-1].kind == "url" and searched(steps[-1].text):
            return False  # "search for Tum" goes on to be "Tum Hi Ho", and names are said slowly
        if not harmless(steps):
            return 0.42 if steps and all(s.kind in {"open", "press", "system", "click", "scroll", "url"} for s in steps) else False  # "save" may become "save as PDF"
        last = steps[-1]
        if last.kind != "open":
            return last.kind in {"scroll", "system"}
        # "open Google" may go on to be "open Google Docs", and "open Notes" cannot.
        said = text.lower().strip(" .!?").split()[-1]
        return not any(n.lower().startswith(said + " ") for n in [*self.engine.backend.apps(), *SITES])
