"""A goal is kept until it is reached: "play" ends with something playing, a question ends with an answer."""

import os

import pytest

from prontus.backends.sim import SimApp, SimBackend
from prontus.engine import Engine
from prontus.goal import (
    Goals,
    first_video,
    opened_only,
    player,
    searched_youtube,
    video_name,
    wants_answer,
    wants_playing,
    which_video,
)
from prontus.hindi import to_english
from prontus.planners.base import End, PlannerError, render
from prontus.reflex import Reflex
from prontus.told import told
from prontus.types import Element, Result, Snapshot, Step

RESULTS = [("button", "Search"), ("link", "Sponsored Calm app 30 seconds"), ("link", "Quick rain - play Short"), ("link", "About these results"),
           ("link", "Deep Relaxing Music by Calm Studio 3 hours, 2 minutes, 11 seconds"), ("link", "Another one 4 minutes, 2 seconds")]


class Web(SimBackend):
    """A browser where a search loads after a moment and a video starts, or waits for Play."""

    live = True

    def __init__(self, starts=True, results=RESULTS, watch=()):
        super().__init__([SimApp("Google Chrome", [("field", "Address and search bar")], "New tab")])
        self.starts, self.results, self.watch, self.did = starts, results, list(watch), []

    def perform(self, step, element):
        self.did.append((step.kind, step.text or (element.label if element else "")))
        app = self.front
        if step.kind == "url":
            app.title, app.controls = (f"(3) {searched_youtube([step])} - YouTube" if "youtube" in step.text else "weather - Google Search"), list(self.results)
        elif step.kind == "click" and element.label in {"Play"}:
            app.controls = [("button", "Pause")]
        elif step.kind == "click" and "seconds" in element.label:
            app.title, app.controls = "Deep Relaxing Music - YouTube", [("button", "Pause" if self.starts else "Play"), *self.watch]


class Model:
    name, sees = "Model", False

    def __init__(self, *rounds):
        self.rounds, self.asks = list(rounds), []

    def plan(self, ask):
        self.asks.append(ask)
        yield from self.rounds.pop(0)

    def warm(self): ...
    def close(self): ...


def test_play_ends_with_something_playing_and_needs_no_model():
    web = Web()
    result = Engine(web).run("Play some soothing music on YouTube")
    assert result.ok and result.model_calls == 0 and result.message == "Playing “Deep Relaxing Music”."
    assert [k for k, _ in web.did] == ["url", "click"] and "Deep Relaxing" in web.did[1][1]


def test_a_video_that_waits_is_started():
    web = Web(starts=False)
    assert Engine(web).run("play some soothing music").ok and web.did[-1] == ("click", "Play")


def test_a_model_that_stops_at_the_search_is_carried_further():
    web, search = Web(), Step("url", text="https://www.youtube.com/results?search_query=soothing+music")
    result = Engine(web, Model([search, End("done", "Opened results.")])).run("play me anything that calms me down before I sleep")
    assert result.message.startswith("Playing") and web.did[-1][0] == "click"


def test_what_is_said_next_changes_the_same_goal():
    web, search = Web(), Step("url", text="https://www.youtube.com/results?search_query=soothing+music+piano")
    model = Model([search, End("done")])
    engine = Engine(web, model)
    engine.run("play some soothing music")
    result = engine.run("something with piano instead")
    told = render(model.asks[0])
    assert "Goal so far: play some soothing music" in told and "then the owner said: something with piano instead" in told
    assert result.message.startswith("Playing") and engine.goals.now.reached


def test_go_ahead_does_what_was_offered():
    web = Web()
    model = Model([End("done", "I can check your time zone if you want.")], [End("done", "You are in India.")])
    engine = Engine(web, model)
    engine.run("where am I located")
    assert engine.run("Go ahead").message == "You are in India."
    assert "you last said: I can check your time zone" in render(model.asks[1]) and "where am I located" in model.asks[1].request and model.asks[1].hard


def test_a_question_that_opened_a_page_gets_its_answer(monkeypatch):
    def offline(*a):
        raise PlannerError("offline")

    monkeypatch.setattr("prontus.engine.fetch_raw", offline)  # this is about the browser, not the weather service
    web = Web(results=[("text", "24 degrees, clear")])
    model = Model([End("done", "24 degrees and clear.")])
    result = Engine(web, model).run("what is the weather today")
    assert result.message == "24 degrees and clear." and [k for k, _ in web.did] == ["url"] and result.steps[0].kind == "url"


