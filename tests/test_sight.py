"""Seeing what happens while it happens, drawing, and beginning before the owner has finished."""

import threading
import time

from prontus import strokes
from prontus.eager import rest_of
from prontus.engine import Engine
from prontus.planners.base import Ask, BadReply, End, news, render, to_step
from prontus.sight import HIGH, WIDE, Frame, Watcher, around, spots
from prontus.types import Element, Rect, Snapshot, Step

BOX = Rect(0, 0, 960, 600)


def picture(*lit):
    grid = bytearray(WIDE * HIGH)
    for x, y, w, h, grey in lit:
        for row in range(y, y + h):
            grid[row * WIDE + x:row * WIDE + x + w] = bytes([grey]) * w
    return Frame(bytes(grid), BOX, image=lit)


def watcher(read=lambda frame, part: []):
    w = Watcher(lambda: None, read)
    w.alive = True
    return w


def test_where_something_changed():
    cells = spots(picture().grid, picture((10, 20, 5, 2, 200)).grid)
    x, y, w, h = around(cells)
    assert len(cells) == 10 and x <= 10 / WIDE and x + w >= 15 / WIDE and y <= 20 / HIGH and y + h >= 22 / HIGH
    assert not spots(picture((1, 1, 3, 3, 100)).grid, picture((1, 1, 3, 3, 104)).grid)  # noise


def test_waits_until_a_page_has_come_to_rest():
    w, page, ticks = watcher(), [picture()], []
    w._grab = lambda: page[0]
    w._every = 0.01

    def sleep(seconds):
        """The page changes on the first two waits. Each change is seen before the wait ends, however busy the machine is."""
        time.sleep(seconds)
        ticks.append(seconds)
        if len(ticks) <= 2:
            page[0] = picture((0, 0, 40 * len(ticks), 30, 90))
            seen = w.looks
            while w.looks < seen + 2:
                time.sleep(0.001)

    w.start()
    try:
        time.sleep(0.05)
        start = time.monotonic()
        assert w.settled(3, sleep) and len(ticks) > 2 and time.monotonic() - w._changed >= 0.2  # both changes, then calm
        assert time.monotonic() - start < 2  # and it did not sit out the limit
        start = time.monotonic()
        assert not w.settled(3, time.sleep, first=0.1) and time.monotonic() - start < 0.3  # nothing happens: do not wait for long
    finally:
        w.stop()


def test_a_film_does_not_hold_it_up():
    w, now = watcher(), 100.0
    w.see(picture(), now)
    for n in range(20):
        now += 0.1
        w.see(picture((50, 30, 10, 10, 50 + 60 * (n % 2))), now)
    assert now - w._changed > 1.0


def test_a_message_that_went_away_again_is_read():
    asked = []

    def read(frame, part):
        asked.append(part)
        return ["Could not save", "Next"]

    w, now = watcher(read), 10.0
    w.see(picture((0, 0, 90, 5, 80)), now)
    w.mark()
    toast = picture((0, 0, 90, 5, 80), (60, 50, 20, 4, 220))
    for n, frame in enumerate([picture((0, 0, 90, 5, 80)), toast, toast, toast, toast, picture((0, 0, 90, 5, 80)), *[picture((0, 0, 90, 5, 80))] * 4]):
        w.see(Frame(frame.grid, BOX, frame.image), now + 0.1 * (n + 1))
    assert w.flashed(lambda words: words == "Next") == ["Could not save"] and len(asked) == 1 and asked[0][0] > 0.5
    w.mark()
    assert w.flashed(lambda words: False) == []


def test_what_the_last_steps_changed():
    before = Snapshot("Mail", "Inbox", [Element(0, "button", "Save"), Element(1, "field", "Name"), Element(2, "text", "Total Rs 10"), Element(3, "button", "Undo")])
    after = Snapshot("Mail", "Inbox", [Element(0, "button", "Save"), Element(1, "field", "Name", value="Asha"), Element(2, "text", "Total Rs 10"), Element(3, "text", "Not saved")])
    told = " ".join(news(before, after))
    assert "Name: Asha" in told and "New: Not saved" in told and "Gone: Undo" in told
    assert news(before, Snapshot("Mail", "Inbox", list(before.elements))) == ["Nothing on the screen changed"]
    assert "Since your last steps" in render(Ask("x", after, news=["Nothing on the screen changed"]))
    secret = Snapshot("Mail", "Inbox", [Element(0, "field", "Password", value="hunter2", secure=True)])
    assert "hunter2" not in " ".join(news(Snapshot("Mail", "Inbox", [Element(0, "field", "Password", secure=True)]), secret))


def test_the_model_is_told_when_a_click_did_nothing(mac):
    class Model:
        sees, asks = True, []

        def plan(self, ask):
            self.asks.append(ask)
            yield Step("click", label="Export", role="button")
            yield End("continue" if len(self.asks) == 1 else "done")

    model = Model()
    Engine(mac, model).run("make a file of this one for me")
    assert model.asks[0].news == [] and model.asks[1].news == ["Nothing on the screen changed"]


# ---- drawing

SNAP = Snapshot("Keynote", "Talk", [Element(0, "image", "Chart", Rect(100, 100, 300, 200)), Element(1, "text", "Sales", Rect(600, 100, 80, 20))], (1440, 900))


