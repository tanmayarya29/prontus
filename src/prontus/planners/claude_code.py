"""Plan with the owner's own Claude Code, signed in with their own Claude plan.

This starts the unmodified `claude` program and talks to it over stdin and stdout. It never reads, stores or
forwards a sign-in token. That makes it fine for running on your own Mac. It is not a way to offer Claude sign-in
inside a product: for that, Anthropic requires API keys (planner = "anthropic").
https://code.claude.com/docs/en/legal-and-compliance
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator

from prontus.planners.base import SYSTEM, Ask, End, PlannerError, StepStream, render
from prontus.planners.http import image_block
from prontus.types import Step

TIMEOUT = 60.0


def _find() -> str | None:
    """An app opened from Finder does not get the terminal's PATH, so look in the usual places too."""
    usual = [os.path.expanduser("~/.local/bin"), os.path.expanduser("~/.claude/local"), "/opt/homebrew/bin", "/usr/local/bin"]
    # On Windows only the real program: a .cmd shim hands its arguments to cmd.exe, which would read the prompt as commands.
    name = "claude.exe" if sys.platform == "win32" else "claude"
    return shutil.which(name, path=os.pathsep.join([os.environ.get("PATH", ""), *usual]))


class ClaudeCode:
    name = "Claude Code"
    sees = True

    about = ""

    def __init__(self, model: str = "haiku", binary: str | None = None):
        self.model = model or "haiku"
        self._binary = binary or _find()
        self._spare: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._talking: set[subprocess.Popen] = set()
        self._closed = False

    def _spawn(self) -> subprocess.Popen:
        if not self._binary:
            raise PlannerError("Claude Code is not installed. See https://code.claude.com/docs, then run: claude")
        # Without this, an API key in the shell would quietly be billed instead of the owner's plan.
        env = {k: v for k, v in os.environ.items() if k not in {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE"}}
        cmd = [self._binary, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--model", self.model, "--effort", "low", "--system-prompt", SYSTEM + self.about,
               "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
        try:
            return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    env=env, cwd=tempfile.gettempdir(), text=True, encoding="utf-8", bufsize=1)
        except OSError as e:
            raise PlannerError(f"Claude Code could not start: {e}") from e

    def warm(self) -> None:
        """Keep one process started and waiting, so a request does not pay for start-up."""
        with self._lock:
            if not self._closed and (self._spare is None or self._spare.poll() is not None):
                self._spare = self._spawn()

    def _take(self) -> subprocess.Popen:
        with self._lock:
            proc, self._spare = self._spare, None
        return proc if proc and proc.poll() is None else self._spawn()

    def plan(self, ask: Ask) -> Iterator[Step | End]:
        content: list[dict] = [{"type": "text", "text": render(ask, 200)}]
        if ask.image:
            content.insert(0, image_block(ask.image))
        proc = self._take()
        self._talking.add(proc)
        try:
            yield from self._talk(proc, content, ask)
        finally:
            self._talking.discard(proc)
            # One process per question keeps old screens out of the context, which keeps it fast and cheap.
            _stop(proc)
            if not self._closed:
                threading.Thread(target=self._warm_quietly, daemon=True).start()

    def _talk(self, proc: subprocess.Popen, content: list[dict], ask: Ask) -> Iterator[Step | End]:
        lines: queue.Queue[str | None] = queue.Queue()

        def pump() -> None:
            try:
                for line in proc.stdout:
                    lines.put(line)
            except ValueError:
                pass
            lines.put(None)

        threading.Thread(target=pump, daemon=True).start()
        try:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
            proc.stdin.flush()
        except OSError as e:
            raise PlannerError("Claude Code closed unexpectedly. Run `claude` once and check that you are signed in.") from e
        stream, streamed, deadline = StepStream(ask), False, time.monotonic() + TIMEOUT
        while True:
            try:
                line = lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise PlannerError("Claude took longer than a minute, so I stopped waiting.") from None
            if line is None:
                raise PlannerError("Claude Code stopped before it answered. Run `claude` once and check that you are signed in.")
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = event.get("type")
            if kind == "stream_event":
                delta = (event.get("event") or {}).get("delta") or {}
                if delta.get("type") == "text_delta":
                    streamed, deadline = True, time.monotonic() + TIMEOUT  # a long answer that is still arriving is not late
                    yield from stream.feed(delta.get("text") or "")
            elif kind == "result":
                if event.get("is_error"):
                    raise PlannerError(f"Claude Code: {str(event.get('result') or event.get('subtype') or 'error')[:300]}")
                if not streamed:
                    yield from stream.feed(str(event.get("result") or ""))
                yield stream.end()
                return

    def write(self, system: str, blocks: list[dict], said: Callable[[str], None] = lambda piece: None,
              model: str = "sonnet", seconds: float = 150) -> str:
        """One long answer from a stronger model of the same plan, for drawing. Nothing of the planner's rules is in it."""
        if not self._binary:
            raise PlannerError("Claude Code is not installed.")
        env = {k: v for k, v in os.environ.items() if k not in {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE"}}
        cmd = [self._binary, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--model", model, "--effort", "medium", "--system-prompt", system,
               "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=env, cwd=tempfile.gettempdir(), text=True, encoding="utf-8")
        message = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
        self._talking.add(proc)
        late = threading.Event()

        def give_up() -> None:
            late.set()
            proc.kill()

        clock = threading.Timer(seconds, give_up)
        clock.start()
        try:
            proc.stdin.write(message)
            proc.stdin.close()
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "stream_event":
                    if piece := ((event.get("event") or {}).get("delta") or {}).get("text"):
                        said(piece)
                elif event.get("type") == "result":
                    if event.get("is_error"):
                        raise PlannerError(f"Claude Code: {str(event.get('result') or 'error')[:300]}")
                    return str(event.get("result") or "")
        except OSError:
            pass  # it closed; said below
        finally:
            clock.cancel()
            self._talking.discard(proc)
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
        if late.is_set():
            raise PlannerError("Claude took too long over it.")
        raise PlannerError("Claude Code stopped before it answered.")

    write.by = "Claude"

    def _warm_quietly(self) -> None:
        try:
            self.warm()
        except PlannerError:
            pass

    def cancel(self) -> None:
        for proc in list(self._talking):
            proc.kill()  # whoever reads from it sees the end

    def close(self) -> None:
        self._closed = True
        self.cancel()
        with self._lock:
            proc, self._spare = self._spare, None
        if proc:
            _stop(proc)


def _stop(proc: subprocess.Popen) -> None:
    for pipe in (proc.stdin,):
        try:
            pipe.close()
        except OSError:
            pass
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
