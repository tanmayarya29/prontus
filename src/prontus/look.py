# ruff: noqa: E501 (tables of movements read best on one line)
"""How Prontus looks and moves: the logo that shows its state, the arrow on the screen, and the glass panes.

The logo is an arrow and a dot (see shapes.py). The arrow is the hand that does things and the dot is the voice, and every state is
told by what those two do. When there is work, the arrow leaves the logo and flies over the screen, and the dot waits at home.
Everything is quiet when nothing happens, and still if the owner has asked macOS to reduce motion.
"""

from __future__ import annotations

import math
import time
from importlib.resources import files

import Quartz
from AppKit import (
    NSAnimationContext,
    NSAppearance,
    NSAttributedString,
    NSButton,
    NSColor,
    NSEvent,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageSymbolConfiguration,
    NSMakeRect,
    NSMakeSize,
    NSScreen,
    NSTextField,
    NSVisualEffectView,
    NSWorkspace,
)
from PyObjCTools import AppHelper

from prontus import strokes
from prontus.shapes import DEEP, DOTS, LIGHT, ROUND, SHAPES, SIDE, TIP, WARM

ACCENT = (0.055, 0.60, 0.585)  # for buttons and lines, where white has to be readable on it


def color(rgb: tuple[float, float, float], alpha: float = 1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, alpha)


def still() -> bool:
    return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())


def image(name: str, size: float, template: bool = False):
    picture = NSImage.alloc().initWithContentsOfFile_(str(files("prontus.app").joinpath(name)))
    picture.setSize_(NSMakeSize(size, size))
    picture.setTemplate_(template)
    return picture


def _loop(path: str, start, end, seconds: float, back: bool = False):
    move = Quartz.CABasicAnimation.animationWithKeyPath_(path)
    move.setFromValue_(start)
    move.setToValue_(end)
    move.setDuration_(seconds)
    move.setRepeatCount_(1e9)
    move.setAutoreverses_(back)
    return move


class Glow:
    """A short light that runs along the edge of the bar while it is at work. No outline at all when it is not."""

    def __init__(self, view, width: float, height: float, radius: float):
        self.layer = Quartz.CALayer.layer()
        self.layer.setFrame_(((0, 0), (width, height)))
        self.wheel = Quartz.CAGradientLayer.layer()
        side = (width**2 + height**2) ** 0.5
        self.wheel.setFrame_((((width - side) / 2, (height - side) / 2), (side, side)))
        self.wheel.setType_("conic")
        self.wheel.setStartPoint_((0.5, 0.5))
        self.wheel.setEndPoint_((0.5, 0.0))
        clear = color(LIGHT, 0).CGColor()
        self.wheel.setColors_([clear, clear, color(LIGHT, 0.9).CGColor(), color(WARM).CGColor(), clear])
        self.wheel.setLocations_([0, 0.62, 0.9, 0.985, 1])
        edge = Quartz.CAShapeLayer.layer()
        edge.setPath_(Quartz.CGPathCreateWithRoundedRect(((1, 1), (width - 2, height - 2)), radius, radius, None))
        edge.setFillColor_(None)
        edge.setStrokeColor_(NSColor.whiteColor().CGColor())
        edge.setLineWidth_(2)
        self.layer.addSublayer_(self.wheel)
        self.layer.setMask_(edge)
        self.layer.setOpacity_(0)
        view.layer().addSublayer_(self.layer)

    def set(self, mood: str) -> None:
        busy = mood in {"thinking", "working"} and not still()
        self.layer.setOpacity_(1.0 if busy else 0.0)
        self.wheel.removeAllAnimations()
        if busy:
            self.wheel.addAnimation_forKey_(_loop("transform.rotation.z", 0, -6.2832, 1.8), "turn")


def appear(panel) -> None:
    """Fade in while rising a little."""
    if still():
        panel.setAlphaValue_(1)
        return
    end = panel.frame()
    panel.setAlphaValue_(0)
    panel.setFrameOrigin_((end.origin.x, end.origin.y - 10))
    NSAnimationContext.beginGrouping()
    NSAnimationContext.currentContext().setDuration_(0.18)
    panel.animator().setAlphaValue_(1)
    panel.animator().setFrame_display_(end, True)
    NSAnimationContext.endGrouping()


def symbol(name: str, words: str, size: float = 14):
    """One of Apple's own signs, such as a microphone, so that nothing is cut off and every language can read it."""
    picture = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, words)
    return picture.imageWithSymbolConfiguration_(NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0.23))


def button(view, title: str, tip: str, x: float, y: float, width: float, target, action: str, *, strong: bool = False,
           sign: str = "", height: float = 30, radius: float = 9, symbol_size: float = 14):
    """Drawn by us rather than by macOS, because its own buttons turn grey in a window that is not in front, and ours never is."""
    it = NSButton.buttonWithTitle_target_action_(title, target, action)
    it.setBordered_(False)
    it.setFrame_(NSMakeRect(x, y, width, height))
    it.setToolTip_(tip)
    it.setWantsLayer_(True)
    it.layer().setCornerRadius_(radius)
    try:
        picture = symbol(sign, title, symbol_size) if sign else None
    except (AttributeError, ValueError):  # an older macOS without this sign
        picture = None
    if picture is not None:
        it.setTitle_("")
        it.setImage_(picture)
        it.setImagePosition_(1)  # only the picture
    else:
        words = {NSFontAttributeName: NSFont.boldSystemFontOfSize_(13), NSForegroundColorAttributeName: NSColor.whiteColor()}
        it.setAttributedTitle_(NSAttributedString.alloc().initWithString_attributes_(title, words))
    lit(it, strong)
    view.addSubview_(it)
    return it


