"""Sharing the screen: the connection, what is sent and when, and what the live model may do."""

import base64
import hashlib
import json
import queue
import socket
import struct
import threading
import time

import numpy as np
import pytest

from prontus import intent, live
from prontus.careful import choose, mended, unusual
from prontus.engine import Engine
from prontus.hands import Hands
from prontus.planners.base import End
from prontus.sight import View


class Server:
    """A small WebSocket server that says what the test wants."""

    def __init__(self):
        self.listen = socket.create_server(("127.0.0.1", 0))
        self.url, self.got, self.at = f"ws://127.0.0.1:{self.listen.getsockname()[1]}/live?key=", queue.Queue(), []
        self.up = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                c, _ = self.listen.accept()
            except OSError:
                return
            head = b""
            while b"\r\n\r\n" not in head:
                head += c.recv(4096)
            key = next(h.split(": ")[1] for h in head.decode().split("\r\n") if h.startswith("Sec-WebSocket-Key"))
            proof = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {proof}\r\n\r\n".encode())
            self.at.append(c)
            self.up.put(c)
            threading.Thread(target=self._read, args=(c,), daemon=True).start()

    def _read(self, c):
        def take(n):
            out = b""
            while len(out) < n:
                more = c.recv(n - len(out))
                if not more:
                    raise OSError
                out += more
            return out

        try:
            while True:
                a, b = take(2)
                assert b & 0x80  # a client has to mask
                n = b & 0x7F
                n = struct.unpack("!H", take(2))[0] if n == 126 else struct.unpack("!Q", take(8))[0] if n == 127 else n
                mask, body = take(4), take(n)
                body = bytes(x ^ mask[i % 4] for i, x in enumerate(body)) if n < 200000 else body
                self.got.put((a & 0x0F, body))
        except OSError:
            self.got.put((None, b""))

    @staticmethod
    def frame(kind, body, last=True):
        n = len(body)
        return bytes([(0x80 if last else 0) | kind]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack("!H", n) if n < 65536 else b"\x7f" + struct.pack("!Q", n)) + body

    def say(self, message, c=None):
        (c or self.at[-1]).sendall(self.frame(1, json.dumps(message).encode()))

    def next(self, wait=3):
        kind, body = self.got.get(timeout=wait)
        return json.loads(body) if kind == 1 else (kind, body)


@pytest.fixture
def server():
    s = Server()
    yield s
    s.listen.close()


class Loud:
    talking = False

    def __init__(self):
        self.played, self.flushed = b"", 0

    def play(self, sound):
        self.played += sound

    def flush(self):
        self.flushed += 1

    def close(self): ...


VIEW = View(b"jpeg", 1.5, (100.0, 50.0), (1000, 600), bytes(100), "Editor")


def until(test, wait=3.0):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.01)
    return False


def session(server, mac, view=lambda: VIEW, **more):
    told, speaker = [], Loud()
    one = live.Live("k", view, Hands(Engine(mac)), lambda kind, text: told.append((kind, text)), speaker, url=server.url, **more)
    one.start()
    server.up.get(timeout=3)
    return one, told, speaker


def test_the_connection_takes_apart_what_the_server_sends(server):
    texts, ends = [], []
    s = live.Socket(server.url + "k", texts.append, ends.append)
    c = server.up.get(timeout=3)
    big = "नमस्ते " * 20000
    c.sendall(server.frame(1, b"one") + server.frame(9, b"hi") + server.frame(1, b"tw", last=False) + server.frame(0, b"o"))
    c.sendall(server.frame(2, big.encode()))
    assert until(lambda: len(texts) == 3) and texts == ["one", "two", big]
    assert server.got.get(timeout=3) == (10, b"hi")  # the ping was answered
    s.send("x" * 70000)
    assert server.got.get(timeout=3) == (1, b"x" * 70000)
    c.sendall(server.frame(8, struct.pack("!H", 1008) + b"quota"))
    assert until(lambda: ends) and (ends[0].code, ends[0].why) == (1008, "quota")


