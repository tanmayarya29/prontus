import sys

import pytest

from prontus.backends.sim import SimApp, SimBackend
from prontus.planners.base import End, PlannerError


class Script:
    """A planner that plays back fixed replies, one list per round."""

    name = "script"

    def __init__(self, *rounds):
        self.rounds, self.asks = list(rounds), []

    def plan(self, ask):
        self.asks.append(ask)
        if not self.rounds:
            raise PlannerError("asked too often")
        yield from self.rounds.pop(0)

    def warm(self): ...
    def close(self): ...


@pytest.fixture
def script():
    return Script


@pytest.fixture
def done():
    return End("done")


@pytest.fixture
def mac():
    mail = SimApp("Mail", [("button", "Send"), ("button", "Reply"), ("field", "Message"), ("link", "Invoice 1042")])
    notes = SimApp("Notes", [("button", "New Note"), ("field", "Body")])
    safari = SimApp("Safari", [("field", "Address"), ("link", "Docs"), ("field", "Password", {"secure": True})])
    editor = SimApp("Editor", [("button", "Save"), ("button", "Export"), ("field", "Title"), ("button", "Close")])
    editor.menu = [("menuitem", "Export as PDF…"), ("menuitem", "Move to Trash")]
    term = SimApp("Terminal", [("field", "shell")])
    return SimBackend([editor, notes, mail, safari, term, SimApp("Google Chrome", []), SimApp("Visual Studio Code", [])])


# What these check does not exist on Windows: Unix file modes, Unix sockets, a shell, and a script run by its first line.
_NOT_ON_WINDOWS = {
    "test_the_socket_is_private_and_survives_bad_input",
    "test_a_taught_command_runs_and_can_be_forgotten",
    "test_an_unfinished_goal_outlives_a_restart",
    "test_pairing_key_is_private_and_can_be_replaced",
    "test_claude_code_signed_out_is_explained",
    "test_claude_code_uses_the_plan_not_a_stray_key",
    "test_a_command_runs_only_when_the_terminal_is_on_and_the_owner_agrees",
    "test_command_output_goes_back_to_the_model_marked_as_content",
    "test_commands_stop_and_hide_keys",
    "test_memory_keeps_only_what_it_is_told",
    "test_history_keeps_no_secrets_and_can_be_off",
    "test_knows_the_owner_and_nobody_else",
}


def pytest_collection_modifyitems(config, items):
    if sys.platform == "win32":
        for item in items:
            if item.originalname in _NOT_ON_WINDOWS:
                item.add_marker(pytest.mark.skip(reason="needs Unix: file modes, sockets, a shell or a script"))