def lit(it, on: bool) -> None:
    it.setContentTintColor_(NSColor.whiteColor())
    it.layer().setBackgroundColor_((color(ACCENT) if on else color((1, 1, 1), 0.09)).CGColor())


def glass(width: float, height: float, radius: float = 18):
    """A pane of the dark blurred glass of Apple's own floating panels."""
    pane = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, width, height))
    pane.setState_(1)
    pane.setMaterial_(13)
    pane.setBlendingMode_(0)
    pane.setWantsLayer_(True)
    pane.layer().setCornerRadius_(radius)
    pane.layer().setMasksToBounds_(True)
    pane.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
    tint(pane, width, height)
    pane.layer().setBorderWidth_(0.5)
    pane.layer().setBorderColor_(color((1, 1, 1), 0.16).CGColor())
    return pane


def tint(view, width: float, height: float) -> None:
    """A thin dark shade over the glass, so that text is readable on any wallpaper and the blur still shows."""
    veil = Quartz.CALayer.layer()
    veil.setFrame_(((0, 0), (max(width, 2000), max(height, 2000))))
    veil.setBackgroundColor_(color((0.06, 0.075, 0.085), 0.5).CGColor())
    view.layer().insertSublayer_atIndex_(veil, 0)


def _path(name: str) -> object:
    path = Quartz.CGPathCreateMutable()
    corners = SHAPES[name]
    Quartz.CGPathMoveToPoint(path, None, *corners[0])
    for corner in corners[1:]:
        Quartz.CGPathAddLineToPoint(path, None, *corner)
    Quartz.CGPathCloseSubpath(path)
    return path


FOLD = [color(c).CGColor() for c in (DEEP, DEEP, LIGHT, LIGHT)]  # two sides with a sharp edge between them, like folded paper
FLAT = [color(tuple(a + (b - a) * t for a, b in zip(DEEP, LIGHT, strict=True))).CGColor() for t in (0.1, 0.55, 0.55, 1.0)]
MIDDLE = (SIDE / 2, SIDE / 2)


class Figure:
    """The arrow, or whatever it has turned into, in a square of 48 points. It turns and squeezes around `pivot`."""

    def __init__(self, root, shadow: float = 0.42):
        self.name, self.pivot = "arrow", TIP
        self.shade, (self.body, self.cut) = Quartz.CAShapeLayer.layer(), self.drawn()
        self.shade.setBounds_(((0, 0), (SIDE, SIDE)))
        self.shade.setShadowPath_(_path("arrow"))
        self.shade.setShadowColor_(NSColor.blackColor().CGColor())
        self.shade.setShadowOpacity_(shadow)
        self.shade.setShadowRadius_(5)
        self.shade.setShadowOffset_((0, -3))
        for layer in (self.shade, self.body):
            root.addSublayer_(layer)
        self.hold(TIP)

    @staticmethod
    def drawn():
        """The shape as a cut-out of two colours. The cut has a round line of its own, which rounds the corners."""
        body = Quartz.CAGradientLayer.layer()
        body.setBounds_(((0, 0), (SIDE, SIDE)))
        body.setStartPoint_((0.21, 0.21))
        body.setEndPoint_((0.79, 0.79))
        body.setColors_(FOLD)
        body.setLocations_([0, 0.5, 0.5, 1])
        cut = Quartz.CAShapeLayer.layer()
        cut.setFrame_(((0, 0), (SIDE, SIDE)))
        cut.setPath_(_path("arrow"))
        cut.setLineWidth_(ROUND)
        cut.setLineJoin_("round")
        cut.setStrokeColor_(NSColor.blackColor().CGColor())
        body.setMask_(cut)
        return body, cut

    def hold(self, pivot, at=None) -> None:
        """Turn around this point from now on. It is drawn at `at`, which is where it already is unless said otherwise."""
        self.pivot = pivot
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        for layer in (self.shade, self.body):
            layer.setAnchorPoint_((pivot[0] / SIDE, pivot[1] / SIDE))
            layer.setPosition_(pivot if at is None else at)
        Quartz.CATransaction.commit()

    def keys(self, what: str, values: list, seconds: float, repeat: float = 1, name: str = "", times: list | None = None) -> None:
        for layer in (self.body, self.shade):
            _keys(layer, what, values, seconds, repeat, name, times)

    def rest(self) -> None:
        for layer in (self.body, self.shade):
            layer.removeAnimationForKey_("loop")
            layer.removeAnimationForKey_("act")

    def become(self, name: str, seconds: float = 0.26) -> None:
        """Turn into another shape. It starts from what is on screen now, so it can change its mind halfway."""
        if name == self.name:
            return
        self.name = name
        new, now = _path(name), self.cut.presentationLayer()
        old = now.path() if now is not None else self.cut.path()
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self.cut.setPath_(new)
        self.shade.setShadowPath_(new)
        Quartz.CATransaction.commit()
        self.body.setColors_(FOLD if name in {"arrow", "needle"} else FLAT)
        if still():
            return
        for layer, what in ((self.cut, "path"), (self.shade, "shadowPath")):
            change = Quartz.CABasicAnimation.animationWithKeyPath_(what)
            change.setFromValue_(old)
            change.setToValue_(new)
            change.setDuration_(seconds)
            change.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.3, 0.0, 0.1, 1.0))
            layer.addAnimation_forKey_(change, what)


