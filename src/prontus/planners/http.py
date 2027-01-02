# ruff: noqa: E501
"""Planners reached over HTTP, using only the standard library so start-up stays fast."""

from __future__ import annotations

import base64
import contextlib
import http.client
import json
import os
import re
import socket
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from urllib.parse import urlsplit

from prontus import models, turn
from prontus.planners.base import SCHEMA, SYSTEM, Ask, End, PlannerError, StepStream, render
from prontus.power import tight
from prontus.types import Step

_DESIGNS = re.compile(r"\b(?:draw|sketch|design|poster|logo|banner|layout|mock ?up|wireframe|diagram|flow ?chart|bana\w*)\b", re.I)
_RETRY_ERRORS = (http.client.RemoteDisconnected, http.client.BadStatusLine, ConnectionResetError, BrokenPipeError)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a local server must not be able to bounce screen text elsewhere
        return None


# "pro plan kitne ka hai" asks too, with the question word in the middle.
_ASKS_HINGLISH = re.compile(r"\b(?:kitn[aei]|kab|kya|kahan|kaun\w*)\b.*\b(?:hai|hain|tha|the|thi)\b|(?:कितन|कब|क्या|कहाँ|कौन).*(?:है|हैं|था|थी)", re.I)
_ANSWER_IT = ("\nThis is a question. If what is listed above already answers it, give no steps and do not click anything: "
              'put the answer in "say", status "done".')


class _Http:
    name = "http"
    about = ""  # what is on this Mac; part of the fixed prompt, so it is only read once

    def __init__(self, model: str, base: str):
        self.model, self.base = model, base.rstrip("/")
        at = urlsplit(self.base)
        self._scheme, self._host = at.scheme, at.hostname or ""
        self._port = at.port or (443 if at.scheme == "https" else 80)
        self._base_path = at.path.rstrip("/")
        # No proxy for local servers: loopback traffic has to stay on this machine.
        local = models.is_loopback(self.base)
        handlers = [_NoRedirect()] + ([urllib.request.ProxyHandler({})] if local else [])
        has_proxy = not local and any(os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"))
        self._use_pool = self._scheme in {"http", "https"} and bool(self._host) and not has_proxy
        self.patience = 90 if local else 20  # seconds without a word
        self._lock = threading.Lock()
        self._pool: list[http.client.HTTPConnection] = []
        self._active: set[http.client.HTTPConnection] = set()
        self._reading: set = set()  # answers that are coming in (urllib fallback path)
        self._open = urllib.request.build_opener(*handlers).open

    def _headers(self) -> dict[str, str]:
        return {"content-type": "application/json"}

    def _acquire(self, timeout: float) -> tuple[http.client.HTTPConnection, bool]:
        with self._lock:
            if self._pool:
                conn = self._pool.pop()
                conn.timeout = timeout
                if conn.sock is not None:
                    with contextlib.suppress(OSError):
                        conn.sock.settimeout(timeout)
                self._active.add(conn)
                return conn, True
        cls = http.client.HTTPSConnection if self._scheme == "https" else http.client.HTTPConnection
        conn = cls(self._host, self._port, timeout=timeout)
        with self._lock:
            self._active.add(conn)
        return conn, False

    def _release(self, conn: http.client.HTTPConnection, reusable: bool) -> None:
        with self._lock:
            self._active.discard(conn)
            keep = reusable and len(self._pool) < 4 and conn.sock is not None
            if keep:
                self._pool.append(conn)
        if not keep:
            with contextlib.suppress(OSError, http.client.HTTPException):
                conn.close()

    def _lines_pooled(self, path: str, body: dict, timeout: float) -> Iterator[str]:
        payload = json.dumps(body).encode()
        headers = {**self._headers(), "connection": "keep-alive"}
        full_path = f"{self._base_path}{path}" or "/"
        for attempt in range(2):
            conn, reused = self._acquire(timeout)
            reusable = False
            yielded = False
            res = None
            try:
                conn.request("POST", full_path, body=payload, headers=headers)
                res = conn.getresponse()
                if 300 <= res.status < 400:
                    detail = res.read(500).decode("utf-8", "replace")
                    raise PlannerError(self._explain(res.status, detail))
                if res.status >= 400:
                    detail = res.read(500).decode("utf-8", "replace")
                    raise PlannerError(self._explain(res.status, detail))
                while raw := res.readline():
                    if line := raw.decode("utf-8", "replace").strip():
                        yielded = True
                        yield line
                reusable = not res.will_close and (res.getheader("connection") or "").lower() != "close"
                return
            except PlannerError:
                raise
            except _RETRY_ERRORS as e:
                if reused and not yielded and attempt == 0:
                    continue
                raise PlannerError(f"No answer from {self.base}. Is it running?") from e
            except (TimeoutError, OSError, http.client.HTTPException, ValueError, AttributeError) as e:
                raise PlannerError(f"No answer from {self.base}. Is it running?") from e
            finally:
                if res is not None:
                    with contextlib.suppress(OSError, http.client.HTTPException):
                        res.close()
                self._release(conn, reusable)

    def _lines(self, path: str, body: dict, timeout: float = 0) -> Iterator[str]:
        wait = timeout or self.patience
        if self._use_pool:
            yield from self._lines_pooled(path, body, wait)
            return
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), self._headers())  # noqa: S310
        try:
            with self._open(req, timeout=wait) as res:
                with self._lock:
                    self._reading.add(res)
                try:
                    for raw in res:
                        if line := raw.decode("utf-8", "replace").strip():
                            yield line
                finally:
                    with self._lock:
                        self._reading.discard(res)
        except urllib.error.HTTPError as e:
            detail = e.read(500).decode("utf-8", "replace")
            raise PlannerError(self._explain(e.code, detail)) from e
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException, ValueError, AttributeError) as e:
            raise PlannerError(f"No answer from {self.base}. Is it running?") from e

    def _explain(self, code: int, detail: str) -> str:
        return f"{self.name} answered with error {code}: {detail[:200]}"

    def _deltas(self, ask: Ask) -> Iterator[str]:
        raise NotImplementedError

    def plan(self, ask: Ask) -> Iterator[Step | End]:
        stream = StepStream(ask)
        for text in self._deltas(ask):
            yield from stream.feed(text)
        yield stream.end()

    def cancel(self) -> None:
        """Hang up. Closing the socket wakes whoever is waiting for the next line."""
        with self._lock:
            conns = list(self._active)
            resps = list(self._reading)
        for conn in conns:
            sock = conn.sock
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
        for res in resps:
            try:
                sock = getattr(getattr(res.fp, "raw", None), "_sock", None)
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def warm(self) -> None: ...

    def close(self) -> None:
        with self._lock:
            pooled, self._pool = self._pool, []
        for conn in pooled:
            with contextlib.suppress(OSError, http.client.HTTPException):
                conn.close()