def test_nothing_is_sent_before_it_is_ready_and_a_still_window_only_once(server, mac):
    one, told, _ = session(server, mac, words=("Doraemon",))
    setup = server.next()["setup"]
    assert setup["model"] == "models/gemini-live-1" and setup["contextWindowCompression"] == {"slidingWindow": {}}
    assert setup["inputAudioTranscription"] == {"customVocabulary": ["Doraemon"]}
    one.hear(np.ones(1600, np.float32))
    assert server.got.empty()
    server.say({"setupComplete": {}})
    assert until(lambda: one.on)
    one.hear(np.ones(1600, np.float32) * 0.5)
    sound = server.next()["realtimeInput"]["audio"]
    assert sound["mimeType"] == "audio/pcm;rate=16000" and np.frombuffer(base64.b64decode(sound["data"]), "<i2")[0] == 16383
    assert base64.b64decode(server.next()["realtimeInput"]["video"]["data"]) == b"jpeg"
    time.sleep(1.3)
    assert server.got.empty()  # nothing changed
    one.stop("x")
    assert told[-1] == ("off", "x")


def test_a_window_with_passwords_is_not_sent(server, mac):
    def view():
        raise RuntimeError("holds passwords")

    one, _, _ = session(server, mac, view=view)
    server.next()
    server.say({"setupComplete": {}})
    time.sleep(1.4)
    assert server.got.empty() and one.view is None
    one.stop()


def test_it_goes_quiet_when_interrupted_and_ends_when_told(server, mac):
    one, told, speaker = session(server, mac)
    server.next()
    server.say({"setupComplete": {}})
    server.say({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": base64.b64encode(b"abcd").decode()}}]},
                                  "outputTranscription": {"text": "Upar "}}})
    server.say({"serverContent": {"outputTranscription": {"text": "right mein"}}})
    server.say({"serverContent": {"interrupted": True}})
    assert until(lambda: speaker.flushed) and speaker.played == b"abcd" and ("said", "Upar right mein") in told
    server.say({"serverContent": {"inputTranscription": {"text": "Stop shar"}}})
    server.say({"serverContent": {"inputTranscription": {"text": "ing."}}})
    assert until(lambda: ("off", "Stopped sharing") in told) and not one.on


def test_its_hands_go_through_the_gate(server, mac):
    mac.front = mac._apps["Mail"]
    one, _, _ = session(server, mac)
    server.next()
    server.say({"setupComplete": {}})
    server.say({"toolCall": {"functionCalls": [{"id": "1", "name": "look", "args": {}}]}})

    def answer():
        while "toolResponse" not in (m := server.next()):
            pass
        return m["toolResponse"]["functionResponses"][0]

    first = answer()
    assert first["id"] == "1" and '"Send"' in first["response"]["result"]
    server.say({"toolCall": {"functionCalls": [{"id": "2", "name": "act", "args": {"goal": "send", "steps": [{"do": "click", "label": "Send"}]}}]}})
    assert "Cancelled" in answer()["response"]["result"] and mac.log == []  # nobody said yes, and it cannot say so itself
    server.say({"toolCall": {"functionCalls": [{"id": "3", "name": "rm", "args": {}}]}})
    assert "no tool" in answer()["response"]["result"]
    one.stop()


def test_places_are_counted_across_the_picture(mac):
    drawn = []
    engine = Engine(mac, on_target=lambda step, rect: drawn.append(step))
    one = live.Live("k", lambda: VIEW, Hands(engine), lambda *a: None)
    one.view = VIEW
    assert one.use("show", {"shape": "box", "x": 100, "y": 100, "to_x": 300, "to_y": 200, "text": "here"}).startswith("Done")
    area = next(s for s in drawn if s.kind == "draw").area
    assert (area.x, area.y, area.w, area.h) == (250, 140, 300, 90)
    assert live.placed({"do": "click", "x": 5, "y": 5, "label": "Save"}, None) == {"do": "click", "label": "Save"}


