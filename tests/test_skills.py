import json

import pytest

from prontus.connect import _by_file
from prontus.engine import Engine
from prontus.planners.base import render
from prontus.skills import SkillError, Skills, parse

GOOD = '''name = "Standup"
app = "Editor"
tips = "cmd+k jumps"
[[command]]
say = ["standup {text}"]
steps = [["open", "Notes"], ["type", "{text}"]]'''


def brief(steps):
    return steps and [(s.kind, s.text or s.keys or s.label or s.seconds) for s in steps]


@pytest.mark.parametrize("said, steps", [
    ("Message Priya on Slack saying running late", [("open", "Slack"), ("press", "cmd+k"), ("type", "Priya"), ("wait", 0.8),
                                                    ("press", "return"), ("wait", 0.8), ("type", "running late"), ("press", "return")]),
    ("please make a new google doc", None),
    ("new google doc please", [("url", "https://docs.new")]),
    ("directions to MG Road & back", [("url", "https://www.google.com/maps/dir/?api=1&destination=MG+Road+%26+back")]),
    ("translate this page to hindi", None),
    ("message Priya on slack saying hi and then open mail", None),
    ("remind me to call the bank", [("open", "Reminders"), ("press", "cmd+n"), ("wait", 0.4), ("type", "call the bank")]),
    ("my pull requests on github", [("url", "https://github.com/pulls")]),
    ("search gmail for invoice", [("url", "https://mail.google.com/mail/u/0/#search/invoice")]),
    ("calendar week view", [("open", "Calendar"), ("press", "cmd+2")]),
    ("text Asha saying on my way", [("open", "Messages"), ("press", "cmd+n"), ("wait", 0.4), ("type", "Asha"),
                                    ("wait", 0.8), ("press", "return"), ("press", "tab"), ("type", "on my way")]),
    ("cursor ai chat", [("open", "Cursor"), ("press", "cmd+l")]),
    ("new notion page", [("open", "Notion"), ("press", "cmd+n")]),
    ("pause spotify", [("open", "Spotify"), ("press", "space")]),
    ("new terminal tab", [("open", "Terminal"), ("press", "cmd+t")]),
])
def test_built_in_skills(said, steps):
    assert brief(Skills().match(said)) == steps


def test_all_built_in_skills_parse_cleanly():
    book = Skills()
    assert not book.problems
    names = {s.name for s in book.all}
    assert {"GitHub", "Gmail", "Calendar", "Messages", "Cursor", "Notion", "Spotify", "Terminal"} <= names


def test_your_own_skill_runs_wins_and_gives_tips(mac, script, done, tmp_path):
    source = tmp_path / "s.toml"
    source.write_text(GOOD + '\n[[command]]\nsay = ["new google doc"]\nsteps = [["open", "Notes"]]')
    Skills(tmp_path / "skills").add(source)
    book = Skills(tmp_path / "skills")
    assert brief(book.match("new google doc")) == [("open", "Notes")]
    result = Engine(mac, skills=book).run("standup shipped the app")
    assert result.ok and result.tier == "skill" and mac.typed == {"Body": "shipped the app"}
    mac.front = mac._apps["Editor"]
    planner = script([done])
    Engine(mac, planner, skills=book).run("do my usual thing with this somehow")
    assert "cmd+k jumps" in render(planner.asks[0])


def test_a_skill_still_asks_before_sending(mac, tmp_path):
    (tmp_path / "m.toml").write_text('name="M"\n[[command]]\nsay="mail them {t}"\nsteps=[["open","Mail"],["type","{t}"],["click","Send"]]')
    result = Engine(mac, skills=Skills(tmp_path)).run("mail them hello")
    assert not result.ok and "click Send" not in mac.log


@pytest.mark.parametrize("bad", [
    "nonsense", 'about = "no name"', GOOD.replace('"type", "{text}"', '"run", "rm"'), GOOD.replace("{text}\"]]", "{other}\"]]"),
    GOOD.replace("standup {text}", "{text}"), GOOD.replace('"open", "Notes"', '"url", "https://{text}.com"'),
    GOOD.replace('"open", "Notes"', '"url", "file:///etc"'), GOOD.replace('"open", "Notes"', '"press", "banana"'),
])
def test_bad_skills_are_refused(bad):
    with pytest.raises(SkillError):
        parse(bad)


def test_one_broken_file_does_not_stop_the_others(tmp_path):
    (tmp_path / "a.toml").write_text("nonsense")
    (tmp_path / "b.toml").write_text(GOOD)
    book = Skills(tmp_path, builtin=False)
    assert [s.name for s in book.all] == ["Standup"] and len(book.problems) == 1


def test_connecting_keeps_what_an_app_already_had(tmp_path):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "x"}}}))
    assert "connected" in _by_file(path)("/bin/prontus")
    data = json.loads(path.read_text())
    assert data["theme"] == "dark" and set(data["mcpServers"]) == {"other", "prontus"}
    assert "prontus" not in (tmp_path / "c.json.before-prontus").read_text()
    assert _by_file(path)("/bin/prontus") == "already connected"
    path.write_text("{ // comments\n}")
    assert "left alone" in _by_file(path)("/bin/prontus") and path.read_text().startswith("{ //")