class Ollama(_Http):
    name = "Ollama"
    _blind: set[str] = set(models.BLIND_LOCAL)  # models that turned out not to take pictures

    @property
    def sees(self) -> bool:
        return self.model not in self._blind and not self.model.startswith(models.BLIND_PREFIXES)

    def _body(self, ask: Ask) -> dict:
        big = bool(ask.page or _DESIGNS.search(ask.request) or len(ask.goal) > 6)
        ctx = 8192 if big else 4096
        predict = 1800 if _DESIGNS.search(ask.request) else (900 if big else 450)
        content = render(ask, 60)  # reading the prompt is the slow part on a laptop
        if turn.asks(ask.request) or _ASKS_HINGLISH.search(ask.request):
            content += _ANSWER_IT  # a small model clicks the row that holds the answer, sees nothing change, and clicks it again
        user: dict = {"role": "user", "content": content}
        if ask.image:
            user["images"] = [base64.b64encode(ask.image).decode()]
        return {"model": self.model, "stream": True, "think": False, "keep_alive": "2m" if tight() else "30m", "format": SCHEMA,
                "options": {"temperature": 0, "num_ctx": ctx, "num_predict": predict},
                "messages": [{"role": "system", "content": SYSTEM + self.about}, user]}

    def _deltas(self, ask: Ask) -> Iterator[str]:
        for line in self._lines("/api/chat", self._body(ask)):
            data = json.loads(line)
            if data.get("error"):
                raise PlannerError(f"Ollama: {data['error']}")
            if content := (data.get("message") or {}).get("content"):
                yield content

    def _explain(self, code: int, detail: str) -> str:
        if code == 404:
            return f"The model {self.model} is not downloaded yet. Run: ollama pull {self.model}"
        if "does not support" in detail and ("image" in detail or "input" in detail):
            self._blind.add(self.model)
            return "I would need to see this window, and the model on this Mac cannot look at pictures"
        return super()._explain(code, detail)

    def warm(self) -> None:
        """Load the model and cache the system prompt, so the first real request does not pay for either."""
        body = {"model": self.model, "stream": False, "think": False, "keep_alive": "2m" if tight() else "30m",
                "options": {"num_ctx": 4096, "num_predict": 1}, "messages": [{"role": "system", "content": SYSTEM + self.about}]}
        for _ in self._lines("/api/chat", body):
            pass


