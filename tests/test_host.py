"""The engine's side of the native Windows app. The app itself is C# and is tried on a real Windows machine by CI."""

from __future__ import annotations

import io
import json
import threading
import time

from prontus.backends.sim import SimApp, SimBackend
from prontus.config import Config
from prontus.engine import Engine
from prontus.pc import OWN, host, pages
from prontus.pc.autostart import command
from prontus.pc.runner import Runner
from prontus.types import Step


def sent(out: io.StringIO, kind: str) -> list[dict]:
    return [m for m in map(json.loads, out.getvalue().splitlines()) if m["t"] == kind]


def until(what, seconds: float = 5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := what():
            return got
        time.sleep(0.01)
    raise AssertionError("gave up waiting")


def started(tmp_path, monkeypatch):
    monkeypatch.setattr("prontus.pc.desk.setup", lambda: None)
    out = io.StringIO()
    app = host.Host(out)
    cfg = Config(planner="none", home=tmp_path)
    runner = Runner(Engine(SimBackend([SimApp("Finder", []), SimApp("Notes", [("field", "Note")])]), None, confirm=lambda *a: False), cfg, app.ask)
    app.attach(runner, cfg.name, dict(cfg.keys))
    return app, runner, out


def test_hello_gives_the_app_its_page_and_keys(tmp_path, monkeypatch):
    _, _, out = started(tmp_path, monkeypatch)
    hello = sent(out, "hello")[0]
    assert hello["mark"] == OWN and hello["keys"]["ctrl+alt+space"] == "show"
    assert "chrome.webview.postMessage" in hello["page"] and "unsafe-eval" not in hello["page"]
    assert "pywebview" not in hello["page"]
    assert "unsafe-eval" in pages.bar_page("Prontus")  # the Linux and Python window still needs it


def test_a_request_from_the_app_runs(tmp_path, monkeypatch):
    app, _, out = started(tmp_path, monkeypatch)
    assert app.handle(json.dumps({"t": "ask", "text": "open Notes"}))
    until(lambda: any(m["data"].get("mood") == "done" for m in sent(out, "bar")))
    assert sent(out, "hide")  # out of the way, so the request runs in the app underneath


def test_the_window_is_answered(tmp_path, monkeypatch):
    app, _, out = started(tmp_path, monkeypatch)
    app.handle(json.dumps({"t": "desk", "body": json.dumps({"id": 0, "do": "ready"})}))
    assert sent(out, "ready")
    app.handle(json.dumps({"t": "desk", "body": json.dumps({"id": 7, "do": "nothing_like_this"})}))
    script = until(lambda: sent(out, "window"))[0]["script"]
    assert script.startswith("window.fromApp") and "I do not know" in script


def test_only_a_clear_yes_is_a_yes(tmp_path, monkeypatch):
    app, _, out = started(tmp_path, monkeypatch)
    step = Step("key", keys="cmd+delete")
    for reply, expected in ((True, True), (False, False), ("yes", False), (1, False)):
        answers: list[bool] = []
        seen = len(sent(out, "confirm"))
        thread = threading.Thread(target=lambda: answers.append(app.ask("it deletes", step)))  # noqa: B023
        thread.start()
        question = until(lambda: sent(out, "confirm")[seen:])[0]  # noqa: B023
        assert question["title"].endswith(OWN)
        app.handle(json.dumps({"t": "answer", "id": question["id"], "ok": reply}))
        thread.join(5)
        assert answers == [expected]


def test_the_app_closing_answers_no(tmp_path, monkeypatch):
    app, _, out = started(tmp_path, monkeypatch)
    answers: list[bool] = []
    thread = threading.Thread(target=lambda: answers.append(app.ask("it sends", Step("key", keys="return"))))
    thread.start()
    until(lambda: sent(out, "confirm"))
    app.listen(io.StringIO(""))
    thread.join(5)
    assert answers == [False]
    assert app.ask("it sends", Step("key", keys="return")) is False


def test_rubbish_is_ignored(tmp_path, monkeypatch):
    app, _, _ = started(tmp_path, monkeypatch)
    for line in ("", "not json", "[1]", '{"no": "kind"}', '{"t": "answer", "id": 99, "ok": true}', '{"t": "desk", "body": "x"}'):
        assert app.handle(line)
    assert app.handle('{"t": "quit"}') is False


def test_start_with_windows_starts_the_native_app(monkeypatch):
    monkeypatch.setenv("PRONTUS_APP_EXE", r"C:\Apps\Prontus\Prontus.exe")
    assert command() == [r"C:\Apps\Prontus\Prontus.exe"]