def _keys(layer, what: str, values: list, seconds: float, repeat: float = 1, name: str = "", times: list | None = None) -> None:
    move = Quartz.CAKeyframeAnimation.animationWithKeyPath_(what)
    move.setValues_(values)
    move.setDuration_(seconds)
    move.setRepeatCount_(repeat)
    move.setCalculationMode_("cubic")  # through the values in a curve, not in straight pieces
    if times:
        move.setKeyTimes_(times)
    layer.addAnimation_forKey_(move, name or what)


# A compass needle that swings past where it is going, comes back, and tries another way. It ends where it began.
SEARCHING = [0, 2.5, 2.1, 2.2, 0.7, 1.1, 1.0, 4.4, 3.9, 4.05, 6.5, 6.2, 6.2832]
BARS = (24.5, 31.5, 38.5, 45.5)  # where the four strokes of a voice stand


class Logo:
    """The logo in the bar and on the small icon. Nothing is behind it: no disc and no outline, only its own shadow.

    resting     the dot is small. Now and then the arrow glances to the side
    listening   the dot is awake and breathes
    hearing     the arrow makes room, and the dot opens into strokes that follow the voice
    thinking    a compass needle that looks for its direction, with the dot as its pin
    working     the arrow has left for the screen. The dot waits at home and beats
    asking      the arrow stands up over the dot, which bounces: your turn
    done        a tick, and the dot flies off like a spark
    stopped     a square that shakes its head once
    """

    def __init__(self, view, x: float, y: float, size: float, loud=lambda: 0.0):
        self._loud, self._turn, self.mood, self._heard_at = loud, None, "", 0.0
        view.setWantsLayer_(True)
        self.home = Quartz.CALayer.layer()
        self.home.setBounds_(((0, 0), (SIDE, SIDE)))
        self.home.setPosition_((x + size / 2, y + size / 2))
        self.home.setAffineTransform_(Quartz.CGAffineTransformMakeScale(size / SIDE, size / SIDE))
        view.layer().addSublayer_(self.home)
        self.figure = Figure(self.home, 0.3)
        self.dot = self._round(11.2, 11.2)
        self.bars = [self._round(4.6, 4.6) for _ in BARS]
        for bar in self.bars:
            bar.setOpacity_(0)
        self._place("arrow")

    def _round(self, wide: float, high: float):
        layer = Quartz.CALayer.layer()
        layer.setBounds_(((0, 0), (wide, high)))
        layer.setCornerRadius_(wide / 2)
        layer.setBackgroundColor_(color(WARM).CGColor())
        layer.setShadowColor_(NSColor.blackColor().CGColor())
        layer.setShadowOpacity_(0.25)
        layer.setShadowRadius_(3)
        layer.setShadowOffset_((0, -2))
        self.home.addSublayer_(layer)
        return layer

    def _place(self, shape: str, size: float | None = None) -> None:
        x, y, r = DOTS[shape]
        self.dot.setPosition_((x, y))
        self.dot.setTransform_(Quartz.CATransform3DMakeScale(*(((r if size is None else size) / 5.6 or 0.001),) * 2, 1))

    def set(self, mood: str) -> None:
        if mood == self.mood and mood in {"idle", "listening", "thinking", "working"}:
            return
        before, self.mood, self._turn = self.mood, mood, object()
        self.figure.rest()
        self.dot.removeAllAnimations()
        self._close()
        self.home.setOpacity_(1.0)
        shape = {"thinking": "needle", "asking": "stem", "done": "tick", "stopped": "square"}.get(mood, "arrow")
        away = mood == "working"
        if before == "working" and not away:
            self._fly(home=True)
        self.figure.hold(TIP if shape == "arrow" else MIDDLE)
        self.figure.become(shape)
        self._place(shape, {"idle": 3.9, "working": 6.4}.get(mood))
        if away:
            self._fly(home=False)
        if mood == "hearing":
            self.hear()
        elif not still():
            getattr(self, f"_{mood}", lambda: None)()

    def _fly(self, home: bool) -> None:
        """The arrow leaves along its own line, or comes back the same way."""
        for layer in (self.figure.body, self.figure.shade):
            layer.setOpacity_(1.0 if home else 0.0)
        if still():
            return
        path = [[-26, 26], [0, 0]] if home else [[0, 0], [5, -5], [-26, 26]]
        for axis, what in enumerate(("transform.translation.x", "transform.translation.y")):
            self.figure.keys(what, [p[axis] for p in path], 0.3 if home else 0.34, name=f"fly{axis}")

    def _later(self, seconds: float, then) -> None:
        turn = self._turn
        AppHelper.callLater(seconds, lambda: then() if self._turn is turn else None)

    def _idle(self) -> None:
        def glance() -> None:
            self.figure.keys("transform.rotation.z", [0, -0.2, -0.2, 0.05, 0], 0.9, name="act")
            self._later(9, glance)
        self._later(6, glance)  # short moves now and then, because an endless one keeps the screen busy and the battery with it

    def _listening(self) -> None:
        def breathe() -> None:
            self._pulse(1.2, 0.8)
            self._later(2.6, breathe)
        breathe()

    def _pulse(self, most: float, seconds: float, repeat: float = 1) -> None:
        size = self.dot.transform().m11
        _keys(self.dot, "transform.scale", [size, size * most, size], seconds, repeat, "pulse")

    def _thinking(self) -> None:
        self.figure.keys("transform.rotation.z", SEARCHING, 3.2, 1e9, "loop")

    def _working(self) -> None:
        self._pulse(0.72, 0.9, 1e9)

    def _asking(self) -> None:
        self.figure.keys("transform.translation.y", [0, 0, 2.5, 0, 0], 0.9, 1e9, "loop", [0, 0.3, 0.5, 0.7, 1])
        _keys(self.dot, "transform.translation.y", [0, 4.5, 0, 0], 0.9, 1e9, "bounce", [0, 0.3, 0.6, 1])

    def _done(self) -> None:
        self.figure.keys("transform.scale", [0.7, 1.14, 0.96, 1], 0.42, name="act")
        spark = Quartz.CAKeyframeAnimation.animationWithKeyPath_("position")
        way = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(way, None, 18, 10.5)
        Quartz.CGPathAddLineToPoint(way, None, 41, 38)
        Quartz.CGPathAddLineToPoint(way, None, 48, 47)
        spark.setPath_(way)
        spark.setDuration_(0.45)
        self.dot.addAnimation_forKey_(spark, "spark")
        _keys(self.dot, "transform.scale", [0.7, 0.5, 0.01], 0.45, name="pulse")

    def _stopped(self) -> None:
        self.figure.keys("transform.translation.x", [0, -4, 4, -2.5, 1.5, 0], 0.42, name="act")

    # ---- the voice

    def hear(self) -> None:
        """Words are coming in. The strokes stay for as long as they do."""
        if self.mood not in {"listening", "idle"} or still():
            return
        fresh = time.monotonic() - self._heard_at > 1.0
        self._heard_at = time.monotonic()
        if fresh:
            self.figure.rest()
            for layer in (self.figure.body, self.figure.shade):
                layer.setTransform_(Quartz.CATransform3DMakeScale(0.7, 0.7, 1))
            self.dot.setOpacity_(0)
            for x, bar in zip(BARS, self.bars, strict=True):
                bar.setPosition_((x, 13))
                bar.setOpacity_(1)
            self._follow(0)

    def _follow(self, n: int) -> None:
        if time.monotonic() - self._heard_at > 0.9:
            self._close()
            return
        loud = min(1.0, self._loud() * 1.3)
        for i, bar in enumerate(self.bars):
            wave = 0.55 + 0.45 * math.sin(n * 0.9 + i * 1.9)
            bar.setBounds_(((0, 0), (4.6, 4.6 + 20 * loud * wave * (1.0, 1.25, 0.95, 0.6)[i])))
        self._later(0.07, lambda: self._follow(n + 1))

    def _close(self) -> None:
        """The strokes fall together into the dot again."""
        self._heard_at = 0.0
        for layer in (self.figure.body, self.figure.shade):
            layer.setTransform_(Quartz.CATransform3DIdentity)
        self.dot.setOpacity_(1)
        for bar in self.bars:
            bar.setPosition_(DOTS["arrow"][:2])
            bar.setBounds_(((0, 0), (4.6, 4.6)))
            bar.setOpacity_(0)