def test_a_dropped_line_goes_on_where_it_was(server, mac):
    one, told, _ = session(server, mac)
    server.next()
    server.say({"setupComplete": {}})
    server.say({"sessionResumptionUpdate": {"newHandle": "h1", "resumable": True}})
    assert until(lambda: one._handle == "h1")
    server.at[-1].shutdown(socket.SHUT_RDWR)
    server.up.get(timeout=3)
    while not (isinstance(m := server.next(), dict) and "setup" in m):
        pass
    assert m["setup"]["sessionResumption"] == {"handle": "h1"} and not any(k == "off" for k, _ in told)
    one.stop()


def test_why_it_did_not_work_is_said_plainly(server, mac):
    one, told, _ = session(server, mac)
    server.next()
    server.at[-1].sendall(server.frame(8, struct.pack("!H", 1011) + b"You exceeded your current quota"))
    assert until(lambda: any(k == "off" for k, _ in told)) and "used up" in told[-1][1] and not one.on
    one, told, _ = session(server, mac)
    while not isinstance(server.next(), dict):
        pass  # the end of the first connection may still be in line
    server.at[-1].sendall(server.frame(8, struct.pack("!H", 1008) + b"models/gemini-live-1 is not found"))
    server.up.get(timeout=3)  # so it tries the older one
    while not (isinstance(m := server.next(), dict) and "setup" in m):
        pass
    assert m["setup"]["model"] == "models/gemini-4-live"
    one.stop()


@pytest.mark.parametrize("text", ["share my screen", "Share screen with you", "Screen share karo", "start screen sharing", "meri screen share karo", "let's share my screen", "Can you watch me work?",
                                  "Prontus live mode", "look at my screen and talk to me", "screen share on karo", "please share the screen now"])
def test_ways_to_start(text):
    assert intent.SHARE.fullmatch(text.removeprefix("Prontus "))


@pytest.mark.parametrize("text", ["stop sharing", "Stop sharing my screen.", "screen sharing band karo", "end screen share", "sharing off karo", "okay stop the screen share", "stop watching me"])
def test_ways_to_end(text):
    assert intent.UNSHARE.fullmatch(text) and not intent.SHARE.fullmatch(text)


@pytest.mark.parametrize("text", ["share this file with Rahul", "what is on my screen", "share the screenshot with mom", "stop the music", "open live chat", "share my screenshot"])
def test_and_what_is_neither(text):
    assert not intent.SHARE.fullmatch(text) and not intent.UNSHARE.fullmatch(text)


def test_a_cursor_is_no_change_and_a_line_of_text_is():
    a = bytes(600)
    assert not live.differs(a, a[:100] + b"\xff\xff" + a[102:]) and live.differs(a, a[:100] + b"\xff" * 5 + a[105:])


def test_names_worth_telling_the_ear():
    seen = unusual(["Rain Song Full Video - Title Track | Aaravin Kelkar, Meera Nair", "Save", "12345", "a@b.com", 'I drew Doraemon (I took "Doremone" to mean Doraemon) for you and opened it.'], 12)
    assert "Aaravin Kelkar" in seen and "Doraemon" in seen and "a@b.com" not in seen and len(unusual([f"Zorb{c}x" for c in "abcdefghijkl"])) == 7


def test_what_it_mishears_again_and_again():
    assert mended("downloads folder hello") == "downloads folder kholo" and mended("ye page samraj karo") == "ye page summarize karo"
    assert mended("kal subah nau baje ka alam lagao").endswith("alarm lagao")
    assert mended("type hello") == "type hello" and mended("hello") == "hello" and mended("say hello") == "say hello"
    assert choose("downloads folder", "Downloads folder hello.", (), lambda t: False).lower() == "downloads folder kholo"


