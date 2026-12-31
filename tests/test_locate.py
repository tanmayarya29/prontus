from __future__ import annotations

import sys

import pytest

from prontus import match
from prontus.planners.base import Ask, BadReply, render, to_step
from prontus.types import Element, Rect, Snapshot


def test_secondary_monitor_negative_origin_click_and_drag():
    snap = Snapshot(
        "Safari",
        "External Display",
        screen=(1512, 982),
        window=Rect(-209, -1080, 1920, 1080),
    )
    ask = Ask("click there", snap, image=b"\xff\xd8img\xff\xd9", origin=(-209.0, -1080.0), image_scale=1.5)
    step = to_step({"do": "click", "x": 100, "y": 200, "label": "Menu"}, ask)
    assert step.x == pytest.approx(-59.0) and step.y == pytest.approx(-780.0)

    drag = to_step({"do": "drag", "x": 100, "y": 200, "to_x": 300, "to_y": 400}, ask)
    assert drag.x == pytest.approx(-59.0) and drag.to == pytest.approx((241.0, -480.0))

    # Outside the captured window is still rejected.
    with pytest.raises(BadReply):
        to_step({"do": "click", "x": 2000, "y": 200}, ask)


def test_render_includes_screenshot_pixel_coords_and_partial_notice():
    snap = Snapshot(
        "Notes",
        "Draft",
        elements=[Element(0, "button", "Save", Rect(100, 50, 80, 30))],
        screen=(1512, 982),
        window=Rect(0, 30, 1000, 700),
        partial=True,
    )
    text_only = render(Ask("save it", snap))
    assert "@" not in text_only
    assert "truncated" in text_only

    with_img = render(Ask("save it", snap, image=b"\xff\xd8img\xff\xd9", origin=(0.0, 30.0), image_scale=2.0))
    # Center of Rect(100, 50, 80, 30) is (140, 65) -> minus origin (0, 30) = (140, 35) -> / scale 2.0 = @70,18
    assert "@70,18" in with_img


def test_match_ocr_text_fallback_and_safety():
    save_txt = Element(0, "text", "Save", Rect(40, 40, 60, 20))
    assert match.find("Save", [save_txt]) == (save_txt, "ok")

    # Clickable button always wins over static text.
    save_btn = Element(1, "button", "Save", Rect(200, 40, 60, 20))
    assert match.find("Save", [save_txt, save_btn]) == (save_btn, "ok")

    # Explicit role="button" never falls back to role="text".
    assert match.find("Save button", [save_txt]) == (None, "missing")

    # Ambiguous duplicate OCR text is refused.
    dup_txt = Element(2, "text", "Save", Rect(300, 40, 60, 20))
    assert match.find("Save", [save_txt, dup_txt]) == (None, "ambiguous")

    # Text without rect or long paragraph text is never clicked.
    no_rect = Element(3, "text", "Play", None)
    assert match.find("Play", [no_rect]) == (None, "missing")
    long_txt = Element(4, "text", "Click Save to write your changes to disk safely today", Rect(0, 0, 300, 20))
    assert match.find("Save", [long_txt]) == (None, "missing")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS Vision only")
def test_eyes_ocr_and_classify_work_on_macos():
    import AppKit
    import Quartz  # noqa: F401  registers CGImageRef bridge before CGImageForProposedRect_

    from prontus import eyes

    w, h = 640, 240
    img = AppKit.NSImage.alloc().initWithSize_((w, h))
    img.lockFocus()
    AppKit.NSColor.whiteColor().setFill()
    AppKit.NSBezierPath.fillRect_(((0, 0), (w, h)))
    attrs = {
        AppKit.NSFontAttributeName: AppKit.NSFont.boldSystemFontOfSize_(36),
        AppKit.NSForegroundColorAttributeName: AppKit.NSColor.blackColor(),
    }
    AppKit.NSAttributedString.alloc().initWithString_attributes_("Save", attrs).drawAtPoint_((40, 150))
    AppKit.NSAttributedString.alloc().initWithString_attributes_("Cancel", attrs).drawAtPoint_((400, 150))
    img.unlockFocus()
    cg = img.CGImageForProposedRect_context_hints_(None, None, None)[0]

    found = eyes.read(cg, Rect(0, 0, w, h))
    labels = {e.label for e in found}
    assert "Save" in labels and "Cancel" in labels
    save_el = next(e for e in found if e.label == "Save")
    cancel_el = next(e for e in found if e.label == "Cancel")
    assert save_el.rect.center[0] < w / 3
    assert cancel_el.rect.center[0] > w / 2
    assert save_el.rect.center[1] < h / 2

    # Also ensure classify does not raise NSInvalidArgumentException.
    assert isinstance(eyes.recognise(cg, (0.0, 0.0, 1.0, 1.0)), list)