def test_done_after_only_opening_a_page_is_checked_once():
    web = Web(results=[("text", "Rs 4,210 IndiGo")])
    model = Model([Step("url", text="https://www.google.com/search?q=flights"), End("done")], [End("done", "IndiGo, Rs 4,210.")])
    result = Engine(web, model).run("find flights to Goa and tell me the cheapest")
    assert result.message == "IndiGo, Rs 4,210." and len(model.asks) == 2


def test_a_new_request_is_a_new_goal():
    goals = Goals()
    first, _ = goals.hear("play some soothing music")
    assert goals.hear("open notes") != (first, True) and goals.now.text == "open notes"
    goals.note([], "Should I add a subject?", True)
    assert goals.hear("haan")[1] and goals.hear("koi aur")[1] and not goals.hear("also send a message to Rahul")[1]


def test_opening_and_searching_are_done_when_the_page_is_open():
    url = [Step("url", text="https://www.google.com/search?q=shoes")]
    assert not opened_only("search for shoes", url) and not wants_answer("search for shoes", url) and not opened_only("gmail kholo", url)
    assert opened_only("book a table for two", url) and wants_answer("aaj ka mausam kaisa hai", url)


@pytest.mark.parametrize(("said", "yes"), [("play lofi beats", True), ("arijit ke gaane chalao", True), ("gaana laga do", True), ("dark mode laga do", False),
                                           ("10 minute ka timer laga do", False), ("open youtube", False), ("search youtube for cats", False)])
def test_what_counts_as_playing(said, yes):
    assert wants_playing(said) == yes


def test_reading_a_page_of_results():
    snap = Snapshot("Safari", elements=[Element(i, role, label) for i, (role, label) in enumerate(RESULTS)])
    assert first_video(snap).id == 4 and video_name("Tum Hi Ho by T-Series 4 minutes, 22 seconds") == "Tum Hi Ho"
    assert player(snap) == ("", None) and searched_youtube([Step("url", text="https://www.youtube.com/results?search_query=a+b")]) == "a b"


@pytest.mark.parametrize("said", ["play some soothing music on youtube", "play relaxing music", "put on some lofi beats", "listen to arijit singh songs"])
def test_play_needs_no_model(said):
    steps = Reflex(["Notes"]).parse(said, Snapshot("Safari"))
    assert steps and "youtube.com/results" in steps[0].text


@pytest.mark.parametrize("said", ["play this video", "play the next song", "play my playlist", "play music", "play it"])
def test_but_not_when_it_means_something_else(said):
    steps = Reflex(["Notes"]).parse(said, Snapshot("Safari"))
    assert not steps or steps[0].kind != "url"


# ---- found by the review of 24 December 2026

def test_a_stray_yes_starts_nothing():
    web = Web()
    engine = Engine(web, Model())
    engine.run("play some soothing music")
    before = list(web.did)
    for said in ("haan", "ok", "yes", "sure", "theek hai", "go ahead"):
        assert engine.run(said).ok
    assert web.did == before and engine.planner.asks == []


def test_yes_answers_the_last_offer_not_an_older_goal():
    web = Web()
    model = Model([End("done", "Draft is ready. Should I add a subject?")], [End("done", "Added.")])
    engine = Engine(web, model)
    engine.run("play some soothing music")
    engine.run("also draft an email to Rahul about the plan")
    engine.run("yes")
    assert "draft an email" in model.asks[1].request and "soothing" not in model.asks[1].request


def test_it_stops_quietly_when_the_owner_moves_on():
    class Leaves(Web):
        def perform(self, step, element):
            super().perform(step, element)
            self.front = self._apps["Notes"]

    web = Leaves()
    web._apps["Notes"] = SimApp("Notes", [("field", "Note")])
    model = Model()
    result = Engine(web, model).run("play some soothing music")
    assert result.ok and [k for k, _ in web.did] == ["url"] and model.asks == []


