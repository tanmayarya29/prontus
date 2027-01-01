"""Plain data shared by every layer. Nothing here imports a platform library."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

# Everything the engine can carry out. Planner output is checked against this set.
KINDS = {
    "click", "double_click", "right_click", "type", "press", "scroll",
    "open", "url", "wait", "point", "run", "system", "remind", "event", "read", "file", "drag", "draw", "sketch",
}
TARGETED = {"click", "double_click", "right_click", "point"}


@dataclass(frozen=True, slots=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2


@dataclass(slots=True)
class Element:
    id: int
    role: str
    label: str
    rect: Rect | None = None
    value: str = ""
    enabled: bool = True
    focused: bool = False
    secure: bool = False
    pressable: bool = False
    handle: Any = field(default=None, repr=False, compare=False)
    page: bool = False       # on the web page itself, not one of the browser's own buttons
    area: Rect | None = field(default=None, repr=False, compare=False)  # what can be seen of the list or page it sits in


@dataclass(slots=True)
class Snapshot:
    app: str
    title: str = ""
    elements: list[Element] = field(default_factory=list)
    screen: tuple[float, float] = (0, 0)
    partial: bool = False
    dialog: bool = False         # a dialog or sheet is in front, so OK and Return decide something
    default: str = ""            # the button Return would press
    selection: str = ""          # text the owner has selected
    window: Rect | None = None   # where the front window is
    secure_input: bool = False   # some app has asked macOS to hide the keyboard from others

    def by_id(self, element_id: int) -> Element | None:
        # Ids are positions in the list, so this is O(1) for the backends we ship.
        if 0 <= element_id < len(self.elements) and self.elements[element_id].id == element_id:
            return self.elements[element_id]
        return next((e for e in self.elements if e.id == element_id), None)

    @property
    def focused(self) -> Element | None:
        return next((e for e in self.elements if e.focused), None)

    def signature(self) -> tuple:
        return (self.app, self.title, tuple((e.role, e.label, e.value[:80], e.focused) for e in self.elements))


@dataclass(frozen=True, slots=True)
class Step:
    kind: str
    label: str = ""          # target by name: survives a screen change, so it can be replayed
    role: str = ""
    id: int | None = None    # target by number: only valid for the snapshot it came from
    text: str = ""           # type: the text. open: the app. url: the address. point: the note
    keys: str = ""           # press: "cmd+shift+t". remind, event: "2026-12-25 13:00"
    direction: str = "down"
    amount: int = 5
    seconds: float = 0.0
    x: float | None = None   # screen points, only from a planner that was shown a screenshot
    y: float | None = None
    to: tuple[float, float] | None = None  # drag: where to let go
    area: Rect | None = None   # draw: the place it is about. `beyond` is where an arrow goes
    beyond: Rect | None = None
    seen: str | None = None  # what is written at x, y, read by us and never by the model. None: nobody looked
    risky: bool = False      # the planner's own opinion; it can add a confirmation, never remove one

    def with_(self, **changes: Any) -> Step:
        return replace(self, **changes)

    def describe(self) -> str:
        target = f"“{self.label}”" if self.label else (f"({self.x:.0f}, {self.y:.0f})" if self.x is not None else "")
        match self.kind:
            case "type":
                return f"Type {len(self.text)} characters"
            case "drag":
                return f"Drag {self.label}" if self.label else "Drag"
            case "press":
                return f"Press {self.keys}"
            case "scroll":
                return f"Scroll {self.direction}"
            case "open":
                return f"Open {self.text}"
            case "url":
                return f"Go to {self.text}"
            case "file":
                return f"Make the file {self.label}"
            case "read":
                return f"Read {self.text}"
            case "run":
                return f"Run {self.text}"
            case "remind":
                return f"Remind you: {self.text}" + (f", {self.keys}" if self.keys else "")
            case "event":
                return f"Add to calendar: {self.text}, {self.keys}"
            case "system":
                from prontus.system import describe

                return describe(self.text)
            case "wait":
                return "Wait"
            case "draw":
                return f"Draw {self.keys}"
            case "sketch":
                return f"Draw {self.label or 'a picture'}"
            case "point":
                return f"Point at {target}"
        return f"{self.kind.replace('_', ' ').capitalize()} {target}"


@dataclass(slots=True)
class Result:
    ok: bool
    tier: str                 # reflex | recall | planner | none
    message: str = ""
    steps: list[Step] = field(default_factory=list)
    ms_first_action: float | None = None
    ms_total: float = 0.0
    model_calls: int = 0
    card: dict | None = None  # the answer laid out, see cards.py
    private: bool = False     # the steps hold text from the screen, so only their kind is written down
