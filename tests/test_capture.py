from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS backend only")


def _fake_backend(capture_bin: Path | None):
    from prontus.backends import mac

    obj = mac.MacBackend.__new__(mac.MacBackend)
    obj._quick_shot = False
    obj._capture_bin = capture_bin
    return obj


def test_capture_tool_missing_and_executable(tmp_path, monkeypatch):
    from prontus.backends import mac

    fake_home = tmp_path / "home"
    monkeypatch.setattr(mac.Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(mac.shutil, "which", lambda name: None)
    assert mac._capture_tool() is None

    bin_path = fake_home / ".prontus" / "bin" / "prontus-capture"
    bin_path.parent.mkdir(parents=True)
    bin_path.write_text("#!/bin/sh\nexit 0\n")
    bin_path.chmod(0o755)
    assert mac._capture_tool() == bin_path


def test_capture_file_invokes_helper_and_handles_missing_or_failure(tmp_path, monkeypatch):
    from prontus.backends import mac

    tool = tmp_path / "prontus-capture"
    tool.write_text("#!/bin/sh\nexit 0\n")
    tool.chmod(0o755)
    out = tmp_path / "shot.png"
    backend = _fake_backend(tool)

    seen: list[list[str]] = []

    def fake_run(cmd, capture_output=True, timeout=10):
        seen.append(cmd)
        Path(cmd[cmd.index("--out") + 1]).write_bytes(b"pngdata")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(mac.subprocess, "run", fake_run)
    assert backend._capture_file(window_id=42, path=str(out), fmt="png", max_width=800) is True
    assert seen[-1] == [str(tool), "--window", "42", "--out", str(out), "--format", "png", "--max-width", "800"]

    assert backend._capture_file(display_id=1, path=str(out), fmt="jpeg") is True
    assert seen[-1] == [str(tool), "--display", "1", "--out", str(out), "--format", "jpeg"]

    # Ambiguous target args or missing binary return False safely.
    assert backend._capture_file(window_id=42, display_id=1, path=str(out)) is False
    assert _fake_backend(None)._capture_file(window_id=42, path=str(out)) is False

    def failing_run(cmd, capture_output=True, timeout=10):
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(mac.subprocess, "run", failing_run)
    assert backend._capture_file(window_id=42, path=str(tmp_path / "fail.png")) is False


def test_shot_falls_back_to_screencapture_when_helper_missing(tmp_path, monkeypatch):
    from prontus.backends import mac
    from prontus.types import Rect

    backend = _fake_backend(None)
    backend._front_window = lambda: (99, Rect(0, 0, 800, 600))
    calls: list[list[str]] = []

    def fake_tool(cmd, failed):
        calls.append(cmd)

    monkeypatch.setattr(mac, "_run_tool", fake_tool)
    monkeypatch.setattr(mac.eyes, "load", lambda path: object())
    img, box = backend._shot()
    assert img is not None and box == Rect(0, 0, 800, 600)
    assert calls and calls[0][0] == "/usr/sbin/screencapture"


def test_window_frame_skips_forbidden_apps(monkeypatch):
    from prontus.backends import mac

    backend = _fake_backend(Path("/nonexistent"))
    monkeypatch.setattr(
        mac.Quartz,
        "CGWindowListCopyWindowInfo",
        lambda opts, num: [{"kCGWindowOwnerName": "1Password", "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 500, "Height": 400}}],
    )
    assert backend.window_frame(123) is None