class AmbientDot:
    """Subtle status dot for orb/bar: degraded permission (amber), live sharing (teal pulse), or witness active (soft teal)."""

    TIPS = {
        "degraded": "Accessibility permission needed",
        "live": "Live screen sharing active",
        "quota": "A model hit a limit; using fallback",
        "witness": "Watching the front window",
    }

    def __init__(self, view, x: float, y: float, size: float = 8.0):
        view.setWantsLayer_(True)
        self.view = view
        self.state = ""
        self.layer = Quartz.CALayer.layer()
        self.layer.setFrame_(((x, y), (size, size)))
        self.layer.setCornerRadius_(size / 2)
        self.layer.setBorderWidth_(1.5)
        self.layer.setBorderColor_(color((0.06, 0.075, 0.085), 0.9).CGColor())
        self.layer.setOpacity_(0.0)
        view.layer().addSublayer_(self.layer)

    def set(self, state: str, default_tip: str = "") -> None:
        if state == self.state:
            return
        self.state = state
        self.layer.removeAllAnimations()
        if state == "degraded":
            self.layer.setBackgroundColor_(color(WARM).CGColor())
            self.layer.setOpacity_(1.0)
        elif state == "live":
            self.layer.setBackgroundColor_(color(LIGHT).CGColor())
            self.layer.setOpacity_(1.0)
            if not still():
                self.layer.addAnimation_forKey_(_loop("opacity", 1.0, 0.4, 1.1, True), "beat")
        elif state == "quota":
            self.layer.setBackgroundColor_(color(WARM, 0.9).CGColor())
            self.layer.setOpacity_(0.95)
        elif state == "witness":
            self.layer.setBackgroundColor_(color(ACCENT, 0.85).CGColor())
            self.layer.setOpacity_(0.8)
        else:
            self.layer.setOpacity_(0.0)
        tip = self.TIPS.get(state, default_tip)
        if tip and hasattr(self.view, "setToolTip_"):
            self.view.setToolTip_(tip)


def _to_display(panel, x: float, y: float) -> tuple[float, float]:
    """From the whole desktop to the screen this point is on. The sheet we draw on moves there first."""
    for screen in NSScreen.screens():
        box = screen.frame()
        left, low = float(box.origin.x), float(box.origin.y)
        if left <= x < left + float(box.size.width) and low <= y <= low + float(box.size.height):
            now = panel.frame()
            if (float(now.origin.x), float(now.origin.y)) != (left, low):
                panel.setFrame_display_(box, True)
            return x - left, y - low
    return x, y


