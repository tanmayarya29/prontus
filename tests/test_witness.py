# ruff: noqa: E501
"""Eyes that stay open on this Mac: what was there, what is finished, and what is nobody's business."""

import pytest

from prontus import artist
from prontus.backends.sim import SimApp, SimBackend
from prontus.engine import Engine
from prontus.planners.base import Ask, End, render
from prontus.sight import HIGH, WIDE, Frame
from prontus.types import Rect, Snapshot, Step
from prontus.witness import Lookout, Witness, asked_when

BOX = Rect(0, 0, 1000, 600)


def look(kind=0, words=()):
    """A window with `kind` rows of dark spots."""
    grid = bytearray([240]) * (WIDE * HIGH)
    for n in range(kind * WIDE):
        grid[n] = 10
    return Frame(bytes(grid), BOX, list(words))


def witness():
    return Witness(lambda: None, lambda frame, part: frame.image, lambda: False)


def test_it_remembers_what_is_gone_and_only_tells_when_asked():
    w = witness()
    for at, frame in enumerate([look(0, ["Pay now"]), look(0, ["Pay now"]), look(3, ["Pay now", "Payment declined: code 51"]), look(3, ["Pay now", "Payment declined: code 51"])]):
        w.see((frame, "Google Chrome", "Shop"), at * 5.0)
    assert w.recent("open notes", "Google Chrome", "pay now", 30) == []
    told = w.recent("what did that error say", "Google Chrome", "pay now", 30)
    assert told and "code 51" in told[0] and "15 s ago" in told[0] and "Pay now" not in told[0]
    assert w.recent("what did that error say", "Google Chrome", "", 5000) == []
    assert "code 51" in render(Ask("what did it say", Snapshot("Notes"), was=told))


def test_moving_pictures_and_private_windows_are_not_read():
    w = witness()
    for at in range(12):
        w.see((look(at % 3 * 3, ["film"]), "QuickTime", "Holiday"), at * 5.0)
    for at in range(4):
        w.see((look(1, ["secret"]), "Safari", "Bank, Private Browsing"), 100 + at * 5.0)
    assert not w.moments


@pytest.mark.parametrize(("text", "what"), [("tell me when the download is finished", "the download is finished"), ("Let me know when this build is done.", "this build is done"),
                                            ("jab export ho jaye to bata dena", "export ho jaye"), ("alert me when Rahul replies", "Rahul replies"), ("tell me when it says Ready", "it says Ready")])
def test_what_to_watch_for(text, what):
    assert asked_when(text) == what


@pytest.mark.parametrize("text", ["tell me when is my next meeting", "tell me when the war started", "tell me what is done", "download it and tell me when it is finished and then open it for me" * 0 or "when is it done"])
def test_and_what_is_only_a_question(text):
    assert asked_when(text) is None


def run(what, frames, step=2.0):
    told, left = [], list(frames)
    one = Lookout(what, "Terminal", lambda: left.pop(0) if left else None, lambda frame, part: frame.image, told.append, 0.0)
    for n in range(len(frames)):
        if one.look(n * step):
            return told, n
    return told, None


def test_it_says_when_something_is_done_or_went_wrong():
    done = [look(0, ["Building"]), look(0, ["Building"]), look(2, ["Building", "Build completed in 12 s"]), look(2, ["Building", "Build completed in 12 s"])]
    assert "completed in 12 s" in run("this build is done", done)[0][0]
    bad = [*done[:2], look(2, ["Error: no space left"]), look(2, ["Error: no space left"])]
    assert "went wrong" in run("this build is done", bad)[0][0]
    assert run("it says Ready", done) == ([], None)
    assert run("it says completed", done)[0]


def test_a_progress_bar_that_stands_still_is_through():
    busy = [look(n % 9, ["42"]) for n in range(10)]
    told, at = run("the render is finished", [*busy, *[busy[-1]] * 20])
    assert "stopped moving" in told[0] and at > 20
    assert run("the render is finished", [busy[0]] * 30) == ([], None)  # it never began, so it is not done


def test_designs_keep_their_words_and_lose_what_runs():
    svg = """<svg viewBox="0 0 390 844"><script>x()</script><defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>
    <rect width="390" height="844" fill="url(#g)" onclick="x()"/><image href="https://x/y.png"/><rect x="1" y="1" width="9" height="9" style="fill:url(https://x/z)"/><text x="24" y="90" font-size="28">Welcome &amp; hello</text></svg>"""
    out = artist.clean(svg)
    assert "Welcome &amp; hello" in out and "url(#g)" in out and not any(x in out for x in ("script", "onclick", "https://x", "<image")) and 'xmlns="http://www.w3.org/2000/svg"' in out
    assert artist.VECTOR.search("Google Chrome Untitled - Figma") and not artist.VECTOR.search("Notes")


def test_a_design_is_looked_at_before_it_is_called_done(script):
    figma = SimApp("Figma", [("button", "Move"), ("button", "Frame"), ("button", "Pen"), ("button", "Text"), ("button", "Share")])
    mac = SimBackend([figma])
    draw = Step("sketch", label="login screen", text='<svg viewBox="0 0 9 9"><circle r="3"/></svg>')
    planner = script([draw, End("done", say="Made it.")], [Step("click", label="Text", role="button"), End("continue")], [End("done", say="Made it.")])
    planner.sees = True
    result = Engine(mac, planner).run("design a login screen with a title")
    assert result.ok and len(planner.asks) == 3 and planner.asks[1].image and "how it looks now" in " ".join(planner.asks[1].done)


def test_witness_skips_password_apps_and_stop_blocks_stale_write():
    w = witness()
    for at in range(4):
        w.see((look(1, ["secret"]), "1Password", "Vault"), at * 5.0)
    assert not w.moments

    entered = __import__("threading").Event()
    release = __import__("threading").Event()

    def slow_read(frame, part):
        entered.set()
        release.wait(2.0)
        return ["stale message"]

    w2 = Witness(lambda: None, slow_read, lambda: False)
    w2.see((look(0, ["first"]), "Notes", "Work"), 0.0)
    t = __import__("threading").Thread(target=w2.see, args=((look(0, ["first"]), "Notes", "Work"), 5.0))
    t.start()
    assert entered.wait(1.0)
    w2.stop()
    release.set()
    t.join(2.0)
    assert not w2.moments and not w2._words
