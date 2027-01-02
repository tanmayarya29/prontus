from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

from prontus import __version__, config


def _engine(cfg: config.Config, ask, planner: bool = True, show: bool = False):
    """Everything put together: what it can do, what it knows, and what it remembers. See docs/ARCHITECTURE.md."""
    from prontus import backends, models, planners
    from prontus.engine import Engine
    from prontus.guide import Guide
    from prontus.history import History
    from prontus.machine import Machine
    from prontus.memory import Lessons, Memory
    from prontus.personal import Me
    from prontus.recall import Recall
    from prontus.skills import Skills

    backend, brain = backends.make(), planners.make(cfg) if planner else None
    machine = Machine.scan(backend.apps(), getattr(backend, "browser", str)(), sorted(models.installed()) if planner else [])
    return Engine(backend, brain, Recall(cfg.home / "learned.db"), confirm=ask, max_rounds=cfg.max_rounds,
                  confirm_all=cfg.confirm_all, few=cfg.few_questions, log_path=cfg.home / "log.jsonl", name=cfg.name, skills=Skills(cfg.home / "skills"),
                  memory=Memory(cfg.home / "memory.md"), terminal=cfg.terminal and planner, machine=machine,
                  guide=Guide(cfg.home / "apps"), lessons=Lessons(cfg.home / "lessons.json"),
                  history=History(cfg.home / "history.jsonl", cfg.history and planner), me=Me.load(cfg.home / "me.json"),
                  pace=config.PACE[cfg.pace] if show else 0.0, offline=cfg.offline)


def _watch(engine, cfg) -> None:
    """Let the owner stop a run with the mouse or Esc Esc. Say so if macOS does not allow it."""
    if sys.platform != "darwin":
        from prontus.pc.cli import _watch as watch_pc

        watch_pc(engine, cfg)
        return
    from prontus.backends.mac import InputWatch

    watch = InputWatch(running=lambda: engine.interruptible, on_stop=engine.stop, pause_on_mouse=cfg.pause_on_mouse)
    watch.start()
    if not watch.ok.wait(2):
        print("Warning: Esc twice and the mouse cannot stop it yet. Check Accessibility with: prontus doctor", file=sys.stderr)


def do(args, cfg) -> int:
    from prontus import confirm

    engine = _engine(cfg, partial(confirm.dialog, name=cfg.name))
    engine.emit = lambda kind, text: print(f"  {text}", flush=True) if kind == "step" else None
    _watch(engine, cfg)
    if args.after:
        time.sleep(args.after)
    result = engine.run(" ".join(args.request))
    if engine.planner:
        engine.planner.close()
    first = "" if result.ms_first_action is None else f", first action after {result.ms_first_action:.0f} ms"
    print(f"{result.message or ('Done' if result.ok else 'Stopped')}  [{result.tier}, {result.ms_total:.0f} ms{first}]")
    return 0 if result.ok else 1


def up(args, cfg) -> int:
    from prontus import confirm, control, voice

    if control.call(cfg.home, {"do": "show"}, 5):  # already running
        return 0

    engine = _engine(cfg, partial(confirm.dialog, name=cfg.name), show=True)
    if engine.planner:
        import threading

        def warm() -> None:
            try:
                engine.planner.warm()
            except Exception as e:
                print(f"Planner not ready: {e}", file=sys.stderr)

        threading.Thread(target=warm, daemon=True).start()
    from prontus import mic
    from prontus.bar import Bar

    def factory(heard, final, quick):
        if not voice.installed(cfg.home, cfg.language):
            return None
        return voice.Listener(voice.make_recognizer(cfg.home, cfg.language), on_partial=heard, on_final=final, is_quick=quick,
                              silence=cfg.mic_silence, language=cfg.language, names=engine._names, clear=lambda: mic.works(cfg.home))

    print(f"{cfg.name} is running. Quit from its menu at the top of the screen.", flush=True)
    bar = Bar(engine, cfg, factory)
    server = control.serve(cfg.home, bar.handle)
    bar.run(first=not (cfg.home / "history.jsonl").exists())
    server.close()
    control.path(cfg.home).unlink(missing_ok=True)
    if engine.planner:
        engine.planner.close()
    return 0