def test_it_says_why_only_the_small_model_is_left(mac, script, monkeypatch):
    from prontus import engine as engine_
    from prontus.planners.auto import Auto
    from prontus.planners.base import End, PlannerError
    from prontus.types import Step

    class Gone:
        def __init__(self, name, why):
            self.name, self.why = name, why

        def plan(self, ask):
            raise PlannerError(self.why)
            yield

    small = script(*[[Step("scroll", direction="down", amount=n + 1), End("continue")] for n in range(30)])
    small.name = "Ollama"
    auto = Auto(small, Gone("Claude Code", "You've hit your 5-hour limit · resets 3:10pm (Asia/Calcutta)"), fast=[Gone("Gemini", "The free limit is used up for now")], battery=lambda: False)
    auto._wait[id(auto.fast[0])], auto._wait[id(auto.strong)] = 0.1, 0.2
    monkeypatch.setattr(engine_, "ALONE", -1.0)
    result = Engine(mac, auto).run("draw a cat with the pencil please")
    assert not result.ok and "Claude Code is used up until 3:10pm" in result.message and "Gemini is used up for now" in result.message and len(result.steps) <= 2


def test_a_whole_screen_only_when_asked_for():
    assert intent.wants_share("share my whole screen") and intent.wants_whole("share my whole screen") and intent.wants_whole("poori screen share karo")
    assert not intent.wants_whole("share my screen")


@pytest.mark.parametrize("text", ["clear the drawing", "remove that arrow", "hide the marks please", "clear all the drawings from my screen", "ye nishaan hata do", "arrow hatao"])
def test_marks_go_away_when_told(text):
    assert intent.CLEARS.fullmatch(text)


@pytest.mark.parametrize("text", ["clear the text", "delete this file", "remove the arrow from the slide deck", "clear my history", "delete all drawings in the folder"])
def test_but_nothing_else_does(text):
    assert not intent.CLEARS.fullmatch(text)


def test_models_that_are_used_up_say_so_until_they_answer_again():
    from prontus.planners.auto import Auto
    from prontus.planners.base import Ask, End, PlannerError
    from prontus.types import Snapshot

    class One:
        def __init__(self, name, *answers):
            self.name, self.answers = name, list(answers)

        def plan(self, ask):
            answer = self.answers.pop(0)
            if isinstance(answer, str):
                raise PlannerError(answer)
            yield answer

    claude, small = One("Claude Code", "You've hit your 5-hour limit · resets 8:10pm", End("done", "a")), One("Ollama", End("done", "b"), "limit")
    auto = Auto(small, claude, battery=lambda: False)
    auto._wait[id(claude)] = 0.1
    list(auto.plan(Ask("hi there", Snapshot("Notes"))))
    assert auto.resting() == {"Claude Code": "used up until 8:10pm"}
    auto._resting.clear()
    auto._wait[id(claude)] = 0.1
    list(auto.plan(Ask("hi there", Snapshot("Notes"))))
    assert auto.resting() == {}


def test_how_the_owner_likes_things_reaches_every_model():
    from prontus.personal import Me

    assert "Apple Mail" in " ".join(Me(wants="Use Apple Mail for email").lines())
    one = live.Live("k", lambda: None, None, lambda *a: None, wishes="Use Apple Mail for email")
    assert "Apple Mail" in one._rules


def test_silence_is_not_sent_and_a_word_brings_a_new_picture(server, mac, monkeypatch):
    clock = [100.0]
    one, _, _ = session(server, mac, always=True)
    server.next()
    server.say({"setupComplete": {}})
    assert until(lambda: one.on)
    monkeypatch.setattr(live.time, "monotonic", lambda: clock[0])
    one._voice_at = 100.0
    hum, voice = np.full(640, 0.0005, np.float32), np.full(640, 0.08, np.float32)
    for _ in range(200):
        clock[0] += 0.04
        one.hear(hum)
    assert not one._awake
    while "audioStreamEnd" not in json.dumps(server.next()):
        pass
    clock[0] += 100
    for _ in range(4):
        clock[0] += 0.04
        one.hear(voice)
    kinds = set()
    for _ in range(12):
        try:
            kinds |= set(server.next(1).get("realtimeInput", {}))
        except queue.Empty:
            break
    assert one._awake and {"audio", "video"} <= kinds
    one.stop()


