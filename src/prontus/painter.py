# ruff: noqa: E501
"""Draws a picture the way a person does: a careful first version, a look at it, and a better second one.

A quick model that writes a drawing without ever seeing it puts circles on circles. So the strong model gets a proper brief, the result is
rendered on this Mac with its gradients and shadows, and the model sees it before anybody else does. Only then does it go into the app."""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.request
from collections.abc import Callable

from prontus import artist

BRIEF = """You are an outstanding illustrator who works in SVG. You get a request and answer with one complete SVG document and nothing else.
Quality is everything. Take your time over proportions, silhouette and pose before the details.
- viewBox "0 0 1000 1000" unless the subject is clearly wide or tall. The subject fills about 80 percent and nothing is cut off.
- Build it from smooth closed bezier paths with a believable shape. Do not stack plain circles and rectangles where the real thing has contours.
- 40 to 110 elements in groups, from back to front. Parts that belong together touch or overlap properly. Nothing floats, pokes through or is mirrored by mistake.
- Light from the upper left: linear and radial gradients in defs for every larger form, a darker shade on the far side, a few crisp highlights, a soft ground shadow (radial gradient to transparent).
- A limited, rich palette that suits the subject, true to its natural colours unless they ask otherwise. Outlines, if any, of one consistent weight, in a dark tone of the fill, not pure black.
- Eyes, hands, wheels, letters and other things people look at first get the most care. Eyes look the same way and have a highlight.
- A simple, quiet background that supports the subject, covering the whole page.
- Asked for a known character, brand or logo: draw an original one of the same kind of your own invention instead, with none of its features, names or lettering. Keep the kind (a robot cat stays a robot cat), and make the first thing\n  inside <svg> this comment: <!-- instead: WHAT YOU DREW, in a few words -->
- Only: g, path, circle, ellipse, rect, line, polyline, polygon, text, defs, linearGradient, radialGradient, stop, clipPath. No filters, images, links, style sheets or scripts. Every number with one decimal at most.
Answer with the SVG only, starting with <svg."""
LOOK = """This is how your drawing looks now. The request was: {request}
Look at it as a strict art director. Is it recognisable at once? Check silhouette, proportions, anatomy, face, joints, overlaps, gaps, things that float or stick out, flat areas, colours, composition.
Then draw it again, clearly better: keep what works, redo what does not. Answer with the complete new SVG only. If it is truly excellent already, answer with the single word GOOD."""
AGAIN = 50.0  # a first version that took longer than this goes in as it is: nobody waits three minutes for a cat
GEMINI = ("gemini-3.6-flash", "gemini-3.5-flash-lite")


_TAG = re.compile(r"""<(/?)([A-Za-z][\w:]*)((?:"[^"]*"|'[^']*'|[^<>"'])*?)(/?)>""")
_SHAPES = {"path", "circle", "ellipse", "rect", "line", "polyline", "polygon", "text"}


def so_far(text: str) -> tuple[str, int] | None:
    """What can be shown of a drawing that is still being written, and how many shapes are in it."""
    start = text.find("<svg")
    if start < 0:
        return None
    nest: list[tuple[str, int]] = []
    end, shapes, inside = start, 0, 0  # inside a gradient or a clip nothing is drawn yet
    for m in _TAG.finditer(text, start):
        name = m[2]
        if m[1]:
            if not nest or nest[-1][0] != name:
                return None
            nest.pop()
            inside -= name in {"defs", "clipPath"}
        else:
            shapes += name in _SHAPES and not inside
            if not m[4]:
                nest.append((name, m.start()))
                inside += name in {"defs", "clipPath"}
        end = m.end()
    if not shapes:
        return None
    while nest and nest[-1][0] not in {"svg", "g"}:
        name, end = nest.pop()  # a word or a gradient that is only half there
        shapes -= name in _SHAPES
    return (text[start:end] + "".join(f"</{name}>" for name, _ in reversed(nest)), shapes) if nest else (text[start:end], shapes)


def instead_of(text: str) -> str:
    """What was drawn in place of a character that belongs to someone, as the drawing itself says it."""
    found = re.search(r"<!--\s*instead:\s*([^<>\n]{3,90}?)\s*-->", text, re.I)
    return found[1].strip(" .") if found else ""


def svg_in(text: str) -> str:
    found = re.search(r"<svg\b.*</svg\s*>", text, re.S)
    if not found:
        raise ValueError("there was no drawing in the answer")
    artist.read(found[0])
    return found[0]