def test_every_shape_can_be_drawn_and_stays_near():
    for shape in strokes.SHAPES:
        if shape in {"note", "spotlight"}:
            continue
        for to in (None, (600.0, 300.0, 80.0, 20.0)):
            drawn = strokes.lines(shape, (100.0, 100.0, 200.0, 60.0), to)
            assert drawn == strokes.lines(shape, (100.0, 100.0, 200.0, 60.0), to)  # the same each time
            assert drawn and all(len(line) >= 2 and all(-60 < x < 900 and -60 < y < 700 for x, y in line) for line in drawn), shape
    shaft, head = strokes.lines("arrow", (100.0, 100.0, 200.0, 60.0), (600.0, 300.0, 80.0, 20.0))
    assert shaft[-1] == head[1] and shaft[-1][0] < 600 and (shaft[0][0] > 300 or shaft[0][1] > 160)  # from edge to edge, not over the things themselves


def test_what_the_model_may_draw(mac):
    arrow = to_step({"do": "draw", "shape": "arrow", "id": 1, "to_id": 0, "text": "this is why"}, Ask("x", SNAP))
    assert (arrow.keys, arrow.area, arrow.beyond, arrow.text) == ("arrow", SNAP.elements[1].rect, SNAP.elements[0].rect, "this is why")
    assert to_step({"do": "draw", "shape": "circle", "id": 0}, Ask("x", SNAP)).keys == "oval"
    box = to_step({"do": "draw", "shape": "box", "x": 10, "y": 10, "to_x": 60, "to_y": 40}, Ask("x", SNAP, image=b"j", image_scale=2.0))
    assert box.area == Rect(20, 20, 100, 60) and box.beyond is None
    for bad in ({"do": "draw", "shape": "dragon", "id": 0}, {"do": "draw", "shape": "oval"}, {"do": "draw", "shape": "oval", "id": 7}):
        try:
            to_step(bad, Ask("x", SNAP))
            raise AssertionError(bad)
        except BadReply:
            pass


def test_it_draws_only_to_explain(mac):
    class Model:
        def plan(self, ask):
            yield Step("draw", keys="oval", area=Rect(1, 1, 5, 5))
            yield End("done", "That one.")

    Engine(mac, Model()).run("circle the thing that exports this")
    assert mac.log == ["draw oval"]
    mac.log.clear()
    Engine(mac, Model()).run("make a file of this one for me")
    assert mac.log == []


# ---- before the owner has finished

def test_what_came_after():
    assert rest_of("Find flights to Goa", "Find flights to Goa and note the prices.") == "and note the prices"
    assert rest_of("find flights to goa.", "Find flights to Goa") == ""
    assert rest_of("Find flights to Goa", "Play some music by Arijit") is None


class Two:
    """Opens the calendar, then writes."""

    def __init__(self):
        self.asks = []

    def plan(self, ask):
        self.asks.append(ask.request)
        yield Step("open", text="Notes")
        yield Step("click", label="New Note", role="button")
        yield End("done")


def test_looks_and_goes_at_once_but_waits_with_the_rest(mac):
    model = Two()
    engine = Engine(mac, model)
    engine.open_ended()
    job = threading.Thread(target=engine.run, args=("write something nice to my team",))
    job.start()
    time.sleep(0.3)
    assert mac.log == ["open Notes"]  # gone there, and nothing else, while they are still speaking
    engine.heard("and keep it short")
    job.join(3)
    assert model.asks == ["write something nice to my team", "write something nice to my team and keep it short"]
    assert mac.log.count("click New Note") == 1 and engine.left_over() == ""


def test_finished_already_means_no_waiting(mac):
    engine = Engine(mac, Two())
    engine.open_ended()
    engine.heard("")
    start = time.monotonic()
    engine.run("write something nice to my team")
    assert time.monotonic() - start < 1 and mac.log[0] == "open Notes"


def test_words_that_come_too_late_are_left_for_the_next_request(mac):
    engine = Engine(mac, Two())
    engine.open_ended()
    engine.heard("")
    engine.run("write something nice to my team")
    engine.heard("and then play music")
    assert engine.left_over() == "and then play music" and engine.left_over() == ""


def test_moved_over_and_watcher_restart_and_ocr_error():
    from prontus.sight import moved_over

    a = picture().grid
    b = picture((0, 0, 10, 1, 200)).grid
    assert not moved_over(a, a, 0)
    assert moved_over(a, b, 2)
    assert not moved_over(a, b, 10)

    w = Watcher(lambda: picture(), lambda frame, part: (_ for _ in ()).throw(RuntimeError("ocr boom")), every=0.01)
    w.start()
    time.sleep(0.03)
    assert w.alive
    w.stop()
    assert not w.alive
    w.start()
    time.sleep(0.03)
    assert w.alive
    w.stop()

    now = 10.0
    w = watcher(lambda frame, part: (_ for _ in ()).throw(RuntimeError("ocr boom")))
    w.see(picture((0, 0, 90, 5, 80)), now)
    w.mark()
    toast = picture((0, 0, 90, 5, 80), (60, 50, 20, 4, 220))
    for n, frame in enumerate([toast, toast, toast, toast, picture((0, 0, 90, 5, 80)), *[picture((0, 0, 90, 5, 80))] * 4]):
        w.see(Frame(frame.grid, BOX, frame.image), now + 0.1 * (n + 1))
    assert w.flashed(lambda words: False) == []
