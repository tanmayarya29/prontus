"""A tiny pretend Mac. It lets the tests and `prontus bench` run the real engine anywhere, touching nothing."""

from __future__ import annotations

import time
from collections.abc import Callable

from prontus.backends.base import ActionFailed
from prontus.reflex import BROWSERS
from prontus.types import Element, Rect, Snapshot, Step


class SimApp:
    def __init__(self, name: str, controls: list[tuple], title: str = ""):
        self.name, self.title = name, title or name
        self.controls = controls  # (role, label) or (role, label, {"secure": True, ...})
        self.on: dict[str, Callable[[], None]] = {}
        self.menu: list[tuple[str, str]] = []


class SimBackend:
    live = False  # nothing loads or plays here, so the engine does not wait to see it happen

    def __init__(self, apps: list[SimApp], delay: float = 0.0):
        self._apps = {a.name: a for a in apps}
        self.front = apps[0]
        self.focus = ""
        self.typed: dict[str, str] = {}
        self.log: list[str] = []
        self.delay = delay
        self.launch_delay = 0.0
        self._pending: tuple[float, SimApp] | None = None
        self.snapshots = self.pictures = 0
        self.interrupted = lambda: False
        self.dialog, self.default = False, ""

    def apps(self) -> list[str]:
        return list(self._apps)

    def _tick(self) -> None:
        if self._pending and time.monotonic() >= self._pending[0]:
            self.front, self._pending = self._pending[1], None
            fields = [c[1] for c in self.front.controls if c[0] == "field"]
            self.focus = fields[0] if fields else ""

    def _elements(self) -> list[Element]:
        out = []
        for i, control in enumerate(self.front.controls):
            role, label, extra = (*control, {})[:3]
            out.append(Element(i, role, label, Rect(20, 20 + i * 30, 120, 24), self.typed.get(label, ""),
                               focused=label == self.focus, handle=(self.front.name, label), **extra))
        return out

    def snapshot(self) -> Snapshot:
        self._tick()
        self.snapshots += 1
        if self.delay:
            time.sleep(self.delay)
        return Snapshot(self.front.name, self.front.title, self._elements(), (1440, 900),
                        dialog=self.dialog, default=self.default)

    def glance(self) -> Snapshot:
        self._tick()
        return Snapshot(self.front.name, self.front.title, [e for e in self._elements() if e.focused], (1440, 900),
                        dialog=self.dialog, default=self.default)

    def menu(self) -> list[Element]:
        return [Element(i, role, label, handle=("menu", label)) for i, (role, label) in enumerate(self.front.menu)]

    def refresh(self, element: Element) -> Element | None:
        if element.handle and element.handle[0] == "menu":
            return element
        return next((e for e in self._elements() if e.handle == element.handle), None)

    def perform(self, step: Step, element: Element | None) -> None:
        self._tick()
        match step.kind:
            case "open":
                if step.text not in self._apps:
                    raise ActionFailed(f"There is no app called {step.text}")
                self._pending = (time.monotonic() + self.launch_delay, self._apps[step.text])
                self.log.append(f"open {step.text}")
            case "type":
                self.typed[self.focus] = self.typed.get(self.focus, "") + step.text
                self.log.append(f"type {step.text}")
            case "file":
                self.log.append(f"file {step.label}")
            case "remind" | "event":
                self.log.append(f"{step.kind} {step.text} {step.keys}".strip())
            case "press" | "scroll" | "url" | "system":
                fields = [c[1] for c in self.front.controls if c[0] == "field"]
                if step.keys == "tab" and self.focus in fields:
                    self.focus = fields[(fields.index(self.focus) + 1) % len(fields)]
                if step.keys in {"cmd+f", "cmd+k"} and "Search" in fields:
                    self.focus = "Search"  # the search box or quick switcher opens with the cursor in it
                same = step.kind == "url" and step.keys == "same_tab" and self.front.name.lower() in BROWSERS
                if step.kind == "url" and not same and "Safari" in self._apps:
                    self.front = self._apps["Safari"]
                if same:
                    self.log.append(f"url same_tab {step.text}")
                elif step.kind == "url":
                    self.log.append(f"url {step.text}")
                else:
                    self.log.append(f"{step.kind} {step.keys or step.text or step.direction}")
            case "draw":
                self.log.append(f"draw {step.keys} {step.label}".strip())
            case "sketch":
                self.log.append(f"sketch {step.label}")
            case "drag":
                self.log.append(f"drag {step.label or f'{step.x:.0f},{step.y:.0f}'}")
            case "click" | "double_click" | "right_click" | "point":
                label = element.label if element else f"{step.x:.0f},{step.y:.0f}"
                self.log.append(f"{step.kind} {label}")
                if element and element.role == "field" and step.kind == "click":
                    self.focus = element.label
                if step.kind != "point" and label in self.front.on:
                    self.front.on[label]()

    def screenshot(self, max_width: int = 1280) -> tuple[bytes, float, tuple[float, float]]:
        self.pictures += 1
        return b"\xff\xd8sim\xff\xd9", 1440 / max_width, (0.0, 0.0)
