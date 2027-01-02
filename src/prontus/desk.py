"""Everything the main window can show or change, as plain data in and out. It knows nothing about windows, so it can be tested
anywhere. `bar` is the running app: it needs `engine`, `cfg`, `ask`, `stop` and `apply`."""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from prontus import __version__, config, models, voice
from prontus.personal import Me

SWITCHES = {"few_questions", "speak", "terminal", "allow_scripts", "confirm_all", "pause_on_mouse", "careful", "own_voice", "history", "watch", "live_always"}
CHOICES = {"pace": {"fast", "normal", "slow"}, "tray": {"auto", "mini", "wide"}, "language": {"english", "hindi", "both"}, "live_view": {"window", "screen"}, "online_ear": {"ask", "on", "off"}}
LIVE_CHOICES = {"live_provider": {"auto", "gemini", "ollama"}}
LIVE_TEXT = {"live_ollama_model"}
PANES = {"access": "Privacy_Accessibility", "screen": "Privacy_ScreenCapture", "mic": "Privacy_Microphone", "calendar": "Privacy_Calendars",
         "automation": "Privacy_Automation"}
TRY = ["open Notes and type hello", "volume kam karo", "take a screenshot", "aaj ka plan kya hai", "set a timer for 10 minutes", "what can you do"]
_KEY = re.compile(r"[\w.\-]{12,300}")
_MODEL_TAG = re.compile(r"[A-Za-z0-9._:/\-]{1,120}")