def _app(cfg, message: dict) -> dict:
    """Send to the running app, starting it first if needed."""
    from prontus import app, control

    answer = control.call(cfg.home, message)
    if answer is None and app.APP.exists():
        subprocess.run(["/usr/bin/open", "-g", str(app.APP)], check=False)
        for _ in range(60):
            time.sleep(0.25)
            if (answer := control.call(cfg.home, message)) is not None:
                break
    return answer or {"ok": False, "message": "Prontus is not running. Open it from Applications, or run: prontus app"}


def host(args, cfg) -> int:
    print("This is how the Windows app runs the engine. Open Prontus from the Start menu.", file=sys.stderr)
    return 2


def send(args, cfg) -> int:
    message = {"do": args.command}
    if args.command == "ask":
        message["text"] = " ".join(args.request) or sys.stdin.read(4000)
    answer = _app(cfg, message)
    if answer.get("message"):
        print(answer["message"])
    return 0 if answer.get("ok") else 1


def app(args, cfg) -> int:
    from prontus import app as bundle

    if args.login:
        bundle.start_at_login(args.login == "on")
        print(f"Start at login is {args.login}.")
        return 0
    try:
        print(f"{'Built' if bundle.build(__version__) else 'Already up to date:'} {bundle.APP}")
    except bundle.BuildError as e:
        raise ValueError(str(e)) from e
    if not args.no_open:
        subprocess.run(["/usr/bin/open", str(bundle.APP)], check=False)
    return 0


def keys(args, cfg) -> int:
    if args.shortcut:
        combo = config.set_key(args.shortcut, " ".join(args.request))
        print(f"{combo}: {' '.join(args.request) or 'removed'}. Quit and reopen Prontus to use it.")
        return 0
    for combo, what in cfg.keys.items():
        print(f"{combo:<20}{config.WORDS.get(what, what)}")
    return 0


def models(args, cfg) -> int:
    from prontus import models as m

    here, ram, disk = m.installed(), _ram_gb(), m.free_disk_gb()
    print(f"This Mac: {ram:.0f} GB memory, {disk:.0f} GB disk free. In use now: {cfg.model_name or cfg.planner}\n")
    print("On this Mac: free, private, no limits")
    for x in m.LOCAL:
        state = "downloaded" if x.tag in here else m.fit(x, ram, disk, False)
        print(f"  {x.tag:<18}{x.gb:>4} GB  {state:<32}{x.note}")
    print("\nIn the cloud: free with limits, and the text on your screen leaves this Mac")
    for x in m.SERVICES.values():
        print(f"  {x.name:<12}{x.limits:<42}{x.privacy}")
    print("\nSwitch: prontus use qwen3.5:2b-mlx     Compare: prontus compare lfm3:1.7b qwen3.5:4b-mlx")
    return 0


