"""The bar and the main window on Windows and Linux, drawn by the system's own web view through pywebview."""

from __future__ import annotations

import json
import sys
import threading

import webview

from prontus.pc import OWN, desk, pages
from prontus.pc.runner import Runner
from prontus.shapes import for_window

BAR_WIDTH, BAR_LOW, BAR_TALL = 560, 84, 340


class _Api:
    """What a page may call. pywebview shows every public method to the page, so there are only these two."""

    def __init__(self, ui: UI) -> None:
        self._ui = ui

    def bar(self, act: str, text: str = "") -> None:
        runner = self._ui.runner
        act = str(act)
        if act == "ask":
            runner.ask(str(text))
        elif act == "mic":
            runner.toggle_mic()
        elif act == "stop":
            runner.stop()
        elif act == "win":
            self._ui.open_window()
        elif act == "hide":
            self._ui.hide()

    def desk(self, body: str) -> None:
        try:
            message = json.loads(body)
            number, do, args = int(message["id"]), str(message["do"]), message.get("args") or {}
        except (ValueError, KeyError, TypeError):
            return
        if do == "ready":
            self._ui.window_ready()
            return
        data = self._ui.desk.call(do, args if isinstance(args, dict) else {})
        self._ui.send_window({"reply": number, "data": data})


class UI:
    def __init__(self, runner: Runner, name: str) -> None:
        self.runner, self.name = runner, name
        desk.setup()
        self.desk = desk.PcDesk(runner, tell=lambda event: self.send_window(event))
        self._api = _Api(self)
        self._window = None
        self._ready = False
        self.shown = True
        screen = webview.screens[0]
        x, y = max(0, (screen.width - BAR_WIDTH) // 2), max(0, screen.height - BAR_TALL - 90)
        # A see-through window is only dependable with WebView2, so elsewhere the card fills it.
        self._bar = webview.create_window(
            name + OWN,
            html=pages.bar_page(name),
            js_api=self._api,
            width=BAR_WIDTH,
            height=BAR_LOW,
            x=x,
            y=y,
            min_size=(360, BAR_LOW),
            frameless=True,
            on_top=True,
            easy_drag=False,
            transparent=sys.platform == "win32",
            background_color="#1e1e21",
        )
        runner.show, runner.open_window = self.send_bar, self.open_window
        runner.raise_bar, runner.hide_bar, runner.window_tell = self.raise_bar, self.hide, self.send_window

    def send_bar(self, event: dict) -> None:
        tall = bool(event.get("reply") or event.get("card"))
        if "reply" in event:
            self._bar.resize(BAR_WIDTH, BAR_TALL if tall else BAR_LOW)
            if tall:
                self.raise_bar(focus=False)  # the answer is worth seeing
        self._bar.run_js(pages.as_script(event))

    def raise_bar(self, focus: bool = True) -> None:
        self.shown = True
        self._bar.show()
        if focus:
            self._bar.run_js(pages.as_script({"focus": True}))

    def hide(self) -> None:
        self.shown = False
        self._bar.hide()

    def toggle(self) -> None:
        self.hide() if self.shown else self.raise_bar()

    def open_window(self, page: str = "") -> None:
        if self._window is None:
            self._ready = False
            self._window = webview.create_window(
                self.name + OWN,
                html=pages.window_page(self.name, for_window()),
                js_api=self._api,
                width=940,
                height=660,
                min_size=(720, 520),
            )
            self._window.events.closed += self._closed
        else:
            self._window.show()

    def _closed(self) -> None:
        self._window, self._ready = None, False

    def window_ready(self) -> None:
        self._ready = True

    def send_window(self, event: dict) -> None:
        if self._window is not None and self._ready:
            self._window.run_js(pages.as_script(event))

    def run(self, started=lambda: None) -> None:
        threading.Thread(target=started, daemon=True).start()
        webview.start(gui=None if sys.platform == "win32" else "qt", private_mode=True)
