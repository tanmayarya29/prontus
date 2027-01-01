from __future__ import annotations

import threading
import time
from types import SimpleNamespace

from prontus import config, weather
from prontus.desk import Desk
from prontus.engine import IMPLICIT_WINDOW, Engine
from prontus.recall import Recall
from prontus.types import Step


def _seed_recall(mac, request: str = "export project report"):
    recall = Recall(":memory:")
    assert recall.put(request, "Editor", [Step("click", label="Export", role="button")])
    return recall, Engine(mac, recall=recall)


def test_recall_implicit_miss_increments_and_evicts():
    recall = Recall(":memory:")
    assert recall.implicit_miss("nonexistent", "Editor") is False
    assert recall.put("export report", "Editor", [Step("click", label="Export", role="button")])
    assert recall.implicit_miss("export report", "Editor") is True
    assert recall.get("export report", "Editor") is not None
    assert recall.implicit_miss("export report", "Editor") is True
    assert recall.get("export report", "Editor") is None


def test_cancel_within_window_evicts_recall_after_two_misses(mac):
    recall, eng = _seed_recall(mac)
    res = eng.run("export project report")
    assert res.ok and res.tier == "recall"
    assert eng.note_cancel() is True
    assert recall.get("export project report", "Editor") is not None

    # A second cancel right after recall hits misses >= 2 and evicts.
    res2 = eng.run("export project report")
    assert res2.ok and res2.tier == "recall"
    assert eng.note_cancel() is True
    assert recall.get("export project report", "Editor") is None


def test_worked_resets_miss_count(mac):
    recall, eng = _seed_recall(mac)
    eng.run("export project report")
    assert eng.note_cancel() is True
    # Running again and moving on without cancelling resets misses back to 0.
    assert eng.run("export project report").tier == "recall"
    eng.run("scroll down")
    assert eng.run("export project report").tier == "recall"
    assert eng.note_cancel() is True
    assert recall.get("export project report", "Editor") is not None


def test_cancel_after_window_or_untrusted_does_not_penalize(mac):
    recall, eng = _seed_recall(mac)
    eng.run("export project report")
    at, tier, req, app = eng._last_auto
    eng._last_auto = (at - IMPLICIT_WINDOW - 1.0, tier, req, app)
    assert eng.note_cancel() is False
    assert recall.get("export project report", "Editor") is not None

    # Untrusted recall execution never records _last_auto.
    eng.run("export project report", trusted=False)
    assert eng._last_auto is None
    assert eng.note_cancel() is False
    assert recall.get("export project report", "Editor") is not None


def test_undo_within_window_records_implicit_miss(mac):
    recall, eng = _seed_recall(mac)
    eng.run("export project report")
    eng.run("undo")
    assert recall.get("export project report", "Editor") is not None
    # Second undo right after second recall evicts it.
    eng.run("export project report")
    eng.run("undo")
    assert recall.get("export project report", "Editor") is None


def test_unrelated_request_clears_last_auto(mac):
    recall, eng = _seed_recall(mac)
    eng.run("export project report")
    eng.run("open Notes")
    assert eng._last_auto is None
    assert eng.note_cancel() is False
    assert recall.get("export project report", "Editor") is not None


def test_offline_blocks_direct_weather_fetch(mac, monkeypatch):
    mac.live = True
    called = False

    def boom(url, timeout=2.5):
        nonlocal called
        called = True
        raise AssertionError("network must not be called when offline=True")

    monkeypatch.setattr("prontus.engine.fetch_raw", boom)
    monkeypatch.setattr(weather, "asked", lambda text: ("Bengaluru", "now") if "weather" in text.lower() else None)
    eng = Engine(mac, offline=True)
    res = eng.run("what is the weather in Bengaluru")
    assert not called
    assert not res.ok


def test_desk_status_checks_locked_and_witness_over():
    witness = SimpleNamespace(_over=threading.Event(), lookouts=[])
    backend = SimpleNamespace(locked=lambda: True)
    engine = SimpleNamespace(witness=witness, backend=backend)
    cfg = config.Config(watch=True, offline=True)
    bar = SimpleNamespace(engine=engine, cfg=cfg, sharing=SimpleNamespace(on=False, provider="", local=False))
    desk = Desk.__new__(Desk)
    desk.bar = bar
    ready = [{"id": "screen", "ok": True, "must": False, "title": "screen"}]
    assert desk._status(ready)["witness"] is False
    backend.locked = lambda: False
    assert desk._status(ready)["witness"] is True
    witness._over.set()
    assert desk._status(ready)["witness"] is False


def test_private_requests_are_not_kept_as_last_auto(mac):
    recall, eng = _seed_recall(mac, "type password")
    assert eng.run("type password").ok is False or eng._last_auto is None
    assert time.monotonic() > 0