def _yes(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() in {"y", "yes"}


def use(args, cfg) -> int:
    from prontus import models as m

    name = args.model
    if name in m.SERVICES:
        x = m.SERVICES[name]
        print(f"{name}: {x.limits}. The names and text of controls in the front window go to {name}, and sometimes a screenshot.")
        print(f"Privacy: {x.privacy}. Do not use it with work or private screens." if x.trains else f"Privacy: {x.privacy}.")
        if not _yes("Use it?"):
            return 1
        if not m.read_key(name):
            print(f"Get a free key at {x.key_page}\nIt goes into your Mac's Keychain. Paste it below; nothing will show.")
            if not m.ask_key(name):
                raise ValueError("The key was not saved.")
        values = {"planner": "openai", "model": x.model, "base_url": x.base, "offline": False}
    elif name in {"claude", "claude-code"}:
        print("The names and text of controls in the front window go to Anthropic, under your own Claude plan.")
        if not _yes("Use it?"):
            return 1
        values = {"planner": "claude-code", "model": "", "base_url": "", "offline": False}
    else:
        tag = config.recommend(_ram_gb()) if name == "local" else name
        if tag not in m.installed() and f"{tag}:latest" not in m.installed():
            size = next((f"{x.gb} GB" for x in m.LOCAL if x.tag == tag), "size not known")
            if not _yes(f"Download {tag} ({size})?"):
                return 1
            if subprocess.run(["ollama", "pull", tag]).returncode:
                raise ValueError(f"{tag} could not be downloaded. Is Ollama running?")
        values = {"planner": "ollama", "model": tag, "base_url": "", "offline": True}
    for key, value in values.items():
        config.set_value(key, value)
    print(f"Now using {values['model'] or name}. Quit and reopen Prontus to start with it.")
    return 0


def helper(args, cfg) -> int:
    """The stronger model for hard requests."""
    from prontus import models as m
    from prontus.machine import which

    if not args.which:
        print(cfg.helper if cfg.helper and not cfg.offline else "none")
        return 0
    name = {"claude": "claude-code", "none": "", "off": ""}.get(args.which, args.which)
    if name == "claude-code" and not which("claude"):
        raise ValueError("Claude Code is not on this Mac. Get it from https://code.claude.com/docs, then sign in once with: claude")
    if name and name != "claude-code" and name not in m.SERVICES:
        raise ValueError(f"Choose claude, {', '.join(m.SERVICES)} or none")
    if name and not args.yes:
        print(f"Only for hard requests, the text of the front window goes to {'Anthropic, under your own Claude plan' if name == 'claude-code' else name}.")
        if not _yes("Allow that?"):
            return 1
    if name in m.SERVICES and not m.read_key(name):
        print(f"Get a free key at {m.SERVICES[name].key_page}\nIt goes into your Mac's Keychain. Paste it below; nothing will show.")
        if not m.ask_key(name):
            raise ValueError("The key was not saved.")
    config.set_value("helper", name)
    config.set_value("offline", not name and cfg.planner in {"ollama", "none"})
    print(f"Hard requests now go to {name or 'the same model as the rest'}.")
    return 0


def _hear(args, cfg) -> int:
    from prontus import hearing
    from prontus.eager import harmless
    from prontus.reflex import Reflex
    from prontus.types import Snapshot

    names = ["Google Chrome", "Notes", "Visual Studio Code", "Safari", "Slack", "Calendar"]
    reflex = Reflex(names)

    def quick(text: str) -> bool | float:
        steps = reflex.parse(text, Snapshot(""))
        return harmless(steps) or (0.42 if steps and all(s.kind in {"open", "press", "system", "click", "scroll"} for s in steps) else False)

    report = hearing.run(cfg.home, cfg.language, cfg.mic_silence, quick, names)
    print(f"\n{report['right']} of {report['total']} heard exactly right, {report['word_errors'] * 100:.1f} words in a hundred wrong, "
          f"{report['typical_ms']} ms from the last sound to the request ({report['slowest_ms']} ms at most). A model can begin after {report['begins_ms']} ms")
    if args.save:
        Path(args.save).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 0


def _live(args, cfg) -> int:
    """The live model with a made-up window and the Mac's own voices. Nothing of the owner's is sent."""
    from prontus import live, models

    if cfg.offline or not (key := models.read_key("gemini")):
        print("This needs a Gemini key and offline = false.")
        return 1
    dry = _app(cfg, {"do": "share"})
    print(f"  in the app: {'good' if dry.get('ok') else 'NOT GOOD'}: {dry.get('message')}", flush=True)
    report = live.rehearse(key, cfg.live_model)
    if args.save:
        Path(args.save).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return 0 if report["ok"] else 1


def _see(args) -> int:
    """How long one look at the front window takes, how long reading it takes, and every drawing on one sheet."""
    import statistics

    from AppKit import NSApplication, NSBackingStoreBuffered, NSColor, NSMakeRect, NSPanel

    from prontus import eyes, look
    from prontus.backends.mac import MacBackend, can_see_screen
    from prontus.sight import HIGH, WIDE

    mac = MacBackend()
    print(f"Allowed to see the screen: {can_see_screen()}")
    try:
        times, image, window = [], None, None
        for _ in range(12):
            began = time.perf_counter()
            image, window = mac._shot()
            eyes.grey(image, WIDE, HIGH)
            times.append((time.perf_counter() - began) * 1000)
        print(f"One look: {statistics.median(times):.0f} ms, {'the quick way' if mac._quick_shot else 'through a file'}")
        began = time.perf_counter()
        words = eyes.read(image, window)
        print(f"Reading the window: {(time.perf_counter() - began) * 1000:.0f} ms, {len(words)} pieces of text")
    except Exception as e:
        print(f"Looking failed: {type(e).__name__}: {e}")
    try:
        began = time.perf_counter()
        seen = mac.view()
        print("Nothing to share" if seen is None else f"To share: {seen.app}, {seen.size[0]} x {seen.size[1]}, {len(seen.jpeg) // 1024} KB in {(time.perf_counter() - began) * 1000:.0f} ms")
    except Exception as e:
        print(f"Sharing the window failed: {type(e).__name__}: {e}")
    NSApplication.sharedApplication()
    from prontus import portrait, sharing

    small = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, sharing.WIDE, sharing.HIGH), 0, NSBackingStoreBuffered, False)
    sign = sharing.Sign(small, None)
    sign.text.setStringValue_("Sharing Google Chrome")
    it = small.contentView()
    rep = it.bitmapImageRepForCachingDisplayInRect_(it.bounds())
    it.cacheDisplayInRect_toBitmapImageRep_(it.bounds(), rep)
    portrait._save(rep, Path(args.save or "drawing.png").with_name("sign.png"))
    panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(NSMakeRect(0, 0, 1100, 620), 0, NSBackingStoreBuffered, False)
    marks = look.Marks(panel, 1100, 620)
    marks._layer.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(0.95, 0.96, 0.96, 1).CGColor())
    marks._stay = lambda: None
    marks.draw("spotlight", (440, 230, 160, 90), None, "Only this counts")
    marks.draw("oval", (80, 440, 150, 50), None, "Start here")
    marks.draw("arrow", (80, 440, 150, 50), (480, 470, 170, 60), "goes to")
    marks.draw("box", (820, 420, 190, 90), None)
    marks.draw("underline", (90, 260, 200, 40), None)
    marks.draw("cross", (820, 240, 120, 60), None, "Not this one")
    marks.draw("check", (120, 90, 180, 50), None)
    if args.save:
        import Quartz

        canvas = Quartz.CGBitmapContextCreate(None, 1100, 620, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaPremultipliedLast)
        marks._layer.renderInContext_(canvas)
        from Foundation import NSURL

        out = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(args.save), "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(out, Quartz.CGBitmapContextCreateImage(canvas), None)
        print("Drawings saved" if Quartz.CGImageDestinationFinalize(out) else "The picture could not be saved")
    return 0


