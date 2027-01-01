"""The main window: one local page in a native window. There is no server and no network: the page can only send messages to
Desk, cannot load anything from outside, and cannot be moved to another address."""

from __future__ import annotations

import json
import secrets
import threading
from importlib.resources import files

import objc
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSApplicationActivationPolicyRegular,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSMakeSize,
    NSVisualEffectView,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskFullSizeContentView,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject
from PyObjCTools import AppHelper
from WebKit import WKWebView, WKWebViewConfiguration

from prontus import look
from prontus.desk import Desk
from prontus.shapes import for_window


def page(name: str, glass: bool = True) -> str:
    """The page with the logo inside it, and a policy that forbids everything it does not need."""
    own, nonce = files("prontus"), secrets.token_urlsafe(16)
    policy = f"default-src 'none'; img-src data:; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; form-action 'none'; base-uri 'none'"
    return (own.joinpath("window.html").read_text(encoding="utf-8").replace("{{policy}}", policy).replace("{{nonce}}", nonce)
            .replace("{{logo}}", json.dumps(for_window())).replace("{{name}}", name).replace("{{glass}}", "true" if glass else "false"))


class Bridge(NSObject):
    """No navigation callback here: Python cannot answer the block it hands over, and the attempt ends the whole app. The page has
    no links or forms that lead anywhere, and its policy blocks every address, so there is nowhere for it to go."""

    def initWithWindow_(self, window):
        self = objc.super(Bridge, self).init()
        if self is not None:
            self.window = window
        return self

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        try:
            self.window.received(str(message.body()))
        except Exception as e:  # an error in here would end the app
            print(f"Window: {type(e).__name__}: {e}")

    def windowWillClose_(self, note):
        self.window.closed()

    def windowDidResize_(self, note):
        self.window.fit()


class Window:
    def __init__(self, desk: Desk, name: str):
        self._desk, self._ready, self._page = desk, False, ""
        desk.tell = self.tell
        self._bridge = Bridge.alloc().initWithWindow_(self)
        settings = WKWebViewConfiguration.alloc().init()
        settings.userContentController().addScriptMessageHandler_name_(self._bridge, "desk")
        style = (NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable |
                 NSWindowStyleMaskFullSizeContentView)
        self._win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 840, 600), style, NSBackingStoreBuffered, False)
        self._win.setReleasedWhenClosed_(False)
        self._win.setTitle_(name)
        self._win.setTitleVisibility_(1)
        self._win.setTitlebarAppearsTransparent_(True)
        self._win.setMinSize_(NSMakeSize(640, 460))
        # The page is see-through, and behind it is the same blurred glass as in Apple's own apps.
        glass = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, 840, 600))
        glass.setMaterial_(7)  # sidebar
        glass.setBlendingMode_(0)  # what is behind the window
        glass.setAutoresizingMask_(18)
        self._win.setContentView_(glass)
        self._glass = glass
        self._web = WKWebView.alloc().initWithFrame_configuration_(glass.bounds(), settings)
        self._web.setAutoresizingMask_(18)
        self._web.setValue_forKey_(False, "drawsBackground")
        glass.addSubview_(self._web)
        # Only now: restoring the saved frame resizes the window at once, and fit() needs the page to be there.
        self._win.setDelegate_(self._bridge)
        self._win.setFrameAutosaveName_("main")
        self._win.center()
        self.fit()
        self._web.loadHTMLString_baseURL_(page(name), None)

    def fit(self) -> None:
        self._web.setFrame_(self._glass.bounds())

    def show(self, page_name: str = "") -> None:
        app = NSApplication.sharedApplication()
        app.setActivationPolicy_(NSApplicationActivationPolicyRegular)  # in the Dock and in Cmd-Tab, but only while it is open
        app.setApplicationIconImage_(look.image("icon.png", 512))
        self.fit()
        self._win.makeKeyAndOrderFront_(None)
        app.activateIgnoringOtherApps_(True)
        self._page = page_name
        if self._ready:
            self.tell({"open": page_name or "home"})

    def closed(self) -> None:
        AppHelper.callLater(0.1, NSApplication.sharedApplication().setActivationPolicy_, NSApplicationActivationPolicyAccessory)

    def step_aside(self) -> None:
        """Out of the way, so that the app underneath is in front again and the request runs there."""
        self._win.orderOut_(None)
        self.closed()

    def received(self, body: str) -> None:
        """A message from the page. Answered from another thread, because some answers take a while."""
        try:
            message = json.loads(body)
            number, do, args = int(message["id"]), str(message["do"]), message.get("args") or {}
        except (ValueError, KeyError, TypeError):
            return
        if do == "ready":
            self._ready = True
            if self._page:
                self.tell({"open": self._page})
            return

        def go() -> None:
            self._send({"reply": number, "data": self._desk.call(do, args if isinstance(args, dict) else {})})

        threading.Thread(target=go, daemon=True, name=f"desk-{do}").start()

    def tell(self, event: dict) -> None:
        if self._ready:
            self._send(event)

    def _send(self, data: dict) -> None:
        # As text inside a JSON string, so nothing in it can ever run as code.
        text = json.dumps(json.dumps(data, ensure_ascii=False)).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("<", "\\u003c")
        AppHelper.callAfter(self._web.evaluateJavaScript_completionHandler_, f"window.fromApp({text})", None)