def test_what_was_done_here_is_not_done_twice(mac):
    one = live.Live("k", lambda: VIEW, Hands(Engine(mac)), lambda *a: None)
    one.done = (time.monotonic(), "open Notes")
    assert "Done already" in one.use("do", {"command": "open Notes"}) and mac.log == []
    assert one.use("do", {"command": "open Notes"}).startswith("Done") and mac.log


def test_always_on_is_not_ended_by_the_model_alone(mac):
    told = []
    one = live.Live("k", lambda: VIEW, Hands(Engine(mac)), lambda *a: told.append(a), always=True)
    one._heard = "what is this button"
    assert "stays on" in one.use("stop_sharing", {}) and not told
    one._heard = "bas, band karo"
    assert one.use("stop_sharing", {}) == "Ended." and told


@pytest.mark.parametrize(("seen", "label", "asks"), [("Settings", "settings", False), ("Place order", "button", True), ("", "", True), ("Send", "arrow", True), (None, "Settings", True), ("Settings", "Delete all", True)])
def test_a_spot_in_a_picture_asks_only_when_it_matters(seen, label, asks):
    from prontus import safety
    from prontus.types import Snapshot, Step

    step = Step("click", x=5, y=5, label=label, seen=seen)
    assert (safety.judge(step, None, Snapshot("Some Game"), "", True).verdict is safety.Verdict.CONFIRM) is asks
    assert safety.judge(Step("click", x=5, y=5, seen="Settings"), None, Snapshot("WhatsApp"), "", True).verdict is safety.Verdict.CONFIRM


@pytest.mark.parametrize("text", ["turn off response audio", "Turn off the voice", "reply in text only", "text only", "don't speak", "bolna band karo", "stop talking", "likh ke batao", "mute your voice"])
def test_ways_to_have_it_in_writing(text):
    assert intent.SILENT.fullmatch(text) and not intent.ALOUD.fullmatch(text)


@pytest.mark.parametrize("text", ["speak your replies aloud", "answer out loud", "bol ke batao", "turn on the voice"])
def test_and_aloud(text):
    assert intent.ALOUD.fullmatch(text) and not intent.SILENT.fullmatch(text)


@pytest.mark.parametrize("text", ["stop the audio in the other tab", "write text in the box", "stop the music", "mute", "turn off the wifi", "type hello"])
def test_sound_of_the_mac_is_something_else(text):
    assert not intent.ALOUD.fullmatch(text) and not intent.SILENT.fullmatch(text)


def test_without_a_speaker_the_whole_answer_is_told_once_in_writing(server, mac):
    told = []
    one = live.Live("k", lambda: VIEW, Hands(Engine(mac)), lambda kind, text: told.append((kind, text)), None, url=server.url)
    one.start()
    server.up.get(timeout=3)
    server.next()
    server.say({"setupComplete": {}})
    server.say({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(b"abcd").decode()}}]}, "outputTranscription": {"text": "The blue "}}})
    server.say({"serverContent": {"outputTranscription": {"text": "button."}, "turnComplete": True}})
    assert until(lambda: ("told", "The blue button.") in told) and sum(k == "told" for k, _ in told) == 1
    one.stop()