def _long(args, cfg) -> int:
    """Longer jobs, on made-up screens that change."""
    from dataclasses import asdict
    from pathlib import Path

    from prontus import planners, tasks

    planner = planners.make(cfg)
    planner.warm()
    print(f"{len(tasks.TASKS)} longer jobs, on made-up screens", flush=True)
    score = tasks.run(planner, say=lambda line: print(line, flush=True))
    planner.close()
    print(f"{score.passed} of {len(score.rows)} finished  ({score.model})")
    if args.save:
        Path(args.save).write_text(json.dumps(asdict(score), indent=1, ensure_ascii=False))
    return 0


def test(args, cfg) -> int:
    """How much it understands, on made-up screens. Nothing on this Mac is opened, clicked or sent."""
    from prontus import exam, planners

    if args.voice:
        return _hear(args, cfg)
    if args.eyes:
        return _see(args)
    if args.live:
        return _live(args, cfg)
    if args.model:
        cfg = replace(cfg, planner=args.model, model="", helper="", fast="", backup="", offline=False)
    if args.long:
        return _long(args, cfg)
    cases = [c for c in exam.CASES if c.instant or not args.quick]
    planner = None if args.quick else planners.make(cfg)
    if planner:
        try:
            planner.warm()
        except Exception as e:
            print(f"The model is not ready, so only the instant requests are tested: {e}")
            planner, cases = None, [c for c in cases if c.instant]

    def show(case, good, row) -> None:
        if not good:
            print(f"  miss  {case.say}   -> {'; '.join(row['did']) or row['message'] or 'nothing'}"[:150], flush=True)
        elif not case.instant:
            print(f"  ok    {case.say}  ({row['ms'] / 1000:.1f} s{', ' + row['by'] if row['by'] else ''})"[:150], flush=True)

    print(f"{len(cases)} everyday requests, on made-up screens")
    report = exam.run(planner, cases, show)
    if planner:
        planner.close()
    print(exam.summary(report))
    if args.save:
        from pathlib import Path

        report.save(Path(args.save))
    report.save(cfg.home / "test.json") if cfg.home.is_dir() else None
    return 0