class Pointer:
    """The arrow of the logo, out on the screen: one solid shape with a soft shadow, no ring and no outline. It turns into what it
    does: a compass needle while thinking, a text cursor while typing, a wheel while scrolling, a tick when the work is done.
    It never moves the real mouse, never takes a click, and no step ever waits for it."""

    def __init__(self, panel):
        self.panel, self._turn, self._act_turn, self._at, self._shown = panel, None, None, None, False
        panel.contentView().setWantsLayer_(True)
        root = panel.contentView().layer()
        # Fading copies of the arrow that follow it a moment later. Seen only while it flies.
        self.trail = Quartz.CAReplicatorLayer.layer()
        self.trail.setInstanceCount_(7)
        self.trail.setInstanceDelay_(0.022)
        self.trail.setInstanceAlphaOffset_(-0.14)
        self.trail.setOpacity_(0)
        self.ghost, _ = Figure.drawn()
        self.ghost.setAnchorPoint_((TIP[0] / SIDE, TIP[1] / SIDE))
        self.trail.addSublayer_(self.ghost)
        root.addSublayer_(self.trail)
        # `place` moves over the screen, `body` turns and squeezes around the tip inside it.
        self.place = Quartz.CALayer.layer()
        self.place.setBounds_(((0, 0), (1, 1)))
        root.addSublayer_(self.place)
        self.figure = Figure(self.place)
        self.figure.hold(TIP, (0, 0))
        # Three short strokes off the tip, for a click.
        self.sparks = Quartz.CAShapeLayer.layer()
        lines = Quartz.CGPathCreateMutable()
        for x1, y1, x2, y2 in ((-7, 3, -15, 6), (-5, 8, -10, 16), (1, 9, 2, 18)):
            Quartz.CGPathMoveToPoint(lines, None, x1, y1)
            Quartz.CGPathAddLineToPoint(lines, None, x2, y2)
        self.sparks.setPath_(lines)
        self.sparks.setStrokeColor_(color(WARM).CGColor())
        self.sparks.setLineWidth_(3)
        self.sparks.setLineCap_("round")
        self.sparks.setOpacity_(0)
        self.place.addSublayer_(self.sparks)

    def _turn_into(self, name: str) -> None:
        """The arrow points with its tip, everything else sits with its middle on the spot."""
        if name != self.figure.name:
            self.figure.hold(TIP if name == "arrow" else MIDDLE, (0, 0) if name in {"arrow", "caret", "wheel"} else (16, -16))
            self.figure.become(name, 0.18)

    def set(self, mood: str) -> None:
        self._turn = turn = object()
        self._act_turn = object()  # cancel any delayed gesture from an earlier fly()
        self.figure.rest()
        if mood in {"idle", "listening"}:
            self._leave()
        elif mood == "done":
            if self._shown:
                self._turn_into("tick")
                if not still():
                    self.figure.keys("transform.scale", [1, 1.28, 0.92, 1.06, 1], 0.5, name="act")
            AppHelper.callLater(1.0, lambda: self._leave() if self._turn is turn else None)
        elif mood == "stopped":
            if not still():
                self.figure.keys("transform.rotation.z", [0, 0.3, -0.26, 0.18, -0.1, 0], 0.5, name="act")
            AppHelper.callLater(0.8, lambda: self._leave() if self._turn is turn else None)
        else:
            self.stay()
            if still():
                return
            if mood == "thinking":
                self._turn_into("needle")
                self.figure.keys("transform.rotation.z", SEARCHING, 3.2, 1e9, "loop")
            else:
                self._turn_into("stem" if mood == "asking" else "arrow")
                self.figure.keys("transform.translation.y", [0, 3.5, 0], 0.9 if mood == "asking" else 1.3, 1e9, "loop")

    def _come(self) -> None:
        if self._shown:
            return
        self._shown = True
        self._turn_into("arrow")
        self.panel.setAlphaValue_(1)
        self.panel.orderFrontRegardless()
        if not still():
            self.figure.keys("transform.scale", [0, 1.18, 0.95, 1], 0.36, name="come")

    def _leave(self) -> None:
        """It shrinks into its tip."""
        self._at = None
        self._act_turn = object()
        if not self._shown:
            return
        self._shown = False
        if not still():
            self.figure.keys("transform.scale", [1, 1.1, 0], 0.24, name="come")
        AppHelper.callLater(0.0 if still() else 0.2, lambda: None if self._shown else self.panel.setAlphaValue_(0))

    def _local(self, x: float, y: float) -> tuple[float, float]:
        return _to_display(self.panel, x, y)

    def _put(self, x: float, y: float) -> None:
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self.place.setPosition_((x, y))
        self.ghost.setPosition_((x, y))
        Quartz.CATransaction.commit()

    def stay(self, kind: str = "") -> None:
        """For work that has no place of its own: where it last was, or beside the real pointer."""
        if self._at is None:
            here = NSEvent.mouseLocation()
            self._at = self._local(float(here.x) + 26, float(here.y) - 26)
            self._put(*self._at)
        self._come()
        self._act(kind)

    hide = stay

    def fly(self, x: float, y: float, kind: str = "") -> None:
        """Sweep to (x, y), counted from the bottom left as AppKit does, and show what is done there."""
        if self._at is None:
            self.stay()
        x, y = self._local(x, y)
        ax, ay = self._at
        self._at = (x, y)
        self._come()
        self._turn_into("arrow")
        self._put(x, y)
        far = ((x - ax) ** 2 + (y - ay) ** 2) ** 0.5
        if still() or far < 4:
            self._act(kind)
            return
        seconds = min(0.2 + far / 5200, 0.44)
        bend = min(far * 0.16, 90.0) * (1 if x >= ax else -1)
        way = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(way, None, ax, ay)
        side = (y - ay) / far * bend, (x - ax) / far * bend
        Quartz.CGPathAddQuadCurveToPoint(way, None, (ax + x) / 2 - side[0], (ay + y) / 2 + side[1], x, y)
        for layer in (self.place, self.ghost):
            move = Quartz.CAKeyframeAnimation.animationWithKeyPath_("position")
            move.setPath_(way)
            move.setCalculationMode_("paced")
            move.setDuration_(seconds)
            move.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.3, 0.0, 0.1, 1.0))
            layer.addAnimation_forKey_(move, "fly")
        if far > 90:
            _keys(self.trail, "opacity", [0, 0.55, 0.4, 0], seconds + 0.12)
        lean = 0.5 if x >= ax else -0.5
        self.figure.keys("transform.rotation.z", [0, -lean * 0.7, -lean, lean * 0.28, 0], seconds + 0.16, name="lean")
        self._act_turn = turn = object()
        AppHelper.callLater(seconds * 0.8, lambda: self._act(kind) if self._act_turn is turn and self._shown else None)

    def _act(self, kind: str) -> None:
        """The gesture of a step, at the place it happens."""
        if still() or not self._shown:
            return
        if kind in {"click", "double_click", "right_click"}:
            times = 2 if kind == "double_click" else 1
            self.figure.keys("transform.scale", [1, 0.68, 1.14, 0.97, 1], 0.32, times, "act")
            _keys(self.sparks, "opacity", [0, 1, 1, 0], 0.36)
            grow = _loop("strokeEnd", 0.0, 1.0, 0.3)
            grow.setRepeatCount_(1)
            self.sparks.addAnimation_forKey_(grow, "grow")
        elif kind == "type":
            self._turn_into("caret")
            self.figure.keys("opacity", [1, 1, 0.15, 1], 0.5, 4, "act")
        elif kind == "press":
            self.figure.keys("transform.translation.y", [0, -7, 2, 0], 0.28, name="act")
        elif kind == "scroll":
            self._turn_into("wheel")
            self.figure.keys("transform.translation.y", [0, -18, 0], 0.42, 2, "act")
        elif kind in {"open", "url"}:
            self.figure.keys("transform.scale", [1, 1.3, 0.94, 1], 0.4, name="act")