class Desk:
    def __init__(self, bar: Any, tell: Callable[[dict], None] = lambda event: None):
        self.bar, self.tell = bar, tell
        self._busy: dict[str, dict] = {}  # downloads and tests that are running
        self._found: list[str] = []
        threading.Thread(target=self._look_for_keys, daemon=True).start()
        self._report: dict | None = None

    def call(self, do: str, args: dict) -> dict:
        handler = getattr(self, f"do_{do}", None) if re.fullmatch(r"[a-z_]{2,20}", str(do)) else None
        if handler is None:
            return {"error": "The window asked for something I do not know."}
        try:
            return handler(**{str(k): v for k, v in args.items()}) or {}
        except (ValueError, OSError) as e:
            return {"error": str(e)}
        except TypeError:
            return {"error": "The window sent something I could not read."}

    @property
    def _cfg(self) -> config.Config:
        return self.bar.cfg

    def _change(self, **values: Any) -> None:
        """Check first, then write the file, then apply. A bad value never reaches the file."""
        trial = config.replace(self._cfg, **values)
        trial.check()
        for name, value in values.items():
            config.set_value(name, value)
        self.bar.apply(trial)

    # ---- home

    def _quota(self) -> dict:
        planner = getattr(self.bar.engine, "planner", None)
        fn = getattr(planner, "usage", None)
        if callable(fn):
            return fn()
        return {"used": getattr(planner, "used", ""), "degraded": False, "resting": {}, "models": []}

    def do_state(self) -> dict:
        engine = self.bar.engine
        ready = self._ready()
        quota = self._quota()
        return {"name": engine.name, "version": __version__, "ready": ready, "status": self._status(ready, quota), "try": TRY,
                "often": engine.history.favourites(), "recent": list(reversed(engine.history.rows[-4:])), "model": self._thinker(),
                "busy": self._busy, "owner": engine.me.name, "mac": _this_mac(self._cfg.home), "keys": self._keys(), "quota": quota}

    def _status(self, ready: list[dict], quota: dict | None = None) -> dict:
        missing = [r["title"] for r in ready if r["must"] and not r["ok"]]
        sharing = getattr(self.bar, "sharing", None)
        witness = getattr(self.bar.engine, "witness", None)
        live_on = bool(getattr(sharing, "on", False))
        screen_ok = any(r["id"] == "screen" and r["ok"] for r in ready)
        is_locked = bool(getattr(getattr(self.bar.engine, "backend", None), "locked", lambda: False)())
        witness_open = witness is not None and not getattr(witness, "_over", threading.Event()).is_set() and not is_locked
        lookouts = len(getattr(witness, "lookouts", ()) or ()) if witness is not None else 0
        live_provider = (getattr(sharing, "provider", "") if live_on else "") or getattr(self._cfg, "live_provider", "auto")
        if quota is None:
            quota = self._quota()
        return {"ok": not missing, "missing": missing, "offline": bool(self._cfg.offline), "live": live_on,
                "live_local": bool(getattr(sharing, "local", False)) if live_on else live_provider == "ollama",
                "witness": bool(self._cfg.watch and screen_ok and witness_open and not live_on), "lookouts": lookouts,
                "live_provider": live_provider, "quota_degraded": bool(quota.get("degraded"))}

    def _keys(self) -> list[dict]:
        return [{"keys": k, "does": v, "words": config.WORDS.get(v, v)} for k, v in self._cfg.keys.items()]

    def _thinker(self) -> str:
        main = self._cfg.model_name or {"none": "no model", "claude-code": "Claude"}.get(self._cfg.planner, self._cfg.planner)
        helper = {"claude-code": "Claude"}.get(self._cfg.helper, self._cfg.helper)
        return f"{main} + {helper}" if helper and not self._cfg.offline else main

    def _ready(self) -> list[dict]:
        access, screen = _permissions()
        local, none = self._cfg.planner == "ollama", self._cfg.planner == "none"
        have = models.installed(self._cfg.endpoint) if local else set()
        online = next((s.label for s in models.SERVICES.values() if self._cfg.planner == "openai" and s.base == self._cfg.endpoint), "")
        thinking = not local or bool({self._cfg.model_name, f"{self._cfg.model_name}:latest"} & have)
        return [
            {"id": "access", "ok": access, "title": "Control your Mac", "must": True,
             "why": "Lets it see buttons, click and type. Switch it on in the list macOS shows."},
            {"id": "model", "ok": thinking and not none, "title": "Think", "must": not none,
             "why": "Everyday commands need no model. Choose one for harder requests." if none else
             f"{online} answers online, with your key." if online else
             f"{self._cfg.model_name} answers on this Mac." if thinking else
             "Ollama is not running, or the model is not downloaded." if not have else f"{self._cfg.model_name} is not downloaded yet."},
            {"id": "voice", "ok": voice.installed(self._cfg.home, self._cfg.language), "title": "Listen", "must": False,
             "why": "Talk instead of typing. The speech model runs on this Mac (about 650 MB)."},
            {"id": "mic", "ok": _mic_allowed(), "title": "Hear you", "must": False,
             "why": "The microphone. It is only open while listening is on."},
            {"id": "mine", "ok": (self._cfg.home / "voice.json").exists(), "title": "Know your voice", "must": False,
             "why": "Switch the microphone on, then read eight sentences. Other people and the TV are then ignored."},
            {"id": "screen", "ok": screen, "title": "Look at apps that hide their buttons", "must": False,
             "why": "Only used when an app shows no readable controls. It takes a picture of that window only."},
        ]

    def do_ask(self, text: str) -> dict:
        text = str(text).strip()[:2000]
        if text:
            self.bar.ask_from_window(text)
        return {}

    def do_stop(self) -> dict:
        self.bar.stop()
        return {}

    def do_permission(self, which: str) -> dict:
        if which not in PANES:
            raise ValueError("I do not know that permission.")
        if which == "screen":
            threading.Thread(target=self.bar.permit.ensure, daemon=True, name="permit").start()  # opens the page itself, and puts a stale entry right
            return {}
        if which == "access":
            _permissions(ask=which)
        if which == "mic":
            _ask_mic()  # macOS lists an app only after it has asked once
        _open(f"x-apple.systempreferences:com.apple.preference.security?{PANES[which]}")
        return {}

    # ---- history

    def do_history(self) -> dict:
        return {"rows": list(reversed(self.bar.engine.history.rows))[:200], "on": self.bar.engine.history.on}

    def do_clear_history(self) -> dict:
        self.bar.engine.history.clear()
        return self.do_history()

    def do_rate(self, said: str, good: bool) -> dict:
        return {"message": self.bar.engine.feedback(bool(good), str(said)[:500]), **self.do_history()}

    # ---- what it knows about the owner

    def do_teach(self) -> dict:
        engine = self.bar.engine
        engine.memory.load()
        return {"facts": engine.memory.facts, "taught": [{"say": k, "do": v} for k, v in engine.lessons.taught.items()],
                "fixed": [{"say": k, "do": v} for k, v in reversed(engine.lessons.fixed.items())], "me": asdict(engine.me),
                "learned": [{"say": r, "app": "" if a == "*" else a, "steps": n, "uses": u} for r, a, n, u in
                            (engine.recall.all() if engine.recall else [])][:100]}

    def do_remember(self, fact: str) -> dict:
        return {"message": self.bar.engine.memory.add(str(fact)), **self.do_teach()}

    def do_forget_fact(self, number: int) -> dict:
        self.bar.engine.memory.drop(int(number))
        return self.do_teach()

    def do_add_command(self, say: str, means: str) -> dict:
        return {"message": self.bar.engine.lessons.teach(str(say), str(means)), **self.do_teach()}

    def do_forget_command(self, say: str) -> dict:
        self.bar.engine.lessons.forget(str(say))
        return self.do_teach()

    def do_forget_learned(self, say: str) -> dict:
        if self.bar.engine.recall:
            self.bar.engine.recall.forget(str(say))
        return self.do_teach()

    def do_me(self, **values: str) -> dict:
        me = Me(**{k: str(v)[:2000] for k, v in values.items() if k in Me.__dataclass_fields__})
        me.save(self._cfg.home / "me.json")
        self.bar.engine.me = me
        return {"message": "Saved."}

    # ---- apps

    def do_apps(self) -> dict:
        from prontus import connect
        from prontus.machine import KINDS

        engine = self.bar.engine
        machine = engine.machine
        return {"ai": machine.ai, "browser": machine.browser, "count": len(machine.apps),
                "kinds": [{"kind": k, "apps": names} for k in KINDS if (names := machine.of(k))],
                "connect": [{"name": x.name, "here": bool(x.here()), "on": connect.connected(x.name)} for x in connect.apps()],
                "skills": [{"name": s.name, "about": s.about, "own": not s.builtin, "say": [c.say[0] for c in s.commands]}
                           for s in engine.skills.all if s.commands],
                "problems": engine.skills.problems}

    def do_connect(self, name: str) -> dict:
        from prontus import connect
        from prontus.app import BuildError, command_path

        wanted = next((x for x in connect.apps() if x.name == name and x.here()), None)
        if wanted is None:
            raise ValueError(f"I did not find {name} on this Mac.")
        try:
            return {"message": f"{name}: {wanted.add(command_path())}"}
        except BuildError as e:
            raise ValueError(str(e)) from e

    def do_skills_folder(self) -> dict:
        folder = self._cfg.home / "skills"
        folder.mkdir(parents=True, exist_ok=True)
        _open(str(folder))
        return {}

    # ---- models

    def _look_for_keys(self) -> None:
        if sys.platform == "darwin":
            self._found = models.lying_around()

    def do_models(self) -> dict:
        have, ram, disk = models.installed(self._cfg.endpoint if self._cfg.planner == "ollama" else "http://127.0.0.1:11434"), _ram(), models.free_disk_gb()
        local = [{"tag": m.tag, "gb": m.gb, "note": m.note, "sees": m.sees, "here": m.tag in have, "fit": models.fit(m, ram, disk, m.tag in have),
                  "used": self._cfg.planner == "ollama" and self._cfg.model_name == m.tag} for m in models.LOCAL]
        known = {m.tag for m in models.LOCAL}
        local += [{"tag": t, "gb": None, "note": "you downloaded this one", "sees": None, "here": True, "fit": "fits",
                   "used": self._cfg.planner == "ollama" and self._cfg.model_name == t} for t in sorted(have - known)]
        from prontus.machine import which

        helpers = [{"id": "claude-code", "name": "Claude, with your own plan", "here": bool(which("claude")), "limits": "uses your Claude plan's limits",
                    "privacy": "The text of the front window goes to Anthropic for hard requests.", "key": False}]
        helpers += [{"id": s.name, "name": s.label, "here": True, "limits": s.limits, "privacy": s.privacy, "key": True, "paid": s.paid, "main": self._cfg.planner == "openai" and self._cfg.endpoint == s.base, "page": s.key_page,
                     "trains": s.trains, "saved": bool(models.read_key(s.name)), "found": s.name in self._found, "fast": s.name in self._cfg.fast.split(",")} for s in models.SERVICES.values()]
        left = getattr(self.bar.engine.planner, "resting", dict)()
        for h in helpers:
            if why := next((w for n, w in left.items() if n.lower().split()[0] == h["id"].split("-")[0]), ""):
                h["limits"] = f"{why} right now. {h['limits'][0].upper()}{h['limits'][1:]}"
        live_tag = getattr(self._cfg, "live_ollama_model", "")
        live_provider = getattr(self._cfg, "live_provider", "auto")
        live_models = [
            {**m, "live_used": live_tag == m["tag"], "vision": bool(m["sees"] if m["sees"] is not None else models.can_see(m["tag"]))}
            for m in local
            if (m["sees"] is True) or m["here"]
        ]
        return {"ram": round(ram), "disk": round(disk), "local": local, "live_models": live_models, "running": bool(have), "helpers": helpers,
                "helper": self._cfg.helper if not self._cfg.offline else "", "test": self._report or _last_test(self._cfg.home), "busy": self._busy,
                "live_provider": live_provider, "live_ollama_model": live_tag, "quota": self._quota(),
                "live_options": {"provider": hasattr(self._cfg, "live_provider"), "model": hasattr(self._cfg, "live_ollama_model")}}

    def do_use(self, tag: str) -> dict:
        tag = str(tag)
        if tag not in models.installed():
            raise ValueError(f"{tag} is not downloaded yet.")
        self._change(planner="ollama", model=tag, base_url="")
        self._replan()
        return self.do_models()

    def do_live_use(self, tag: str) -> dict:
        tag = str(tag).strip()
        if not hasattr(self._cfg, "live_ollama_model"):
            raise ValueError("Live Ollama models are not supported in this config.")
        if tag:
            if tag not in models.installed(self._cfg.endpoint if self._cfg.planner == "ollama" else "http://127.0.0.1:11434"):
                raise ValueError(f"{tag} is not downloaded yet.")
            self._change(live_provider="ollama", live_ollama_model=tag)
        else:
            self._change(live_ollama_model="")
        return self.do_models()

    def do_fast(self, name: str, on: bool = True, key: str = "", found: bool = False) -> dict:
        """A free online model that answers first, next to whatever is chosen for hard requests."""
        name = str(name)
        if name not in models.SERVICES or models.SERVICES[name].paid:
            raise ValueError("I do not know that service.")
        if on and found and not models.adopt(name):
            raise ValueError("The key on this Mac could not be read.")
        if on and key and not (_KEY.fullmatch(key.strip()) and models.save_key(name, key.strip())):
            raise ValueError("That does not look like a key. Copy it again from the page.")
        if on and not models.read_key(name):
            raise ValueError("Paste your free key first.")
        rest = [n for n in self._cfg.fast.split(",") if n and n != name]
        self._change(fast=",".join(sorted([*rest, name], key=["groq", "gemini", "openrouter"].index) if on else rest), offline=False if on else self._cfg.offline)
        self._replan()
        return self.do_models()

    def do_own_key(self, name: str, allow: bool = False, key: str = "", found: bool = False) -> dict:
        """Gemini or OpenAI, with the owner's key, as the model for every request that needs one. Nothing to download."""
        name = str(name)
        if name not in {"gemini", "openai"}:
            raise ValueError("Choose Gemini or OpenAI.")
        if not allow:
            raise ValueError("That sends text from your screen to a company, so it needs your yes.")
        if found and not models.adopt(name):
            raise ValueError("The key on this Mac could not be read.")
        if key and not (_KEY.fullmatch(key.strip()) and models.save_key(name, key.strip())):
            raise ValueError("That does not look like a key. Copy it again from the page.")
        if not models.read_key(name):
            raise ValueError("Paste your key first.")
        service = models.SERVICES[name]
        self._change(planner="openai", model=service.model, base_url=service.base, offline=False)
        self._replan()
        return self.do_models()

    def do_helper(self, name: str, allow: bool = False, key: str = "") -> dict:
        name = str(name)
        if name and not allow:
            raise ValueError("That sends text from your screen to a company, so it needs your yes.")
        if name in models.SERVICES:
            if key and not (_KEY.fullmatch(key.strip()) and models.save_key(name, key.strip())):
                raise ValueError("That does not look like a key. Copy it again from the page.")
            if not models.read_key(name):
                raise ValueError("Paste your key first.")
        self._change(helper=name, offline=not name and self._cfg.planner in {"ollama", "none"})
        self._replan()
        return self.do_models()

    def _replan(self) -> None:
        from prontus import planners

        planner = planners.make(self._cfg)
        self.bar.engine.use(planner)
        if planner:
            self._later("warm", lambda say: planner.warm())

    def do_download(self, tag: str) -> dict:
        tag = str(tag)
        if tag not in {m.tag for m in models.LOCAL}:
            raise ValueError("I only download models from this list.")
        self._later(tag, lambda say: models.pull(tag, say))
        return {"busy": self._busy}

    def do_voice(self) -> dict:
        language = self._cfg.language

        def go(say: Callable[[float], None]) -> None:
            voice.install(self._cfg.home, language, lambda done, total: say(done / total if total else 0))

        self._later("voice", go)
        return {"busy": self._busy}

    def do_test(self, full: bool = False) -> dict:
        from prontus import exam

        cases = [c for c in exam.CASES if c.instant or full]

        def go(say: Callable[[float], None]) -> None:
            done = 0

            def one(case, good, row) -> None:
                nonlocal done
                done += 1
                say(done / len(cases))

            report = exam.run(self.bar.engine.planner if full else None, cases, one)
            report.save(self._cfg.home / "test.json")
            self._report = _test_view(asdict(report))

        self._later("test", go)
        return {"busy": self._busy}

    def _later(self, name: str, work: Callable[[Callable[[float], None]], Any]) -> None:
        if name in self._busy and not self._busy[name].get("error"):
            return
        self._busy[name] = {"part": 0.0}

        def say(part: float) -> None:
            part = round(min(max(part, 0.0), 1.0), 3)
            if part - self._busy[name]["part"] >= 0.01 or part == 1:
                self._busy[name]["part"] = part
                self.tell({"busy": name, "part": part})

        def go() -> None:
            try:
                work(say)
                self._busy.pop(name, None)
                self.tell({"busy": name, "part": 1, "done": True})
            except Exception as e:  # shown next to the button that started it
                self._busy[name] = {"part": 0.0, "error": str(e)[:300]}
                self.tell({"busy": name, "error": str(e)[:300]})

        threading.Thread(target=go, daemon=True, name=f"desk-{name}").start()

    # ---- settings

    def do_settings(self) -> dict:
        from prontus import app

        cfg = self._cfg
        values = {k: getattr(cfg, k) for k in sorted({*SWITCHES, *CHOICES})}
        live_provider_on = hasattr(cfg, "live_provider")
        live_model_on = hasattr(cfg, "live_ollama_model")
        if live_provider_on:
            values["live_provider"] = getattr(cfg, "live_provider", "auto")
        if live_model_on:
            values["live_ollama_model"] = getattr(cfg, "live_ollama_model", "")
        local_models = sorted(models.installed(cfg.endpoint if cfg.planner == "ollama" else "http://127.0.0.1:11434")) if live_model_on else []
        ready = self._ready()
        return {"name": cfg.name, "values": values, "login": app.starts_at_login(), "keys": self._keys(),
                "voice": voice.installed(cfg.home, cfg.language), "ready": ready, "status": self._status(ready), "busy": self._busy,
                "version": __version__, "live_options": {"provider": live_provider_on, "model": live_model_on, "local_models": local_models}}

    def do_set(self, name: str, value: Any) -> dict:
        from prontus import app

        if name == "login":
            app.start_at_login(value is True)
        elif name in SWITCHES and isinstance(value, bool) or name in CHOICES and value in CHOICES[name]:
            self._change(**{name: value})
            if name == "language":
                self.bar.forget_voice()
        elif name in LIVE_CHOICES and value in LIVE_CHOICES[name] and hasattr(self._cfg, name):
            self._change(**{name: value})
        elif name in LIVE_TEXT and hasattr(self._cfg, name):
            cleaned = str(value).strip()[:120]
            if cleaned and not _MODEL_TAG.fullmatch(cleaned):
                raise ValueError("That does not look like a model name.")
            self._change(**{name: cleaned})
        elif name == "name":
            self._change(name=config.check_name(str(value).strip()))
        else:
            raise ValueError("I do not know that setting.")
        return self.do_settings()

    def do_set_key(self, keys: str, request: str) -> dict:
        combo = config.check_keys(str(keys))
        config.set_key(combo, str(request).strip()[:300])
        table = {k: v for k, v in self._cfg.keys.items() if k != combo}
        if str(request).strip():
            table[combo] = str(request).strip()[:300]
        self.bar.apply(config.replace(self._cfg, keys=table))
        return self.do_settings()

    def do_file(self) -> dict:
        _open(str(self._cfg.home / "config.toml"))
        return {}

    def do_link(self, name: str) -> dict:
        """Only pages we name ourselves. The window can never be used to open anything else."""
        pages = {s.name: s.key_page for s in models.SERVICES.values()} | {"ollama": "https://ollama.com/download"}
        if name not in pages:
            raise ValueError("I do not know that page.")
        _open(pages[name])
        return {}