def compare(args, cfg) -> int:
    import dataclasses

    from prontus import models as m
    from prontus.planners import make

    rows = {}
    for name in args.model or sorted(m.installed() & {x.tag for x in m.LOCAL}):
        x = m.SERVICES.get(name)
        trial = config.Config(planner="openai", model=x.model, base_url=x.base, offline=False) if x else config.Config(model=name)
        print(f"\n{name}")
        planner = make(trial)
        try:
            rows[name] = m.compare(planner, print)
        except Exception as e:
            print(f"  could not run: {e}")
        finally:
            planner.close()
    if not rows:
        raise ValueError("There is no model to compare. See: prontus models")
    print(f"\n{'model':<20}{'right':>8}{'first step':>13}{'finished':>12}")
    for name, r in sorted(rows.items(), key=lambda kv: (-kv[1].passed, kv[1].first_ms or 1e9)):
        first, whole = (f"{v:.0f} ms" if v else "-" for v in (r.first_ms, r.all_ms))
        print(f"{name:<20}{r.passed:>5}/{r.total}{first:>13}{whole:>12}")
    print("Ten made-up screens, one run each: enough to spot a bad model, not to separate two close ones.")
    if args.save:
        with open(args.save, "w") as f:
            json.dump({k: dataclasses.asdict(v) for k, v in rows.items()}, f, indent=2)
    return 0


def used(args, cfg) -> int:
    from prontus import usage
    from prontus.history import History

    if not cfg.history:
        print("History is off, so there is no record of what was opened.")
        return 0
    print(usage.told(History(cfg.home / "history.jsonl").rows, max(1, args.days)))
    return 0


def skills(args, cfg) -> int:
    from pathlib import Path

    from prontus.skills import Skills

    book = Skills(cfg.home / "skills")
    if args.add:
        added = book.add(Path(args.add).expanduser())
        print(f"Added {added.name}. Quit and reopen Prontus to use it. What it can do:")
        for c in added.commands:
            print(f"  {' / '.join(c.say)}: {', '.join(f'{k} {v}' for k, v in c.steps)}")
        return 0
    for s in book.all:
        print(f"{s.name}{'' if s.builtin else ' (yours)'}: {s.about}")
        for c in s.commands:
            print(f"    {c.say[0]}")
    for problem in book.problems:
        print(f"Skipped {problem}")
    print(f"\nAdd one: prontus skills --add file.toml     Yours are in {book.folder}")
    return 1 if book.problems else 0


def connect(args, cfg) -> int:
    from prontus.app import command_path
    from prontus.connect import apps

    me = command_path()
    for x in apps():
        if not x.here():
            print(f"-    {x.name}: not on this Mac")
        elif args.yes or _yes(f"Let {x.name} use Prontus?"):
            print(f"     {x.name}: {x.add(me)}")
    print("Each app needs its own Accessibility permission the first time it uses Prontus.")
    return 0


def language(args, cfg) -> int:
    from prontus import voice

    if not args.which:
        print(cfg.language)
        return 0
    if not voice.installed(cfg.home, args.which):
        cfg.language = args.which
        voice_setup(args, cfg)
    config.set_value("language", args.which)
    print(f"Now listening for {args.which}. Quit and reopen Prontus.")
    return 0


def terminal(args, cfg) -> int:
    if args.state:
        config.set_value("terminal", args.state == "on")
        print(f"Terminal commands are {args.state}. Quit and reopen Prontus to use this.")
    else:
        print("on" if cfg.terminal else "off")
    return 0


def memory(args, cfg) -> int:
    from prontus.memory import Memory

    print(Memory(cfg.home / "memory.md").command(" ".join(args.words) or "what do you remember") or
          'Say it like: prontus memory remember that my manager is Priya, or: prontus memory forget my manager')
    return 0


def scripts(args, cfg) -> int:
    if args.state:
        config.set_value("allow_scripts", args.state == "on")
        print(f"Requests from Shortcuts and scripts are {args.state}. Quit and reopen Prontus to use this.")
    else:
        print("on" if cfg.allow_scripts else "off")
    return 0


def mcp(args, cfg) -> int:
    from prontus import confirm, mcp_server

    # The MCP client is the planner, so none is started here.
    engine = _engine(cfg, partial(confirm.dialog, name=cfg.name), planner=False)
    _watch(engine, cfg)
    mcp_server.build(engine).run("stdio")
    return 0


def phone(args, cfg) -> int:
    from prontus import phone as remote

    engine = _engine(cfg, None)
    _watch(engine, cfg)
    remote.serve(engine, cfg.home, args.port, args.new_key)
    if engine.planner:
        engine.planner.close()
    return 0


def voice_setup(args, cfg) -> int:
    from prontus import voice

    def bar(done: int, total: int) -> None:
        print(f"\r  {done >> 20} of {total >> 20} MB", end="", flush=True)

    print("Downloading the offline speech model (once)")
    print(f"\nReady: {voice.install(cfg.home, cfg.language, bar)}")
    return 0


