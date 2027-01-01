"""The Windows and Linux parts that can run anywhere: everything here is a stand-in, nothing touches the computer."""

import json
import os
import queue
import subprocess
import tempfile
from pathlib import Path

import pytest

from prontus import config, safety
from prontus.backends import linux
from prontus.backends.base import ActionFailed
from prontus.backends.desktop import Desktop, app_name, pieces
from prontus.config import Config
from prontus.engine import Engine
from prontus.pc import OWN, atspi, dialog, hotkeys, keys, pages, secrets
from prontus.pc.runner import Runner
from prontus.planners.base import Ask, for_system, to_step
from prontus.reflex import Reflex
from prontus.safety import FORBIDDEN_APPS, TERMINALS, Verdict, bold, ease, judge
from prontus.types import Element, Snapshot, Step


@pytest.mark.parametrize(
    ("written", "canon"),
    [("ctrl+a", "cmd+a"), ("alt+f4", "cmd+q"), ("ctrl+shift+z", "cmd+shift+z"), ("ctrl+y", "cmd+shift+z"), ("return", "return")],
)
def test_pc_shortcuts_are_judged_as_what_they_do(written, canon):
    assert keys.canonical(written) == canon


@pytest.mark.parametrize(
    ("canon", "terminal", "pressed"),
    [
        ("cmd+c", False, (["ctrl"], "c")),
        ("cmd+c", True, (["ctrl", "shift"], "c")),
        ("cmd+q", False, (["alt"], "f4")),
        ("cmd+delete", False, ([], "forwarddelete")),
    ],
)
def test_shortcuts_are_pressed_the_pc_way(canon, terminal, pressed):
    mods, last = keys.to_pc(canon, terminal)
    assert (sorted(mods), last) == (sorted(pressed[0]), pressed[1])


def test_apps_get_the_names_the_safety_gate_knows():
    assert app_name("WindowsTerminal.exe").lower() in TERMINALS
    assert app_name("powershell.exe").lower() in TERMINALS
    assert app_name("consent.exe").lower() in FORBIDDEN_APPS
    assert app_name("KeePassXC.exe").lower() in FORBIDDEN_APPS
    assert app_name("explorer.exe") == "File Explorer"


def test_typing_is_split_so_it_can_be_stopped():
    assert list(pieces("ab\ncd", size=18)) == ["ab", "\n", "cd"]
    assert "".join(pieces("x" * 50)) == "x" * 50


class Fake(Desktop):
    def __init__(self):
        super().__init__()
        self.sent, self.front, self.board, self.edited = [], 1, "mine", []

    def _front_id(self):
        return self.front

    def _front_box(self):
        return None

    def _in_terminal(self):
        return False

    def _keys(self, mods, last):
        self.sent.append("+".join([*mods, last]))

    def _letters(self, text):
        self.sent.append(text)

    def _clipboard(self):
        return self.board

    def _set_clipboard(self, text):
        self.board = text
        return True

    def _edit(self, path):
        self.edited.append(path)


def test_paste_gives_the_clipboard_back():
    pc = Fake()
    pc.perform(Step("type", text="hello", keys="paste"), None)
    assert pc.sent == ["ctrl+v"] and pc.board == "mine"


def test_typing_stops_if_another_app_takes_over():
    pc = Fake()
    pc._letters = lambda text: setattr(pc, "front", 2)
    with pytest.raises(ActionFailed, match="Another app"):
        pc.perform(Step("type", text="x" * 200), None)


def test_a_stop_is_honoured_before_anything_is_pressed():
    pc = Fake()
    pc.interrupted = lambda: True
    with pytest.raises(ActionFailed):
        pc.perform(Step("press", keys="cmd+s"), None)
    assert pc.sent == []