def _permissions(ask: str = "") -> tuple[bool, bool]:
    if sys.platform != "darwin":
        return False, False
    from prontus.backends import mac

    return mac.trusted(prompt=ask == "access"), mac.can_see_screen(prompt=ask == "screen")


def _mic_allowed() -> bool:
    if sys.platform != "darwin":
        return False
    import AVFoundation

    return AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio) == 3  # authorised


def _ask_mic() -> None:
    if sys.platform == "darwin":
        import AVFoundation

        AVFoundation.AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVFoundation.AVMediaTypeAudio, lambda ok: None)


def _this_mac(home: Path) -> dict:
    """What this Mac is, and what that means for using us well. Nothing here leaves it."""
    chip = version = ""
    ram = free = 0.0
    if sys.platform == "darwin":
        chip = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, check=False).stdout.strip()
        version, ram = platform.mac_ver()[0], _ram()
    try:
        free = shutil.disk_usage(home).free / 1e9
    except OSError:
        pass
    facts = [("Chip", chip), ("Memory", f"{ram:.0f} GB" if ram else ""), ("macOS", version), ("Free disk", f"{free:.0f} GB" if free else "")]
    tips = []
    if 0 < ram < 12:
        tips.append("With this much memory, choose a small local model, or let an online one take the hard requests.")
    if 0 < free < 10:
        tips.append("The disk is nearly full. macOS and local models both slow down, so free some space.")
    if chip and not chip.startswith("Apple"):
        tips.append("This is an Intel Mac. Models on it are slow, so allow an online one under Models.")
    return {"facts": [{"name": n, "value": v} for n, v in facts if v], "tips": tips}


def _open(what: str) -> None:
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", what], check=False)


def _ram() -> float:
    from prontus.cli import _ram_gb

    return _ram_gb()


def _last_test(home: Path) -> dict | None:
    import json

    try:
        return _test_view(json.loads((home / "test.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _test_view(report: dict) -> dict:
    groups: dict[str, list[int]] = {}
    for r in report["rows"]:
        one = groups.setdefault(r["group"], [0, 0])
        one[0] += bool(r["ok"])
        one[1] += 1
    return {"at": report["at"], "model": report["model"], "right": sum(g[0] for g in groups.values()), "total": sum(g[1] for g in groups.values()),
            "groups": [{"name": k, "right": a, "total": b} for k, (a, b) in groups.items()],
            "missed": [{"say": r["say"], "did": "; ".join(r["did"])[:160] or r["message"][:160]} for r in report["rows"] if not r["ok"]][:40]}