def init(args, cfg) -> int:
    path = config.HOME / "config.toml"
    if path.exists() and not args.force:
        print(f"Keeping your settings in {path}")
        return 0
    model = args.model if args.model is not None else (config.recommend(_ram_gb()) if args.planner == "ollama" else "")
    if sys.platform != "darwin" and args.model is None:
        model = model.removesuffix("-mlx")  # those builds are for Apple chips
    offline = args.planner in {"ollama", "none"}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.TEMPLATE.format(name=args.name, planner=args.planner, model=model, offline=str(offline).lower(), language=args.language,
                                           allow_scripts=str(args.scripts).lower()))
    print(f"Wrote {path}: planner {args.planner}, model {model or 'default'}, offline {str(offline).lower()}")
    return 0


def name(args, cfg) -> int:
    if args.new:
        config.rename(" ".join(args.new))
        print(f"It is now called {' '.join(args.new)}. Restart it to see the change.")
    else:
        print(cfg.name)
    return 0


def learned(args, cfg) -> int:
    from prontus.recall import Recall

    store = Recall(cfg.home / "learned.db")
    if args.forget is not None:
        print(f"Forgot {store.forget(args.forget)}")
        return 0
    rows = store.all()
    for request, app, count, uses in rows:
        print(f"{uses:>4}x  {request}  ({count} steps, {'any app' if app == '*' else app})")
    if not rows:
        print("Nothing learned yet. Requests a model solves are remembered here and replayed without it.")
    return 0


def _ends(text: str, most: int = 4000) -> str:
    """Both ends of a long log: a crash says why at the top."""
    return text if len(text) <= most else f"{text[:most // 2]}\n...\n{text[-most // 2:]}"


def doctor(args, cfg) -> int:
    report: dict = {"version": __version__, "python": platform.python_version(), "system": platform.platform(),
                    "ram_gb": round(_ram_gb(), 1), "planner": cfg.planner, "model": cfg.model_name, "offline": cfg.offline}
    ok = True

    def line(good: bool, name: str, detail: str = "") -> None:
        nonlocal ok
        ok &= good
        report[name] = {"ok": good, "detail": detail}
        print(f"{'ok  ' if good else 'FIX '} {name}{': ' + detail if detail else ''}")

    print(f"Prontus {__version__}, {report['ram_gb']} GB memory, planner {cfg.planner} {cfg.model_name}")
    if sys.platform == "darwin":
        from prontus.backends import mac

        access = mac.trusted(prompt=True)
        line(access, "Accessibility", "" if access else "only needed for `prontus do` in this terminal: System Settings > "
             "Privacy & Security > Accessibility (Device Control on macOS 27), then reopen the terminal")
        seen = mac.can_see_screen(prompt=True)
        line(seen, "Screen Recording", "" if seen else "only needed when an app hides its controls; same settings page")
        if access:
            backend = mac.MacBackend()
            report["apps"] = len(backend.apps())
            for name, call in (("Look at the focus", backend.glance), ("Read the window", backend.snapshot),
                               ("Read the menus", backend.menu)):
                try:
                    times, size = [], 0
                    for _ in range(5):
                        backend._menus.clear()
                        start = time.perf_counter()
                        got = call()
                        times.append((time.perf_counter() - start) * 1000)
                        size = len(got.elements if hasattr(got, "elements") else got)
                    line(True, name, f"{sorted(times)[2]:.0f} ms, {size} items in {backend.glance().app}")
                except Exception as e:
                    line(False, name, f"{type(e).__name__}: {e}")
    else:
        line(False, "macOS", "this system is not supported yet")
    if cfg.planner != "none":
        from prontus import planners
        from prontus.planners.base import Ask, End
        from prontus.types import Element, Snapshot

        brain = None
        try:
            brain = planners.make(cfg)
            brain.warm()
            snap = Snapshot("Notes", "All notes", [Element(0, "button", "New Note"), Element(1, "field", "Search")])
            start, first, got = time.perf_counter(), None, []
            for item in brain.plan(Ask("make a new note", snap)):
                if not isinstance(item, End):
                    first = first or (time.perf_counter() - start) * 1000
                    got.append(item.describe())
            total = (time.perf_counter() - start) * 1000
            line(bool(got), "Planner", f"first step {first or 0:.0f} ms, all {total:.0f} ms: {'; '.join(got) or 'no steps'}")
        except Exception as e:
            line(False, "Planner", str(e))
        finally:
            if brain:
                brain.close()
    from prontus import control, voice

    if status := control.call(cfg.home, {"do": "status"}, 5):
        report["app"] = status
        line(bool(status.get("accessibility")), "Prontus.app", "" if status.get("accessibility") else
             "allow Prontus itself under Privacy & Security > Accessibility (Device Control and Data Access on macOS 27)")
    else:
        print("-    Prontus.app is not running")
    log = cfg.home / "app.log"
    report["app_log"] = _ends(log.read_text(errors="replace")) if log.exists() else ""
    report["voice"] = voice.installed(cfg.home, cfg.language)
    print(f"{'ok  ' if report['voice'] else '-   '} Voice{'' if report['voice'] else ': optional, run prontus voice-setup'}")
    if args.save:
        with open(args.save, "w") as f:
            json.dump(report, f, indent=2)
    return 0 if ok else 1


