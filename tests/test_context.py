from __future__ import annotations

from prontus.context import ContextGraph, same_site_tab, should_use_same_tab, site_family
from prontus.engine import Engine
from prontus.planners.auto import PATIENCE, Auto
from prontus.planners.base import Ask, End
from prontus.planners.http import Ollama
from prontus.types import Snapshot, Step


def test_site_family_and_same_tab_detection():
    assert site_family("https://www.youtube.com/watch?v=123") == "youtube"
    assert site_family("https://studio.youtube.com/channel/abc") == "youtube"
    assert site_family("YouTube Studio - Google Chrome") == "youtube"
    assert site_family("https://github.com/pulls") == "github"

    # Same site family reuses active tab.
    assert same_site_tab("Google Chrome", "YouTube", "https://studio.youtube.com") is True
    assert should_use_same_tab("open creator studio", "Google Chrome", "YouTube", "https://studio.youtube.com") is True

    # Explicit "new tab" overrides same-site reuse.
    assert should_use_same_tab("open creator studio in a new tab", "Google Chrome", "YouTube", "https://studio.youtube.com") is False

    # Different site family branches cleanly into a new tab.
    assert should_use_same_tab("open github", "Google Chrome", "YouTube", "https://github.com") is False

    # Manual tab switch reflected in title beats stale current_url.
    assert same_site_tab("Google Chrome", "GitHub - Issues", "https://studio.youtube.com") is False


def test_context_graph_branches_switches_and_shares_on_cross_ref():
    g = ContextGraph(max_branches=3)
    b1, mode1 = g.route("open youtube", "Safari", "YouTube", "https://www.youtube.com")
    assert mode1 == "branch" and b1.id == "site:youtube"

    b2, mode2 = g.route("open creator studio", "Safari", "YouTube", "https://studio.youtube.com")
    assert mode2 == "same_tab" and b2.id == "site:youtube"

    b3, mode3 = g.route("open github", "Safari", "GitHub", "https://github.com")
    assert mode3 == "branch" and b3.id == "site:github" and b3.parent_id == "site:youtube"

    # Cross-branch reference shares sibling summary; normal request keeps context tight.
    tight = g.context_lines("open pull requests", "Safari", "GitHub")
    assert len(tight) == 1 and "youtube" not in " ".join(tight).lower()

    shared = g.context_lines("paste what I got from youtube earlier", "Safari", "GitHub")
    assert any("other active branches" in line and "youtube" in line for line in shared)

    # Returning to YouTube switches back cleanly instead of creating a duplicate branch.
    b4, mode4 = g.route("check analytics", "Safari", "YouTube")
    assert mode4 == "switch" and b4.id == "site:youtube"
    assert "youtube (active)" in g.overview() and "github" in g.overview()

    # Bounded LRU eviction keeps graph capped.
    g.route("open notes", "Notes", "Notes")
    g.route("open slack", "Slack", "Slack")
    assert len(g.branches) == 3


def test_engine_youtube_then_creator_studio_reuses_same_tab(mac):
    eng = Engine(mac)
    r1 = eng.run("open youtube")
    assert r1.ok and mac.log[-1] == "url https://www.youtube.com"
    assert eng.contexts.active is not None and eng.contexts.active.site == "youtube"

    # Simulates browser now showing YouTube.
    mac._apps["Safari"].title = "YouTube"
    r2 = eng.run("open creator studio")
    assert r2.ok and mac.log[-1] == "url same_tab https://studio.youtube.com"

    # Asking for an unrelated site opens in a new tab (branches context).
    r3 = eng.run("open github")
    assert r3.ok and mac.log[-1] == "url https://github.com"
    assert eng.contexts.active.site == "github"
    assert "github (active)" in eng.chat_aside("what tasks are open")
    assert "youtube" in eng.chat_aside("what tasks are open")


def test_engine_youtube_subpage_in_context(mac):
    eng = Engine(mac)
    mac.front = mac._apps["Safari"]
    mac._apps["Safari"].title = "YouTube"
    res = eng.run("open subscriptions")
    assert res.ok and mac.log[-1] == "url same_tab https://www.youtube.com/feed/subscriptions"


def test_ollama_dynamic_ctx_and_auto_fast_patience():
    assert PATIENCE <= 1.0
    ollama = Ollama("qwen3.5:4b-mlx", "http://127.0.0.1:11434")
    small = ollama._body(Ask("click Save", Snapshot("Notes")))
    assert small["options"]["num_ctx"] == 8192  # the same for all, or Ollama loads the model again
    assert small["options"]["num_predict"] == 450

    big = ollama._body(Ask("summarize this page", Snapshot("Safari"), page="Long article text..."))
    assert big["options"]["num_ctx"] == 8192
    assert big["options"]["num_predict"] == 900

    # Parallel warm runs both planners without waiting sequentially.
    order: list[str] = []

    class FakePlanner:
        def __init__(self, name):
            self.name, self.sees, self.about = name, False, ""

        def warm(self):
            order.append(self.name)

        def plan(self, ask):
            yield End("done")

        def close(self): ...

    auto = Auto(FakePlanner("Local"), FakePlanner("Cloud"), battery=lambda: False)
    auto.warm()
    assert set(order) == {"Local", "Cloud"}
    # Ensure Step import stays valid in context record smoke check.
    eng_ctx = ContextGraph()
    eng_ctx.record([Step("open", text="Notes")], "Opened Notes", "Notes", "Notes")
    assert eng_ctx.active is not None