class OpenAICompatible(_Http):
    name = "The model server"
    _key: str | None = None
    _no_effort = False  # OpenAI's larger models cannot be told not to think first
    _loose = False  # some servers cannot hold a model to a form as large as ours, so they are only told to answer in JSON

    @property
    def sees(self) -> bool:
        return "gpt-oss" not in self.model

    def _explain(self, code: int, detail: str) -> str:
        if code == 429 and urlsplit(self.base).hostname == "api.openai.com":
            return "OpenAI says the limit or credit on your account is used up. Check billing at platform.openai.com"
        if code == 429:
            return "The free limit is used up for now. Wait a little, or switch back with: prontus use local"
        if code in {401, 403}:
            return "The key was refused. Set it again with: prontus use, and the service's name"
        return super()._explain(code, detail)

    def _headers(self) -> dict[str, str]:
        from prontus.models import read_key, service_for

        # A key only ever goes to the service it belongs to.
        service = service_for(self.base)
        if service and self._key is None:
            self._key = read_key(service.name)
            if not self._key:
                raise PlannerError(f"There is no key for {service.name} yet. In Terminal, run: prontus use {service.name}")
        key = self._key or (None if service else os.environ.get("PRONTUS_API_KEY"))
        return super()._headers() | ({"authorization": f"Bearer {key}"} if key else {})

    def _deltas(self, ask: Ask) -> Iterator[str]:
        self._loose = self._loose or "googleapis" in self.base
        try:
            yield from self._written(ask)
        except PlannerError as e:
            if "error 400" not in str(e):
                raise
            if not self._no_effort and "reasoning_effort" in str(e):
                self._no_effort = True
            elif not self._loose and re.search(r"schema|response_format|constraint", str(e), re.I):
                self._loose = True
            else:
                raise
            yield from self._written(ask)

    def _written(self, ask: Ask) -> Iterator[str]:
        content: object = render(ask, 150)
        if ask.image:
            url = "data:image/jpeg;base64," + base64.b64encode(ask.image).decode()
            content = [{"type": "text", "text": content}, {"type": "image_url", "image_url": {"url": url}}]
        form: dict = {"type": "json_object"}
        if not self._loose:
            form = {"type": "json_schema", "json_schema": {"name": "plan", "schema": SCHEMA}}
        body = {"model": self.model, "stream": True, "temperature": 0, "max_tokens": 9000 if _DESIGNS.search(ask.request) else 4000,
                "response_format": form,
                "messages": [{"role": "system", "content": SYSTEM + self.about}, {"role": "user", "content": content}]}
        if "gpt-oss" in self.model:
            body["reasoning_effort"] = "low"  # these think before they answer, and here speed matters more
        if urlsplit(self.base).hostname == "api.openai.com":  # it refuses the two older settings that others still take
            body["max_completion_tokens"] = body.pop("max_tokens")
            del body["temperature"]
            if not self._no_effort:
                body["reasoning_effort"] = "none"
        for line in self._lines("/chat/completions", body):
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            choices = json.loads(line[5:]).get("choices") or [{}]
            if content := (choices[0].get("delta") or {}).get("content"):
                yield content


class Anthropic(_Http):
    name = "The Claude API"
    sees = True

    def _headers(self) -> dict[str, str]:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise PlannerError("Set ANTHROPIC_API_KEY to use the Claude API planner.")
        return super()._headers() | {"x-api-key": key, "anthropic-version": "2023-06-01"}

    def _deltas(self, ask: Ask) -> Iterator[str]:
        content: list[dict] = [{"type": "text", "text": render(ask)}]
        if ask.image:
            content.insert(0, image_block(ask.image))
        body = {"model": self.model, "max_tokens": 9000 if _DESIGNS.search(ask.request) else 4000, "stream": True,
                "system": [{"type": "text", "text": SYSTEM + self.about, "cache_control": {"type": "ephemeral"}}],
                "messages": [{"role": "user", "content": content}]}
        for line in self._lines("/v1/messages", body):
            if line.startswith("data:"):
                data = json.loads(line[5:])
                if data.get("type") == "error":
                    raise PlannerError(f"The Claude API: {data['error'].get('message', 'unknown error')}")
                if text := (data.get("delta") or {}).get("text"):
                    yield text


def image_block(jpeg: bytes) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(jpeg).decode()}}