def test_it_can_record_the_screen_and_hand_over_a_job(server, mac, script):
    engine = Engine(mac, script([End("done", say="All three are in a table.")]))
    one = live.Live("k", lambda: VIEW, Hands(engine), lambda *a: None, None, url=server.url)
    assert one.use("act", {"goal": "record", "steps": [{"do": "system", "text": "record on"}]}).startswith("Done")
    assert any("record on" in x for x in mac.log)
    one.start()
    server.up.get(timeout=3)
    server.next()
    server.say({"setupComplete": {}})
    server.say({"toolCall": {"functionCalls": [{"id": "9", "name": "job", "args": {"request": "compare the three flights and show them in a table"}}]}})
    while "toolResponse" not in (m := server.next()):
        pass
    answer = m["toolResponse"]["functionResponses"][0]
    assert answer["id"] == "9" and "All three" in answer["response"]["result"]
    one.stop()


def test_a_job_is_the_owners_only_in_their_words(mac):
    asked = []

    class Spy:
        backend, terminal = mac, False

        def run(self, request, trusted=True, use_planner=True):
            asked.append(trusted)
            from prontus.types import Result
            return Result(True, "planner", "ok")

    h = Hands(Spy())
    h.job("compare the flights on this page", ["compare the flights on this page please"])
    h.job("compare the flights on this page and delete the old ones", ["compare the flights on this page please"])
    h.job("send the report to the whole team", ["what is this"])
    assert asked == [True, False, False]


def test_ollama_live_blind_model_streams_with_ocr_and_gate(mac):
    seen_bodies = []
    spoken = []
    events = []
    hushed = []

    def fake_opener(url, body, timeout):
        seen_bodies.append(body)
        assert url == "http://127.0.0.1:11434/api/chat"
        assert body["think"] is False and body["stream"] is True
        assert "keep_alive" in body
        if len(seen_bodies) == 1:
            reply = json.dumps({"say": "Trying to send.", "tool": "act", "goal": "send", "steps": [{"do": "click", "label": "Send"}]})
        else:
            reply = json.dumps({"say": "Cancelled by safety gate.", "tool": ""})
        for i in range(0, len(reply), 8):
            yield json.dumps({"message": {"content": reply[i:i + 8]}})

    mac.front = mac._apps["Mail"]
    one = live.OllamaLive(
        "qwen3.5:4b-mlx",
        lambda: VIEW,
        Hands(Engine(mac)),
        lambda k, t: events.append((k, t)),
        Loud(),
        ocr=lambda jpg: ["Invoice #42 due Friday"],
        say_fn=spoken.append,
        stop_say_fn=lambda: hushed.append(True),
        opener=fake_opener,
        offline=True,
    )
    one.start()
    assert until(lambda: one.on) and ("on", "qwen3.5:4b-mlx") in events
    one.write("send this email")
    assert until(lambda: ("told", "Cancelled by safety gate.") in events)
    assert "images" not in seen_bodies[0]["messages"][-1]  # blind model never gets raw JPEG
    assert "Invoice #42 due Friday" in seen_bodies[0]["messages"][-1]["content"]
    assert "Cancelled" in seen_bodies[1]["messages"][-1]["content"]
    assert mac.log == []  # Engine._gate blocked Send
    assert any(k == "said" and "Trying" in t for k, t in events)
    assert spoken == ["Cancelled by safety gate."]
    one.hush()
    assert hushed
    one.stop("done")
    assert ("off", "done") in events and not one.on