def bench(args, cfg) -> int:
    from prontus.bench import main as run

    return run()


def _windows_ram_gb() -> float:
    import ctypes

    kilobytes = ctypes.c_ulonglong()
    ok = ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes))
    return kilobytes.value / 2**20 if ok else 8.0


def _ram_gb() -> float:
    if sys.platform == "win32":
        return _windows_ram_gb()
    if sys.platform == "darwin":
        return int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"])) / 2**30
    import os

    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def _in_utf8() -> int | None:
    """Windows reads and writes files in an old code page unless told otherwise, which breaks Hindi. Start again in UTF-8."""
    if sys.platform != "win32" or sys.flags.utf8_mode:
        return None
    return subprocess.call([sys.executable, "-X", "utf8", "-m", "prontus", *sys.argv[1:]], env={**os.environ, "PYTHONUTF8": "1"})


def main(argv: list[str] | None = None) -> int:
    if argv is None and (code := _in_utf8()) is not None:
        return code
    parser = argparse.ArgumentParser(prog="prontus", description="Talk or type, and your Mac does it.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("do", help='carry out one request: prontus do "open Notes and type hello"')
    p.add_argument("request", nargs="+")
    p.add_argument("--after", type=float, default=0, help="wait this many seconds, so you can switch window")
    p.set_defaults(run=do)
    sub.add_parser("up", help="start the floating bar").set_defaults(run=up)
    sub.add_parser("host").set_defaults(run=host)  # for the native Windows app, so it is not listed
    p = sub.add_parser("app", help="build and open Prontus.app")
    p.add_argument("--login", choices=["on", "off"], help="start at login")
    p.add_argument("--no-open", action="store_true")
    p.set_defaults(run=app)
    p = sub.add_parser("ask", help="send a request to the running app, for Shortcuts, Siri and scripts")
    p.add_argument("request", nargs="*", help="read from standard input if left out")
    p.set_defaults(run=send)
    sub.add_parser("show", help="show the bar").set_defaults(run=send)
    sub.add_parser("window", help="open the main window").set_defaults(run=send)
    sub.add_parser("picture", help="save pictures of its own windows, for a bug report").set_defaults(run=send)
    sub.add_parser("stop", help="stop what is running").set_defaults(run=send)
    sub.add_parser("mic", help="check whether it can hear you while music plays").set_defaults(run=send)
    p = sub.add_parser("keys", help='see or set keyboard shortcuts: prontus keys "ctrl+alt+n" "open Notes"')
    p.add_argument("shortcut", nargs="?")
    p.add_argument("request", nargs="*", help="leave out to remove the shortcut")
    p.set_defaults(run=keys)
    sub.add_parser("models", help="free models you can use, and which fit this Mac").set_defaults(run=models)
    p = sub.add_parser("use", help="switch model: a name from `prontus models`, or local, or claude")
    p.add_argument("model")
    p.set_defaults(run=use)
    p = sub.add_parser("helper", help="a stronger model that takes over for hard requests: claude, groq, openrouter, gemini or none")
    p.add_argument("which", nargs="?")
    p.add_argument("--yes", action="store_true")
    p.set_defaults(run=helper)
    p = sub.add_parser("test", help="try about 170 everyday requests on made-up screens and see what it understands")
    p.add_argument("--quick", action="store_true", help="only those that need no model")
    p.add_argument("--long", action="store_true", help="twenty-five longer jobs, judged by what is there at the end")
    p.add_argument("--eyes", action="store_true", help="how fast it sees, and a picture of what it can draw")
    p.add_argument("--live", action="store_true", help="whether sharing the screen works, with a made-up window (uses a little of your Gemini plan)")
    p.add_argument("--voice", action="store_true", help="how well and how fast it hears, with the Mac's own Indian voices")
    p.add_argument("--model", choices=["claude-code", "ollama", "anthropic"], help="only this one, not the mix from your settings")
    p.add_argument("--save", metavar="FILE")
    p.set_defaults(run=test)
    p = sub.add_parser("compare", help="test models on ten made-up screens: how often right, and how fast")
    p.add_argument("model", nargs="*", help="models already downloaded; all of them if left out")
    p.add_argument("--save", metavar="FILE")
    p.set_defaults(run=compare)
    p = sub.add_parser("usage", help="which apps and websites Prontus opened, from the history on this Mac")
    p.add_argument("--days", type=int, default=1, help="1 is today (the default)")
    p.set_defaults(run=used)
    p = sub.add_parser("skills", help="what Prontus knows about your apps, and how to teach it more")
    p.add_argument("--add", metavar="FILE")
    p.set_defaults(run=skills)
    p = sub.add_parser("connect", help="let Claude, ChatGPT's Codex, Gemini, Copilot and Cursor use Prontus")
    p.add_argument("--yes", action="store_true", help="connect every one that is found")
    p.set_defaults(run=connect)
    p = sub.add_parser("language", help="what you speak: english, hindi or both")
    p.add_argument("which", nargs="?", choices=["english", "hindi", "both"])
    p.set_defaults(run=language)
    p = sub.add_parser("terminal", help="let it run terminal commands, each with your yes")
    p.add_argument("state", nargs="?", choices=["on", "off"])
    p.set_defaults(run=terminal)
    p = sub.add_parser("memory", help="what it remembers about you")
    p.add_argument("words", nargs="*")
    p.set_defaults(run=memory)
    p = sub.add_parser("scripts", help="allow or stop requests from Apple Shortcuts, Siri and scripts")
    p.add_argument("state", nargs="?", choices=["on", "off"])
    p.set_defaults(run=scripts)
    sub.add_parser("mcp", help="serve Claude Code and other MCP clients").set_defaults(run=mcp)
    p = sub.add_parser("phone", help="use this Mac from your Android phone or iPhone")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--new-key", action="store_true", help="unpair every phone and make a new pairing key")
    p.set_defaults(run=phone)
    p = sub.add_parser("init", help="write settings that fit this Mac")
    p.add_argument("--planner", default="ollama", choices=["ollama", "openai", "claude-code", "anthropic", "none"])
    p.add_argument("--model")
    p.add_argument("--language", default="english", choices=["english", "hindi", "both"])
    p.add_argument("--name", default="Prontus", type=config.check_name)
    p.add_argument("--scripts", action="store_true", help="allow requests from Shortcuts and scripts")
    p.add_argument("--force", action="store_true")
    p.set_defaults(run=init)
    p = sub.add_parser("name", help="see or change what you call it: prontus name Jarvis")
    p.add_argument("new", nargs="*")
    p.set_defaults(run=name)
    sub.add_parser("voice-setup", help="download the offline speech model").set_defaults(run=voice_setup)
    p = sub.add_parser("learned", help="requests that now run without a model")
    p.add_argument("--forget", nargs="?", const="", metavar="REQUEST", help="forget one request, or all of them")
    p.set_defaults(run=learned)
    p = sub.add_parser("doctor", help="check permissions, speed and the planner")
    p.add_argument("--save", metavar="FILE")
    p.set_defaults(run=doctor)
    sub.add_parser("bench", help="time the engine on a pretend Mac").set_defaults(run=bench)

    args = parser.parse_args(argv)
    try:
        cfg = config.Config(planner="none") if args.command in {"bench", "init"} else config.load()
        run = args.run
        if sys.platform != "darwin":
            from prontus.pc import cli as pc
            from prontus.pc import desk as pc_desk

            pc_desk.setup()
            run = {do: pc.do, up: pc.up, app: pc.app, doctor: pc.doctor, host: pc.host}.get(run, run)
        return run(args, cfg)
    except (ValueError, OSError) as e:
        print(f"prontus: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