def _last(text: str, most: int) -> str:
    """The newest words, from the start of a word."""
    return text if len(text) <= most else "… " + text[-most:].split(" ", 1)[-1]


class Caption:
    """A small pane of glass beside the icon: what was heard, and under it what is being done. It is as wide as its words."""

    WIDTH, ROOM, CLOSE_W = 380.0, 16.0, 26.0

    def __init__(self, panel, target=None, action: str = ""):
        self.panel, self._turn, self._heard, self._doing = panel, None, "", ""
        self._glass = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, self.WIDTH, 40))
        self._glass.setState_(1)
        self._glass.setMaterial_(13)
        self._glass.setBlendingMode_(0)
        self._glass.setWantsLayer_(True)
        self._glass.layer().setCornerRadius_(14)
        self._glass.layer().setMasksToBounds_(True)
        self._glass.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
        tint(self._glass, self.WIDTH, 60)
        self._glass.layer().setBorderWidth_(0.5)
        self._glass.layer().setBorderColor_(color((1, 1, 1), 0.16).CGColor())
        panel.setContentView_(self._glass)
        self.top, self.low = NSTextField.labelWithString_(""), NSTextField.labelWithString_("")
        for label, size, white in ((self.top, 13.5, 1.0), (self.low, 12, 0.62)):
            label.setFont_(NSFont.systemFontOfSize_(size))
            label.setTextColor_(color((1, 1, 1), white))
            label.setLineBreakMode_(3)  # the newest words matter most, so the start is cut
            self._glass.addSubview_(label)
        self.low.setLineBreakMode_(4)
        self.top.setLineBreakMode_(0)  # a long request is shown on up to four lines
        self.top.setUsesSingleLineMode_(False)
        self.top.setMaximumNumberOfLines_(4)
        self.close_btn = (
            button(self._glass, "Close", "Dismiss", self.WIDTH - 26, 10, 20, target, action, sign="xmark", height=20, radius=10, symbol_size=9.5)
            if target is not None and action
            else None
        )

    def heard(self, text: str, beside, above: bool = False) -> None:
        self._heard, self._doing = text.strip(), ""
        self._draw(beside, 4.0, above=above)

    def doing(self, text: str, beside, seconds: float = 4.0, above: bool = False) -> None:
        self._doing = text.strip()
        self._draw(beside, seconds, above=above)

    def _draw(self, beside, seconds: float, above: bool = False) -> None:
        lines = [(label, text) for label, text in ((self.top, self._heard), (self.low, self._doing)) if text]
        if not lines:
            return
        self.top.setHidden_(not self._heard)
        self.low.setHidden_(not self._doing)
        right = self.ROOM + (self.CLOSE_W if self.close_btn is not None else 0.0)
        wide = 0.0
        for label, text in lines:
            label.setStringValue_(_last(text, 185) if label is self.top else text[:120])
            wide = max(wide, min(float(label.cell().cellSize().width) + 4, self.WIDTH - self.ROOM - right))
        high = 9.0
        for label, _ in reversed(lines):
            room = NSMakeRect(0, 0, wide, 400)
            tall = 17.0 if label is self.low else min(float(label.cell().cellSizeForBounds_(room).height), 70.0)
            label.setFrame_(NSMakeRect(self.ROOM, high, wide, tall))
            high += tall + 3
        high += 6
        width = wide + self.ROOM + right
        if self.close_btn is not None:
            cy = (high - 20) / 2 if len(lines) == 1 and high <= 42 else high - 26
            self.close_btn.setFrame_(NSMakeRect(width - 26, cy, 20, 20))
        screen = NSScreen.mainScreen().visibleFrame()
        if above:
            cx = float(beside.origin.x) + (float(beside.size.width) - width) / 2
            x = max(float(screen.origin.x) + 8, min(cx, float(screen.origin.x + screen.size.width) - width - 8))
            y = float(beside.origin.y + beside.size.height) + 8
            if y + high > float(screen.origin.y + screen.size.height):
                y = float(beside.origin.y) - high - 8
            frame = NSMakeRect(x, y, width, high)
        else:
            x = float(beside.origin.x) - width - 10
            if x < float(screen.origin.x) + 6:
                x = float(beside.origin.x + beside.size.width) + 10
            frame = NSMakeRect(x, float(beside.origin.y) + (float(beside.size.height) - high) / 2, width, high)
        fresh = not self.panel.isVisible() or float(self.panel.alphaValue()) < 0.1
        if fresh:
            self.panel.setAlphaValue_(0)
            self.panel.setFrame_display_(frame, True)
        self.panel.orderFrontRegardless()
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0 if still() else 0.16)
        self.panel.animator().setAlphaValue_(1)
        self.panel.animator().setFrame_display_(frame, True)
        NSAnimationContext.endGrouping()
        self._turn = turn = object()
        AppHelper.callLater(seconds, lambda: self.hide() if self._turn is turn else None)

    def hide(self, now: bool = False) -> None:
        self._heard = self._doing = ""
        self._turn = turn = object()
        if now or still():
            self.panel.setAlphaValue_(0)
            self.panel.orderOut_(None)
            return
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(0.25)
        self.panel.animator().setAlphaValue_(0)
        NSAnimationContext.endGrouping()
        AppHelper.callLater(0.28, lambda: self.panel.orderOut_(None) if self._turn is turn else None)