def test_ollama_live_vision_fallback_and_offline_refusal(mac):
    calls = []
    events = []

    def fake_opener(url, body, timeout):
        calls.append(body)
        if len(calls) == 1:
            yield json.dumps({"error": "model does not support image input"})
            return
        yield json.dumps({"message": {"content": json.dumps({"say": "Saw text only.", "tool": ""})}})

    one = live.OllamaLive(
        "vision-test:latest",
        lambda: VIEW,
        Hands(Engine(mac)),
        lambda k, t: events.append((k, t)),
        None,
        sees=True,
        opener=fake_opener,
        offline=True,
    )
    one.start()
    one.write("what is here")
    assert until(lambda: ("told", "Saw text only.") in events)
    assert "images" in calls[0]["messages"][-1]
    assert "images" not in calls[1]["messages"][-1]
    assert one._sees is False
    one.stop()

    bad_events = []
    remote = live.OllamaLive(
        "qwen3.5:4b-mlx",
        lambda: VIEW,
        Hands(Engine(mac)),
        lambda k, t: bad_events.append((k, t)),
        endpoint="http://10.0.0.9:11434",
        offline=True,
    )
    remote.start()
    assert not remote.on and bad_events[-1][0] == "off" and "non-local" in bad_events[-1][1]


def test_ollama_live_stop_sharing_and_hush_cancels_stale(mac):
    events = []
    gate = threading.Event()
    started = threading.Event()

    def slow_opener(url, body, timeout):
        started.set()
        gate.wait(2.0)
        yield json.dumps({"message": {"content": json.dumps({"say": "Stale reply.", "tool": ""})}})

    one = live.OllamaLive(
        "qwen3.5:4b-mlx",
        lambda: VIEW,
        Hands(Engine(mac)),
        lambda k, t: events.append((k, t)),
        Loud(),
        always=True,
        opener=slow_opener,
    )
    one._heard = "what is on screen"
    assert "stays on" in one.use("stop_sharing", {})
    one.start()
    one.write("describe this")
    assert started.wait(2.0)
    one.hush()
    gate.set()
    time.sleep(0.1)
    assert not any(k == "told" and "Stale" in t for k, t in events)
    one.write("stop sharing")
    assert until(lambda: ("off", "Stopped sharing") in events) and not one.on


