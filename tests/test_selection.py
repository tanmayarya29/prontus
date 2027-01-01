from __future__ import annotations

from urllib.parse import unquote_plus

import pytest

from prontus import selection
from prontus.backends.sim import SimApp, SimBackend
from prontus.engine import Engine
from prontus.types import Snapshot


@pytest.mark.parametrize("request_text, chosen, hindi, expected_fragment", [
    ("word count", "hello brave new world", False, "4 words, 21 characters."),
    ("how many words", "one", False, "1 word, 3 characters."),
    ("kitne shabd hain", "ek do teen", True, "3 shabd, 10 characters."),
    ("character count", "abc def", False, "2 words, 7 characters."),
])
def test_selection_counts(request_text, chosen, hindi, expected_fragment):
    hit = selection.parse(request_text, chosen, hindi=hindi)
    assert hit is not None
    assert hit.tier == "answer"
    assert hit.steps == []
    assert hit.message == expected_fragment


def test_selection_translate_search_notes_remind():
    tr_hi = selection.parse("translate this to hindi", "good morning")
    assert tr_hi and tr_hi.steps[0].kind == "url"
    assert "tl=hi" in tr_hi.steps[0].text and "good morning" in unquote_plus(tr_hi.steps[0].text)

    tr_en = selection.parse("translate this", "नमस्ते दुनिया")
    assert tr_en and "tl=en" in tr_en.steps[0].text

    tr_hinglish = selection.parse("ise hindi mein translate karo", "hello world")
    assert tr_hinglish and "tl=hi" in tr_hinglish.steps[0].text

    # Must not collide with page-level requests.
    assert selection.parse("translate this page to hindi", "hello world") is None
    assert selection.parse("translate this", "   ") is None

    search = selection.parse("google this", "ScreenCaptureKit macOS")
    assert search and search.steps[0].kind == "url"
    assert "ScreenCaptureKit macOS" in unquote_plus(search.steps[0].text)

    note = selection.parse("save this to notes", "Remember milk")
    assert note and [(s.kind, s.text or s.keys) for s in note.steps] == [
        ("open", "Notes"), ("press", "cmd+n"), ("wait", ""), ("type", "Remember milk"),
    ]

    rem = selection.parse("remind me about this", "Call dentist tomorrow")
    assert rem and rem.steps[0].kind == "remind" and rem.steps[0].text == "Call dentist tomorrow"


def _backend_with_selection(chosen: str, *, secure: bool = False, secure_input: bool = False, app_name: str = "Editor"):
    controls = [("field", "Password", {"secure": True})] if secure else [("field", "Body")]
    app = SimApp(app_name, controls)
    backend = SimBackend([app, SimApp("Notes", [("field", "Body")]), SimApp("Safari", [("field", "Address")])])
    backend.focus = controls[0][1]
    orig_glance = backend.glance
    orig_snapshot = backend.snapshot

    def glance() -> Snapshot:
        s = orig_glance()
        s.selection = chosen
        s.secure_input = secure_input
        return s

    def snapshot() -> Snapshot:
        s = orig_snapshot()
        s.selection = ""
        s.secure_input = secure_input
        return s

    backend.glance = glance
    backend.snapshot = snapshot
    return backend


def test_engine_selection_actions_and_privacy_guards(script, done):
    backend = _backend_with_selection("alpha beta gamma")
    eng = Engine(backend)
    res = eng.run("word count")
    assert res.ok and res.tier == "answer" and "3 words" in res.message

    res_note = eng.run("save this to notes")
    assert res_note.ok and res_note.tier == "reflex"
    assert backend.typed["Body"] == "alpha beta gamma"

    # Negation must not trigger selection fast action.
    planner = script([done])
    eng_plan = Engine(backend, planner)
    eng_plan.run("summarize this and don't google this")
    assert planner.asks and planner.asks[0].snap.selection == "alpha beta gamma"

    # Offline blocks URL-based selection actions.
    eng_off = Engine(backend, offline=True)
    res_off = eng_off.run("google this")
    assert not res_off.ok and "url " not in " ".join(backend.log)

    # Secure field, secure_input, and forbidden apps never run selection actions.
    sec_field = _backend_with_selection("secret", secure=True)
    assert not Engine(sec_field).run("word count").ok
    sec_input = _backend_with_selection("secret", secure_input=True)
    assert not Engine(sec_input).run("word count").ok
    pw_app = _backend_with_selection("secret", app_name="1Password")
    assert not Engine(pw_app).run("word count").ok


def test_selection_preserved_from_glance_into_planner(script, done):
    backend = _backend_with_selection("quarterly revenue grew 12%")
    planner = script([done])
    eng = Engine(backend, planner)
    res = eng.run("summarize this briefly")
    assert res.ok
    assert planner.asks[0].snap.selection == "quarterly revenue grew 12%"
