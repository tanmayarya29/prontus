"""The pages for the webview. The main window is the very page the Mac shows; only the way messages travel differs."""

from __future__ import annotations

import json
import secrets
from importlib.resources import files

# The page posts to what WKWebView calls it. Here that is handed to pywebview, once pywebview is ready.
_SHIM = """<script nonce="%s">
window.webkit = {messageHandlers: {desk: {postMessage(text) {
  const go = () => window.pywebview.api.desk(text);
  if (window.pywebview && window.pywebview.api && window.pywebview.api.desk) go();
  else addEventListener("pywebviewready", go, {once: true});
}}}};
</script>
"""


# The same for the native Windows app, whose page sits in WebView2.
_NATIVE = """<script nonce="%s">
window.webkit = {messageHandlers: {desk: {postMessage(text) { window.chrome.webview.postMessage(text); }}}};
</script>
"""


# What the shared page calls the computer, said for a PC.
_WORDS = (("your Mac", "your computer"), ("This Mac", "This PC"), ("this Mac", "this PC"), ("Apple Shortcuts, Siri and", "other"),
          ("Shortcuts, Siri and scripts", "scripts"), ("macOS and local", "the system and local"),
          ("Use Apple Mail", "Use Outlook"),
          ("nav{padding:40px 8px 10px", "nav{padding:12px 8px 10px"))  # no Mac window buttons to clear on a PC


def _policy(nonce: str, loose: bool = True) -> str:
    # pywebview builds the functions a page may call with `new Function`, so scripts need 'unsafe-eval' here. Only a
    # script that already has the nonce can reach it, and the pages put nothing on screen except as text.
    evals = " 'unsafe-eval'" if loose else ""
    inline = f"style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'{evals}"
    return f"default-src 'none'; img-src data:; {inline}; form-action 'none'; base-uri 'none'"


def window_page(name: str, logo: object, webview2: bool = False) -> str:
    own, nonce = files("prontus"), secrets.token_urlsafe(16)
    html = (
        own.joinpath("window.html")
        .read_text(encoding="utf-8")
        .replace("{{policy}}", _policy(nonce, loose=not webview2))
        .replace("{{nonce}}", nonce)
        .replace("{{logo}}", json.dumps(logo))
        .replace("{{name}}", name)
        .replace("{{glass}}", "false")
    )
    for mac, pc in _WORDS:
        html = html.replace(mac, pc)
    return html.replace("<script", (_NATIVE if webview2 else _SHIM) % nonce + "<script", 1)


def bar_page(name: str) -> str:
    nonce = secrets.token_urlsafe(16)
    html = files("prontus").joinpath("pc/bar.html").read_text(encoding="utf-8")
    safe = name.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    return html.replace("{{policy}}", _policy(nonce)).replace("{{nonce}}", nonce).replace("{{name}}", safe)


def as_script(data: dict) -> str:
    """As text inside a JSON string, so nothing in it can ever run as code."""
    text = (
        json.dumps(json.dumps(data, ensure_ascii=False))
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
        .replace("<", "\\u003c")
    )
    return f"window.fromApp && window.fromApp({text})"