def test_sharing_keep_defaults_race_silence_and_atomic_json(tmp_path, monkeypatch):
    from types import SimpleNamespace

    pytest.importorskip("AppKit")  # sharing.py drives the Mac; the macOS jobs run this

    from prontus import models as models_mod
    from prontus import sharing as sharing_mod
    from prontus.config import Config

    monkeypatch.setattr(sharing_mod, "can_see_screen", lambda: True)
    monkeypatch.setattr(sharing_mod, "locked", lambda: False)
    monkeypatch.setattr(sharing_mod.AppHelper, "callAfter", lambda fn, *args: fn(*args))
    monkeypatch.setattr(models_mod, "read_key", lambda name: None)

    class FakeStatus:
        def __init__(self):
            self.value = ""

        def setStringValue_(self, value):
            self.value = value

    class FakeListener:
        def __init__(self):
            self.listening = False
            self.clear = True
            self.tap = None

        def hush(self, on):
            pass

    cfg = Config(home=tmp_path, offline=True)
    listener = FakeListener()
    permit_gate = threading.Event()
    permit_entered = threading.Event()

    def slow_ensure(share=False):
        permit_entered.set()
        permit_gate.wait(2.0)
        return True

    bar = SimpleNamespace(
        cfg=cfg,
        _listener=listener,
        _speak=False,
        _words=None,
        _consent=False,
        _live_muted=False,
        _ear=None,
        _delegate=None,
        status=FakeStatus(),
        whose=SimpleNamespace(lessons=None),
        engine=SimpleNamespace(asking=False, name="Prontus", me=SimpleNamespace(wants=""), backend=SimpleNamespace(view=lambda whole=False: VIEW, apps=lambda: [])),
        permit=SimpleNamespace(ensure=slow_ensure),
        toggle_mic=lambda: setattr(listener, "listening", not listener.listening),
        open_window=lambda page="": None,
        _reply=lambda text, rate=False: None,
        _mood=lambda *a: None,
        _show_heard=lambda *a: None,
        _say_live=lambda *a: None,
        _ask_words=lambda *a: "Not now",
    )

    s = sharing_mod.Sharing(bar)
    # live_always defaults to False: keep() must NEVER auto-start even when agreed=True and held=False
    s._write_said({"agreed": "2026-12-31", "held": False})
    assert not list(tmp_path.glob(".live.*.tmp"))
    s.keep()
    assert not s.on and not listener.listening

    # Corrupt live.json degrades cleanly
    (tmp_path / "live.json").write_text("{not valid json")
    assert s._said() == {}

    # Provider selection follows offline/key rules
    assert s._choose_provider() == "ollama"
    bar.cfg = Config(home=tmp_path, offline=False)
    monkeypatch.setattr(models_mod, "read_key", lambda name: "fake-key")
    assert s._choose_provider() == "gemini"
    bar.cfg = Config(home=tmp_path, offline=False, live_provider="ollama")
    assert s._choose_provider() == "ollama"

    # Cancel mid-start race: stop() during permit.ensure() prevents session start and leaves no dangling state
    s.start()
    assert permit_entered.wait(2.0)
    s.stop("Cancelled mid-start")
    permit_gate.set()
    time.sleep(0.1)
    assert not s.on and s._live is None and not s._starting and listener.tap is None and not listener.listening

    # _ollama_endpoint falls back to 127.0.0.1:11434 when planner != "ollama"
    bar.cfg = Config(home=tmp_path, offline=False, planner="claude-code")
    assert s._ollama_endpoint() == "http://127.0.0.1:11434"
    bar.cfg = Config(home=tmp_path, offline=False, planner="ollama", base_url="http://127.0.0.1:11435")
    assert s._ollama_endpoint() == "http://127.0.0.1:11435"

    # _piece() digital silence interlock while modal flags (including _ui.live_muted) are set
    heard = []
    s._live = SimpleNamespace(on=True, hear=lambda piece: heard.append(float(np.max(np.abs(piece)))))
    sample = np.full(160, 0.5, dtype=np.float32)
    bar._consent = True
    s._piece(sample)
    bar._consent = False
    bar._ui = SimpleNamespace(live_muted=True)
    s._piece(sample)
    bar._ui = SimpleNamespace(live_muted=False)
    bar._live_muted = True
    s._piece(sample)
    bar._live_muted = False
    s._piece(sample)
    assert heard == [0.0, 0.0, 0.0, 0.5]


def test_watch_screen_never_turns_on_microphone(tmp_path, monkeypatch):
    import sys
    import threading
    from types import SimpleNamespace

    from prontus.config import Config

    if sys.platform != "darwin":
        return
    from prontus import models as models_mod
    from prontus import sharing as sharing_mod

    monkeypatch.setattr(sharing_mod, "can_see_screen", lambda: True)
    monkeypatch.setattr(sharing_mod, "locked", lambda: False)
    monkeypatch.setattr(models_mod, "read_key", lambda name: None)

    started = threading.Event()
    calls = []

    bar = SimpleNamespace(
        cfg=Config(home=tmp_path, offline=True, live_always=True, live_provider="ollama"),
        _listener=SimpleNamespace(listening=False, tap=None),
        _speak=False,
        status=SimpleNamespace(setStringValue_=lambda text: None),
        engine=SimpleNamespace(asking=False, name="Prontus", me=SimpleNamespace(wants="")),
        permit=SimpleNamespace(ensure=lambda share=False: True),
        toggle_mic=lambda: (_ for _ in ()).throw(AssertionError("watch_screen must never turn on the microphone")),
    )
    s = sharing_mod.Sharing(bar)
    s._begin = lambda gen, screen_only=False: (calls.append(screen_only), started.set())

    # Respects held=True
    s._write_said({"agreed": "2026-12-31", "held": True})
    s.watch_screen()
    assert not calls

    # Starts with screen_only=True when not held, never touching toggle_mic
    s._write_said({"agreed": "2026-12-31", "held": False})
    s.watch_screen()
    assert started.wait(2.0)
    assert calls == [True]
    assert not bar._listener.listening


