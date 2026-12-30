import os
import plistlib
import stat
import subprocess
import tempfile
import tomllib
from pathlib import Path

import pytest

from prontus import app, control
from prontus.config import DEFAULT_KEYS, TEMPLATE, load, set_key, set_value


def test_shortcuts_can_be_added_changed_and_removed(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('# mine\nplanner = "none"\n')  # from before shortcuts existed
    assert load(path).keys == DEFAULT_KEYS
    assert set_key("control option n", 'open Notes and type "hi"', path) == "ctrl+alt+n"
    assert load(path).keys == DEFAULT_KEYS | {"ctrl+alt+n": 'open Notes and type "hi"'}
    set_key("alt+ctrl+n", "open Mail", path)
    set_key("ctrl+alt+m", "", path)
    keys = load(path).keys
    assert keys["ctrl+alt+n"] == "open Mail" and "ctrl+alt+m" not in keys and path.read_text().startswith("# mine")


@pytest.mark.parametrize("bad", ["n", "cmd+c", "shift+a", "ctrl+banana"])
def test_shortcuts_that_would_get_in_the_way_are_refused(tmp_path, bad):
    with pytest.raises(ValueError):
        set_key(bad, "open Notes", tmp_path / "c.toml")


def test_the_written_settings_file_loads(tmp_path):
    text = TEMPLATE.format(name="Prontus", planner="none", model="", offline="true", allow_scripts="false", language="english")
    assert tomllib.loads(text)["keys"] == DEFAULT_KEYS
    path = tmp_path / "config.toml"
    path.write_text(text)
    set_value("allow_scripts", True, path)
    assert load(path).allow_scripts and load(path).keys == DEFAULT_KEYS


def test_the_socket_is_private_and_survives_bad_input():
    with tempfile.TemporaryDirectory(dir="/tmp") as short:  # socket paths have a length limit
        home = Path(short)
        assert control.call(home, {"do": "show"}) is None
        server = control.serve(home, lambda m: {"ok": True, "message": m["do"]})
        assert stat.S_IMODE(os.stat(control.path(home)).st_mode) == 0o600
        assert control.call(home, {"nothing": 1})["ok"] is False
        assert control.call(home, {"do": "x" * 9000})["ok"] is False
        assert control.call(home, {"do": "show"}) == {"ok": True, "message": "show"}
        server.close()


def test_the_app_is_rebuilt_only_when_it_changed(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(app.subprocess, "run", lambda *c, **k: None)
    monkeypatch.setattr(app, "_run", lambda *c: ran.append(Path(c[0]).name))
    monkeypatch.setattr(app, "command_path", lambda: "/x/bin/prontus")
    where = tmp_path / "Prontus.app"
    assert app.build("0.1.0", where) and ran[0] == "clang" and ran[-1] == "codesign" and ran.count("sips") == 10
    made = plistlib.loads((where / "Contents/Info.plist").read_bytes())
    assert made["ProntusCommand"] == "/x/bin/prontus" and made["NSMicrophoneUsageDescription"]
    assert app.build("0.2.0", where) is False  # a rebuild would make macOS forget its permissions
    monkeypatch.setattr(app, "command_path", lambda: "/y/bin/prontus")
    assert app.build("0.2.0", where) is True


def test_a_failed_build_keeps_the_old_app(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "command_path", lambda: "/x/prontus")
    where = tmp_path / "Prontus.app"
    (where / "Contents").mkdir(parents=True)
    (where / "Contents/keep").write_text("old")

    def fail(*c):
        raise app.BuildError("clang failed")

    monkeypatch.setattr(app, "_run", fail)
    with pytest.raises(app.BuildError):
        app.build("0.1.0", where)
    assert (where / "Contents/keep").exists() and [p.name for p in tmp_path.iterdir()] == ["Prontus.app"]


def test_missing_tools_are_explained():
    with pytest.raises(app.BuildError, match="xcode-select --install"):
        app._run("/no/such/clang")
    assert subprocess  # used by the module under test