class Easel:
    """A sheet of paper over the screen on which a drawing appears shape by shape, while it is being drawn."""

    SIDE = 520.0

    def __init__(self, panel):
        self.panel = panel
        panel.contentView().setWantsLayer_(True)
        root = panel.contentView().layer()
        self.sheet = Quartz.CALayer.layer()
        self.sheet.setBackgroundColor_(Quartz.CGColorCreateGenericRGB(1, 1, 1, 1))
        self.sheet.setCornerRadius_(22)
        self.sheet.setShadowOpacity_(0.28)
        self.sheet.setShadowRadius_(26)
        self.sheet.setShadowOffset_((0, -8))
        self.page = Quartz.CALayer.layer()
        self.page.setCornerRadius_(22)
        self.page.setMasksToBounds_(True)
        self.page.setContentsGravity_("resizeAspect")
        self.sheet.addSublayer_(self.page)
        root.addSublayer_(self.sheet)
        self.shown, self._size = False, (0.0, 0.0)

    def draw(self, image, wide: float, high: float) -> tuple[float, float, float]:
        """Shows the drawing so far. Gives where its top left corner is on the screen, counted from the bottom, and how large one unit is."""
        k = self.SIDE / max(wide, high)
        w, h = wide * k, high * k
        room = NSScreen.mainScreen().visibleFrame()
        x, y = room.origin.x + (room.size.width - w) / 2, room.origin.y + (room.size.height - h) / 2
        if (w, h) != self._size:
            self._size = (w, h)
            self.panel.setFrame_display_(((x - 60, y - 60), (w + 120, h + 120)), True)
            self.sheet.setFrame_(((60, 60), (w, h)))
            self.page.setFrame_(((0, 0), (w, h)))
        self.page.setContents_(image.layerContentsForContentsScale_(2.0))
        if not self.shown:
            self.shown = True
            self.panel.setAlphaValue_(1.0)
            self.panel.orderFrontRegardless()
            if not still():
                come = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
                come.setFromValue_(0.0)
                come.setToValue_(1.0)
                come.setDuration_(0.25)
                self.sheet.addAnimation_forKey_(come, "come")
        return x, y + h, k

    def away(self) -> None:
        if self.shown:
            self.shown = False
            self.panel.orderOut_(None)
            self._size = (0.0, 0.0)