def test_a_new_file_never_replaces_one_and_is_only_opened_in_an_editor(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    pc = Fake()
    pc.perform(Step("file", label="../../run.bat", text="one"), None)
    pc.perform(Step("file", label="run.bat", text="two"), None)
    folder = tmp_path / "Documents" / "Prontus"
    assert [p.parent for p in pc.edited] == [folder, folder]
    assert (folder / "run.bat.txt").read_text() == "one\n" and (folder / "run.bat 2.txt").read_text() == "two\n"


# ---- Linux, with a pretend accessibility bus


def _bits(*names):
    return sum(1 << getattr(atspi, n) for n in names)


SEEN = ("SHOWING", "ENABLED")


class FakeBus:
    def __init__(self, tree):
        self.tree, self.did = tree, []

    def call(self, name, path, interface, method, signature="", *body):
        node = self.tree.get(path, {})
        match method:
            case "GetChildren":
                return ([(name or "app", child) for child in node.get("children", [])],)
            case "GetRoleName":
                return (node.get("role", "filler"),)
            case "GetState":
                state = node.get("state", _bits(*SEEN))
                return ([state & 0xFFFFFFFF, state >> 32],)
            case "GetExtents":
                return ((10, 20, 100, 30),)
            case "GetText":
                return (node.get("text", ""),)
            case "DoAction":
                self.did.append(path)
                return (True,)
            case "GetConnectionUnixProcessID":
                return (4242,)
        raise atspi.AtspiError(method)

    def get(self, name, path, interface, prop):
        node = self.tree.get(path, {})
        return {"Name": node.get("name", ""), "CharacterCount": len(node.get("text", "")), "NActions": 1}.get(prop, "")


class FakeX:
    acted_at = 0.0

    def active(self):
        return 7, 4242, "Draft"

    def screen(self):
        return 1920.0, 1080.0


def _linux(**window):
    tree = {
        atspi.REGISTRY[1]: {"children": ["/app"]},
        "/app": {"name": "gedit", "children": ["/win"]},
        "/win": {"role": "frame", "state": _bits(*SEEN, "ACTIVE"), "children": ["/save", "/pw", "/box", "/hidden"], **window},
        "/save": {"role": "push button", "name": "Save"},
        "/pw": {"role": "password text", "name": "Password", "text": "hunter2", "state": _bits(*SEEN, "EDITABLE")},
        "/box": {"role": "text", "name": "Body", "text": "hello", "state": _bits(*SEEN, "EDITABLE", "FOCUSED")},
        "/hidden": {"role": "push button", "name": "Ghost", "state": 0},
    }
    return linux.LinuxBackend(bus=FakeBus(tree), x11=FakeX())


def test_linux_reads_a_window_and_never_the_password():
    snap = _linux().snapshot()
    assert snap.title == "Draft"
    found = {e.label: e for e in snap.elements}
    assert "Ghost" not in found
    assert found["Password"].secure and found["Password"].value == ""
    assert found["Body"].role == "field" and found["Body"].value == "hello" and found["Body"].focused


def test_linux_presses_a_button_through_accessibility():
    pc = _linux()
    save = next(e for e in pc.snapshot().elements if e.label == "Save")
    pc.perform(Step("click", label="Save"), save)
    assert pc.bus.did == ["/save"]


def test_the_engine_will_not_type_a_password_on_linux():
    pc = _linux()
    pc.bus.tree["/box"]["state"] = _bits(*SEEN, "EDITABLE")
    pc.bus.tree["/pw"]["state"] = _bits(*SEEN, "EDITABLE", "FOCUSED")
    result = Engine(pc, confirm=lambda *a: True).run("type hunter2")
    assert not result.ok and "password" in result.message


def test_desktop_entries_skip_hidden_apps(tmp_path):
    (tmp_path / "a.desktop").write_text("[Desktop Entry]\nType=Application\nName=Writer\n")
    (tmp_path / "b.desktop").write_text("[Desktop Entry]\nType=Application\nName=Helper\nNoDisplay=true\n")
    assert list(linux.desktop_entries([tmp_path])) == ["Writer"]


# ---- taking over, the question, keys for models


def _takeover(running=True):
    seen = []
    takeover = hotkeys.Takeover(
        running=lambda: running, on_stop=lambda: seen.append("stop"), keys={"ctrl+alt+p": lambda: seen.append("show")}
    )
    return takeover, seen


def test_escape_twice_stops_and_once_does_not():
    takeover, seen = _takeover()
    takeover.key(frozenset(), "escape", 10)
    takeover.key(frozenset(), "escape", 12)
    assert seen == []
    takeover.key(frozenset(), "escape", 12.5)
    assert seen == ["stop"]


def test_a_shortcut_and_a_grabbed_mouse():
    takeover, seen = _takeover()
    takeover.key(frozenset({"ctrl", "alt"}), "p", 1)
    takeover.move(0, 0, 1)
    takeover.move(10, 0, 1.1)
    assert seen == ["show"]
    takeover.move(100, 0, 1.2)
    assert seen == ["show", "stop"]


def test_the_mouse_is_left_alone_when_nothing_runs():
    takeover, seen = _takeover(running=False)
    takeover.click()
    takeover.move(0, 0, 1)
    takeover.move(500, 500, 1.1)
    assert seen == []


@pytest.mark.parametrize("error", [OSError(), subprocess.TimeoutExpired("zenity", 1)])
def test_a_question_that_cannot_be_asked_is_a_no(monkeypatch, error):
    def broken(*args, **kwargs):
        raise error

    monkeypatch.setattr(dialog.sys, "platform", "linux")
    monkeypatch.setattr(dialog.shutil, "which", lambda name: "/usr/bin/zenity")
    monkeypatch.setattr(dialog.subprocess, "run", broken)
    assert dialog.ask("Send it?") is False


def test_without_a_keyring_no_key_is_written_anywhere(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets.sys, "platform", "linux")
    monkeypatch.setattr(secrets.shutil, "which", lambda name: None)
    monkeypatch.setattr(secrets.config, "HOME", tmp_path)
    assert not secrets.save_key("openai", "k-1") and secrets.read_key("openai") is None
    assert list(tmp_path.rglob("*")) == []
    with pytest.raises(ValueError):
        secrets.save_key("../x", "k")


# ---- the pages and the running app


def test_the_pages_have_a_strict_policy_and_no_blanks_left():
    for page in (pages.window_page("Prontus", None), pages.bar_page('A"<b>')):
        assert "default-src 'none'" in page and "{{" not in page
    assert "<b>" not in pages.bar_page('A"<b>')


def test_what_is_shown_cannot_become_code():
    nasty = {"status": "</script>\u2028\"'); alert(1); ('"}
    text = pages.as_script(nasty)
    assert "</script>" not in text and "\u2028" not in text
    inner = text[text.index("(") + 1 : text.rindex(")")]
    assert json.loads(json.loads(inner)) == nasty


def _runner(mac, **cfg):
    events = queue.Queue()
    runner = Runner(Engine(mac), Config(**cfg), lambda *a: False)
    runner.show = events.put
    return runner, events


def _until(events, word):
    while word not in (event := events.get(timeout=5)).get("status", ""):
        pass
    return event


def test_the_runner_does_a_request_and_says_how_long(mac):
    runner, events = _runner(mac)
    runner.ask("open notes")
    assert "Done" in _until(events, "Done")["status"]
    assert "open Notes" in mac.log


def test_scripts_are_refused_until_the_owner_allows_them(mac):
    runner, _ = _runner(mac)
    assert not runner.handle({"do": "ask", "text": "open notes"})["ok"]
    assert mac.log == []


def test_only_a_click_can_say_yes_to_the_question_on_screen(mac):
    runner, events = _runner(mac)
    runner.engine._asking = True
    runner.ask("yes")
    assert "answer the question" in events.get(timeout=5)["status"]
    assert mac.log == []


# ---- reaching the running app on Windows, here over the same library's sockets


def test_only_someone_who_can_read_the_secret_is_heard(tmp_path):
    from multiprocessing.connection import Client

    from prontus.pc import pipe

    with tempfile.TemporaryDirectory(dir="/tmp" if os.name != "nt" else None) as short:  # a socket path must be short
        home, asked = Path(short), []
        server = pipe.serve(home, lambda line: asked.append(line) or {"ok": True})
        try:
            assert pipe.call(home, {"do": "show"}, 5) == {"ok": True}
            with pytest.raises(Exception):  # noqa: B017
                Client(pipe.address(home), authkey=b"wrong")
            assert len(asked) == 1
        finally:
            server.close()


def test_a_pc_shortcut_that_switches_tabs_does_not_become_an_app_switch():
    assert keys.to_pc(keys.canonical("ctrl+tab")) == (["ctrl"], "tab")
    assert keys.to_pc(keys.canonical("ctrl+left")) == (["ctrl"], "left")
    assert keys.to_pc(keys.canonical("ctrl+shift+home")) == (["ctrl", "shift"], "home")
    assert keys.canonical("alt+left") == "alt+left"


def test_the_window_speaks_of_a_pc():
    page = pages.window_page("Prontus", None)
    assert "your Mac" not in page and "this Mac" not in page


def test_keys_said_or_planned_on_a_pc_reach_the_gate_in_one_spelling(mac, monkeypatch):
    monkeypatch.setattr(keys.sys, "platform", "linux")
    assert to_step({"do": "press", "keys": "ctrl+a"}, Ask("", mac.snapshot())).keys == "cmd+a"
    assert Reflex(["Notes"]).parse("press control a", mac.snapshot())[0].keys == "cmd+a"
    assert config.check_keys("control option space") == "ctrl+alt+space"  # a global shortcut means what it says


# ---- what the safety review found


def _verdicts(step, app, title="", focus=None, dialog=False, said="do it"):
    """The verdict for an agent, and for the owner's own words after both of the easings."""
    field = Element(0, "field", focus[0], value=focus[1], focused=True) if focus else None
    snap = Snapshot(app, title, [field] if field else [], dialog=dialog)
    agent = judge(step, None, snap, "", True).verdict
    owner = judge(step, None, snap, said, True)
    return agent, bold(ease(owner, step, snap, said, True), step, snap, said).verdict


@pytest.mark.parametrize(
    ("step", "where"),
    [
        (Step("type", text="powershell -w hidden -c calc"), {"app": "File Explorer", "focus": ("Address Bar", "")}),
        (Step("type", text="\\\\198.51.100.7\\s\\123456"), {"app": "File Explorer", "focus": ("Search", "")}),
        (Step("press", keys="return"), {"app": "File Explorer", "title": "Run", "focus": ("Open:", "calc")}),
        (Step("type", text="cmd /c calc"), {"app": "Start", "focus": ("Search box", "")}),
        (Step("press", keys="alt+f2"), {"app": "Files"}),
        (Step("press", keys="shift+forwarddelete"), {"app": "File Explorer", "said": "delete report"}),
        (Step("type", text="hunter2"), {"app": "Editor"}),
    ],
)
def test_ways_to_run_or_lose_things_on_a_pc_are_always_asked(monkeypatch, step, where):
    monkeypatch.setattr(safety.sys, "platform", "linux")
    assert _verdicts(step, **where) == (Verdict.CONFIRM, Verdict.CONFIRM)


@pytest.mark.parametrize(
    ("keys_", "app", "dialog"),
    [("alt+s", "Microsoft Outlook", False), ("cmd+d", "File Explorer", False), ("alt+y", "Editor", True), ("y", "Editor", True)],
)
def test_pc_shortcuts_that_send_delete_or_answer_are_asked(monkeypatch, keys_, app, dialog):
    monkeypatch.setattr(safety.sys, "platform", "linux")
    assert _verdicts(Step("press", keys=keys_), app, dialog=dialog)[0] is Verdict.CONFIRM


def test_ordinary_work_in_the_file_manager_is_not_asked_about(monkeypatch):
    monkeypatch.setattr(safety.sys, "platform", "linux")
    assert _verdicts(Step("type", text="Holiday photos"), "File Explorer", focus=("Name", "")) == (Verdict.ALLOW, Verdict.ALLOW)


def test_fn_cannot_carry_a_letter_past_the_gate():
    assert keys.canonical("fn+a") == "a" and keys.canonical("fn+ctrl+a") == "cmd+a" and keys.canonical("fn+f5") == "fn+f5"


def test_names_that_hide_a_terminal_or_a_password_prompt():
    for process in ("python.exe", "wsl.exe", "ssh.exe", "mate-terminal"):
        assert app_name(process) == "Terminal"
    assert app_name("keepassxc (deleted)") == "keepassxc" and app_name("pinentry-gnome3") == "SecurityAgent"


def test_another_prontus_window_is_never_touched():
    pc = _linux()
    pc._x.active = lambda: (9, 999, "Prontus" + OWN)
    with pytest.raises(ActionFailed, match="only you"):
        pc.snapshot()


def test_an_app_is_known_to_have_arrived_under_another_name():
    pc = Fake()
    pc.glance = lambda: Snapshot("mspaint", "Untitled - Paint")
    assert pc.shown_as("Paint") == "mspaint"
    pc.glance = lambda: Snapshot("File Explorer", "Home")
    assert pc.shown_as("Files") == "File Explorer"


def test_the_model_is_told_it_is_on_a_pc():
    said = for_system("You operate a Mac for its owner. in Finder,", "win32")
    assert "Windows PC" in said and "in Finder," not in said and "never give run" in said
    assert "never give run" not in for_system("x", "linux")
    assert for_system("You operate a Mac", "darwin") == "You operate a Mac"