class _Cancelled(Exception):
    pass


class Painter:
    """`minds` are asked in turn until one answers: each takes (instructions, content blocks) and returns text."""

    def __init__(self, minds: list[Callable[[str, list[dict], Callable[[str], None]], str]], render: Callable[[str], bytes] | None = None, tell: Callable[[str], None] = lambda text: None):
        self._minds, self._render, self.tell = minds, render or artist.render, tell
        self.show: Callable[[str | None], None] = lambda svg: None  # the drawing so far, each time something was added; None when it is over
        self.by = self.instead = ""
        self._cancels = 0

    def cancel(self) -> None:
        """Stop the picture being drawn now: hang up on whoever draws it and ask nobody else."""
        self._cancels += 1
        for mind in self._minds:
            getattr(getattr(mind, "__self__", None), "cancel", lambda: None)()

    def _follow(self) -> Callable[[str], None]:
        text, seen, told, began = "", 0, False, self._cancels

        def more(piece: str) -> None:
            nonlocal text, seen, told
            if self._cancels != began:
                raise _Cancelled
            text += piece
            if not told and ">" in piece and (own := instead_of(text)):
                told = True  # said while it is being drawn, not only afterwards
                self.tell(f"Drawing my own instead of copying: {own}")
            if ">" in piece and (now := so_far(text)) and now[1] > seen:
                seen = now[1]
                self.show(now[0])

        return more

    def _ask(self, blocks: list[dict], seen: bool = False) -> str:
        why, began = "", self._cancels
        for mind in self._minds:
            if self._cancels != began:
                break
            try:
                text = mind(BRIEF, blocks, self._follow() if seen else lambda piece: None)
                self.by = getattr(mind, "by", "") or self.by
                return text
            except Exception as e:  # used up, offline or not signed in: the next one
                why = str(e)
        raise ValueError(why or "no model for drawing is there")

    def draw(self, request: str, stopped: Callable[[], bool] = lambda: False) -> str:
        self.instead = ""
        self.tell("Drawing it")
        began, cancels = time.monotonic(), self._cancels
        try:
            svg = svg_in(self._ask([{"type": "text", "text": f"Request: {request}"}], seen=True))
        except ValueError:
            if self._cancels != cancels:
                return ""  # stopped: the engine sees that for itself and does nothing with it
            raise
        self.instead = instead_of(svg)
        self.show(svg)
        if stopped() or self._cancels != cancels or time.monotonic() - began > AGAIN:
            return svg
        self.tell("Looking at it and making it better")
        try:
            image = base64.b64encode(self._render(svg)).decode()
            answer = self._ask([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}},
                                {"type": "text", "text": f"Your drawing as SVG:\n{svg[:60000]}"}, {"type": "text", "text": LOOK.format(request=request)}])
            return svg_in(answer)
        except Exception:  # GOOD, or a second version that cannot be read: the first one stands
            return svg


def gemini(key: Callable[[], str | None]) -> Callable[[str, list[dict], Callable[[str], None]], str]:
    def ask(system: str, blocks: list[dict], said: Callable[[str], None] = lambda piece: None) -> str:
        secret = key()
        if not secret:
            raise ValueError("there is no Gemini key")
        parts = [{"text": b["text"]} if b["type"] == "text" else {"inlineData": {"mimeType": b["source"]["media_type"], "data": b["source"]["data"]}} for b in blocks]
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}], "generationConfig": {"maxOutputTokens": 30000}}
        why: Exception | None = None
        for model in GEMINI:
            try:
                req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse", json.dumps(body).encode(),  # noqa: S310  a fixed https address
                                             {"Content-Type": "application/json", "x-goog-api-key": secret})
                with urllib.request.urlopen(req, timeout=120) as res:  # noqa: S310
                    out = []
                    for line in res:
                        if not line.startswith(b"data:"):
                            continue
                        for part in (((json.loads(line[5:]).get("candidates") or [{}])[0].get("content") or {}).get("parts") or []):
                            if part.get("text") and not part.get("thought"):
                                out.append(part["text"])
                                said(part["text"])
                    if out:
                        return "".join(out)
                    raise ValueError("an empty answer")
            except (OSError, KeyError, IndexError, ValueError) as e:
                why = e
        raise ValueError(f"Gemini did not answer: {why}")

    ask.by = "Gemini"
    return ask