class Marks:
    """Numbered rings with a short note beside each, drawn over the screen to show the owner where to click. They stay until the
    next request, and never take a click themselves."""

    def __init__(self, panel, width: float, height: float):
        self.panel, self._size, self._count, self._turn = panel, (width, height), 0, None
        self._busy = 0.0  # until when a line is still being drawn
        panel.contentView().setWantsLayer_(True)
        self._layer = panel.contentView().layer()

    def add(self, x: float, y: float, w: float, h: float, note: str = "") -> None:
        """A ring around this place, counted from the bottom left."""
        before = self.panel.frame()
        x, y = _to_display(self.panel, x, y)
        if (now := self.panel.frame()) != before:
            self.clear()  # those rings belonged to the other display
            self._size = float(now.size.width), float(now.size.height)
        self._count += 1
        ring = Quartz.CAShapeLayer.layer()
        ring.setPath_(Quartz.CGPathCreateWithRoundedRect(((x - 7, y - 7), (w + 14, h + 14)), 11, 11, None))
        ring.setFillColor_(color(ACCENT, 0.13).CGColor())
        ring.setStrokeColor_(color(ACCENT).CGColor())
        ring.setLineWidth_(3)
        ring.setShadowColor_(color(ACCENT).CGColor())
        ring.setShadowOpacity_(0.8)
        ring.setShadowRadius_(9)
        ring.setShadowOffset_((0, 0))
        self._layer.addSublayer_(ring)
        if not still():
            ring.addAnimation_forKey_(_loop("opacity", 1.0, 0.45, 0.8, True), "breathe")
        self._note(f"{self._count}   {note}".strip() if note else str(self._count), x, y, w, h)
        self._stay()

    def draw(self, shape: str, box: tuple, to: tuple | None, note: str = "") -> None:
        """A drawing by hand, one after the other when there are several."""
        before = self.panel.frame()
        x, y = _to_display(self.panel, box[0], box[1])
        if (now := self.panel.frame()) != before:
            self.clear()
            self._size = float(now.size.width), float(now.size.height)
        box = (x, y, box[2], box[3])
        if to is not None:
            to = (to[0] - float(now.origin.x), to[1] - float(now.origin.y), to[2], to[3])
        starts = max(self._busy, Quartz.CACurrentMediaTime())
        if shape == "spotlight":
            self._spotlight(box, starts)
        elif shape != "note":
            for points in strokes.lines(shape, box, to):
                starts = self._line(points, starts)
        self._busy = starts
        if note:
            self._note(note, *(to or box), delay=max(0.0, starts - Quartz.CACurrentMediaTime()) - 0.1)
        self._stay()

    def _line(self, points: list, starts: float) -> float:
        """One line, drawn from its beginning to its end. Gives the time it is finished."""
        path = Quartz.CGPathCreateMutable()
        Quartz.CGPathMoveToPoint(path, None, *points[0])
        for a, b in zip(points[1:], points[2:], strict=False):  # through the middles, so that it is round everywhere
            Quartz.CGPathAddQuadCurveToPoint(path, None, a[0], a[1], (a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        Quartz.CGPathAddLineToPoint(path, None, *points[-1])
        takes = min(0.55, 0.12 + strokes.length(points) / 1600)
        for width, alpha in ((11, 0.20), (4, 1.0)):  # a soft glow of its own colour under the line, so it can be seen on anything
            line = Quartz.CAShapeLayer.layer()
            line.setPath_(path)
            line.setFillColor_(None)
            line.setStrokeColor_(color(WARM, alpha).CGColor())
            line.setLineWidth_(width)
            line.setLineCap_("round")
            line.setLineJoin_("round")
            if not still():
                grow = Quartz.CABasicAnimation.animationWithKeyPath_("strokeEnd")
                grow.setFromValue_(0.0)
                grow.setToValue_(1.0)
                grow.setDuration_(takes)
                grow.setBeginTime_(starts)
                grow.setFillMode_("backwards")
                grow.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_("easeInEaseOut"))
                line.addAnimation_forKey_(grow, "draw")
            self._layer.addSublayer_(line)
        return starts + (0.0 if still() else takes + 0.05)

    def _spotlight(self, box: tuple, starts: float) -> None:
        x, y, w, h = box
        path = Quartz.CGPathCreateMutable()
        Quartz.CGPathAddRect(path, None, ((0, 0), self._size))
        Quartz.CGPathAddPath(path, None, Quartz.CGPathCreateWithRoundedRect(((x - 10, y - 10), (w + 20, h + 20)), 14, 14, None))
        dark = Quartz.CAShapeLayer.layer()
        dark.setPath_(path)
        dark.setFillRule_("even-odd")
        dark.setFillColor_(color((0.03, 0.07, 0.08), 0.55).CGColor())
        self._fade(dark, starts)
        self._layer.insertSublayer_atIndex_(dark, 0)

    @staticmethod
    def _fade(layer, starts: float) -> None:
        if still():
            return
        come = Quartz.CABasicAnimation.animationWithKeyPath_("opacity")
        come.setFromValue_(0.0)
        come.setToValue_(1.0)
        come.setDuration_(0.22)
        come.setBeginTime_(starts)
        come.setFillMode_("backwards")
        layer.addAnimation_forKey_(come, "come")

    def _note(self, words: str, x: float, y: float, w: float, h: float, delay: float = 0.0) -> None:
        wide = min(28 + 6.7 * len(words), 380.0)
        lines = 1 + int(7.6 * len(words) // 354)
        high = 16.0 + 18 * lines
        # Under the place if there is room, otherwise above it, and never off the edge of the screen.
        left = max(10.0, min(x, self._size[0] - wide - 10))
        low = y - high - 16 if y - high - 16 > 10 else min(y + h + 16, self._size[1] - high - 34)
        card = Quartz.CALayer.layer()
        card.setFrame_(((left, low), (wide, high)))
        card.setCornerRadius_(11)
        card.setBackgroundColor_(color((0.04, 0.10, 0.11), 0.95).CGColor())
        card.setBorderWidth_(1)
        card.setBorderColor_(color(ACCENT, 0.7).CGColor())
        text = Quartz.CATextLayer.layer()
        text.setFrame_(((13, 7), (wide - 22, high - 14)))
        text.setString_(words)
        text.setFont_("Helvetica Neue")
        text.setFontSize_(14)
        text.setWrapped_(True)
        text.setContentsScale_(2.0)
        text.setForegroundColor_(NSColor.whiteColor().CGColor())
        card.addSublayer_(text)
        if delay > 0:
            self._fade(card, Quartz.CACurrentMediaTime() + delay)
        self._layer.addSublayer_(card)

    def _stay(self) -> None:
        self.panel.orderFrontRegardless()
        self._turn = turn = object()
        AppHelper.callLater(60, lambda: self.clear() if self._turn is turn else None)

    @property
    def shown(self) -> bool:
        return bool(self.panel.isVisible())

    def clear(self) -> None:
        self._count, self._busy = 0, 0.0
        for layer in list(self._layer.sublayers() or []):
            layer.removeFromSuperlayer()
        self.panel.orderOut_(None)