def test_a_player_with_a_name_we_do_not_know_is_not_clicked_twice():
    web = Web(watch=[("button", "रोकें")])
    web.perform = lambda step, element, inner=web.perform: (inner(step, element), step.kind == "click" and web.front.controls.pop(0))
    result = Engine(web).run("play some soothing music")
    assert result.message.startswith("Playing") and [k for k, _ in web.did] == ["url", "click"]


@pytest.mark.parametrize(("said", "nth"), [("Play the first video", 0), ("play the second one", 1), ("pehla video chalao", 0), ("dusra gaana chala do", 1), ("play the video", None),
                                           ("play the last song", -1), ("play first love", None)])
def test_which_video(said, nth):
    assert which_video(said) == nth


def test_the_second_video_on_the_page_is_clicked():
    web = Web()
    web.front.title, web.front.controls = "YouTube - Google Chrome", list(RESULTS)
    result = Engine(web).run("play the second video")
    assert result.ok and result.model_calls == 0 and web.did == [("click", "Another one 4 minutes, 2 seconds")]


@pytest.mark.parametrize("said", ["play something else", "play the second one", "koi aur gaana chalao", "play another song", "koi accha gaana chalao"])
def test_follow_ups_are_not_searched_word_for_word(said):
    plain = to_english(said, ["Notes"]) or said
    steps = Reflex(["Notes"]).parse(plain, Snapshot("Safari"))
    assert not steps


def test_not_playing_when_told_not_to():
    assert not wants_playing("youtube pe soothing music nikalo par chalana mat") and not wants_playing("don't play it")


def test_the_same_steps_are_not_repeated_for_ever():
    rounds = [[Step("press", keys="cmd+j"), End("continue")] for _ in range(6)]
    web, model = Web(), Model(*rounds)
    result = Engine(web, model).run("sort out this page for me please")
    assert not result.ok and "few times" in result.message and len(model.asks) == 3 and model.asks[2].hard


def test_recording_the_screen_needs_no_model():
    steps = Reflex([]).parse("Record the screen", Snapshot("Safari"))
    assert steps[0].kind == "system" and steps[0].text == "record on" and "record" in told("Record the screen", Result(True, "reflex", steps=steps)).lower()


def test_goal_ledger_tracks_trail_observations_dead_actions_and_redacts_secrets(tmp_path):
    from prontus.goal import Goal

    g = Goal("book a flight to Goa")
    g.visit("Chrome", "Search")
    g.visit("Chrome", "Search")  # consecutive dup ignored
    g.visit("Safari", "Flights")
    g.observe("Error: invalid date password=hunter2 api_key=abc123 Bearer eyJhbGciOiJIUzI1NiJ9.xyz")
    g.mark_dead("Click “Next”")
    g.mark_dead("Click “Next”")
    text = "\n".join(g.lines())
    assert "where: Chrome: Search -> Safari: Flights" in text
    assert "observations: Error: invalid date password=[redacted] api_key=[redacted] [redacted]" in text
    assert "already tried (avoid repeating): Click “Next”" in text
    assert "hunter2" not in text and "abc123" not in text and "eyJhbGciOi" not in text
    summary = g.ledger()
    assert "Working on: book a flight to Goa" in summary and "Safari: Flights" in summary

    path = tmp_path / "goal.json"
    goals = Goals()
    goals.path, goals.now = path, g
    goals.keep()
    raw = path.read_text()
    assert "hunter2" not in raw
    assert os.name == "nt" or (path.stat().st_mode & 0o777) == 0o600  # Windows has no mode bits
    loaded = Goals()
    loaded.back(path)
    assert loaded.now is not None
    # Window titles, what was on the screen and what was tried stay in memory: none of it is written down.
    assert "Flights" not in raw and "invalid date" not in raw and "Next" not in raw
    assert loaded.now.trail == [] and loaded.now.notes == [] and loaded.now.dead == []

    # Backward compatibility with old saved goal files missing new fields.
    import json
    import time

    path.write_text(json.dumps({"at": time.time(), "text": "old task", "changes": [], "did": ["Open Notes"], "parts": [], "kept": [], "reply": "", "part": 0}))
    legacy = Goals()
    legacy.back(path)
    assert legacy.now is not None and legacy.now.text == "old task" and legacy.now.trail == [] and legacy.now.notes == [] and legacy.now.dead == []
