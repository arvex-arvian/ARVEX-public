"""ARVEX's own glitch list (#921): a fake event stream and a fake clock, a temporary file, no network."""

import json
import logging
import socket
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import audio, glitches
from arvex.glitches import Event, Glitch, GlitchLog, Rules, Watcher
from arvex.hub import UIHub
from arvex.server import create_app
from scripts import bug_watch_feed as feed

TZ = timezone(timedelta(hours=11))
WALL = datetime(2026, 11, 6, 14, 0, 0, tzinfo=TZ)
ROOT = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def stream(steps):
    """Run (seconds after the start, event kind, name, values) through fresh rules; the glitches found."""
    rules = Rules(wall=lambda: WALL + timedelta(seconds=rules.now - 1000.0))
    out = []
    for at, kind, name, *values in steps:
        out += rules.feed(Event(1000.0 + at, kind, name, tuple(values[0]) if values else ()))
    return out


def log(name, *values):
    return ("log", name, values)


def kinds(found):
    return [g.kind for g in found]


SPOKEN = glitches.SPOKEN_TURN


def turn(t, text="0.5 s", voice=1.0, frm=SPOKEN):
    return (t, "log", glitches.TURN_TIMING, (frm, text, "0.4 s", voice))


# ---- one test per kind ------------------------------------------------------------------------------------------

def test_a_warning_and_an_error_are_glitches_but_known_noise_is_not():
    clock = Clock()
    w = Watcher(GlitchLog(Path("unused")), Rules(wall=lambda: WALL), clock)
    found = []
    w.log = type("L", (), {"append": lambda self, g: found.append(g)})()
    w.handle(("log", 1.0, logging.WARNING, "arvex.tts", "Edge voice failed (%s)", ("timeout",)))
    w.handle(("log", 2.0, logging.ERROR, "arvex.brain", "Claude call failed", ()))
    w.handle(("log", 3.0, logging.WARNING, "aiohttp.server", "Error handling request: %s",
              ("failed to read a request",)))
    w.handle(("log", 4.0, logging.WARNING, "x", "phonemizer: words count mismatch on %d", (3,)))
    assert kinds(found) == ["warning", "error"]
    assert found[0].detail == {"logger": "arvex.tts", "message": "Edge voice failed (%s)"}


def test_no_reply_after_a_question_a_correction_or_a_barge_in():
    found = stream([(0, "state", "thinking"), (16, "tick", "")])
    assert kinds(found) == ["no_reply"] and found[0].detail == {"after": "thinking", "waited_s": 15}
    assert found[0].at == (WALL + timedelta(seconds=15)).isoformat(timespec="seconds")
    found = stream([(0, *log(glitches.HEARD_CORRECTED)), (5, "state", "listening"), (15, "tick", "")])
    assert [g.detail["after"] for g in found] == ["corrected"]
    found = stream([(0, *log(glitches.BARGE_START)), (1, "state", "listening"), (2, "state", "thinking"),
                    (15.5, "tick", "")])
    assert [g.detail["after"] for g in found] == ["barge_in"]


def test_no_reply_just_under_15_s_or_answered_is_not_a_glitch():
    assert stream([(0, "state", "thinking"), (14.9, "tick", "")]) == []
    assert stream([(0, "state", "thinking"), (9, "state", "speaking"), (30, "tick", "")]) == []
    assert stream([(0, *log(glitches.BARGE_START)), turn(4), (30, "tick", "")]) == []
    assert stream([(0, *log(glitches.HEARD_CORRECTED)), (2, *log("Heard check: no")), (30, "tick", "")]) == []
    assert stream([(0, "state", "thinking"), (1, *log(glitches.SLEEP_COMMAND)), (30, "tick", "")]) == []


def test_a_wake_then_silence_then_sleep_is_not_a_glitch():
    found = stream([(0, "state", "idle"), (0.1, "state", "listening"), (8, "state", "idle"),
                    (9, *log(glitches.GOING_TO_SLEEP)), (9, "state", "sleeping"), (60, "tick", "")])
    assert found == []
    # noise that transcribes to nothing goes back to listening: no reply was owed
    assert stream([(0, "state", "thinking"), (1, "state", "listening"), (30, "tick", "")]) == []


def test_did_you_mean_twice_within_2_minutes():
    found = stream([(0, *log(glitches.HEARD_ASKED, 0.3)), (100, *log(glitches.HEARD_ASKED, 0.4))])
    assert kinds(found) == ["repeat_did_you_mean"] and found[0].detail == {"count": 2, "within_s": 100.0}


def test_did_you_mean_just_over_2_minutes_apart_is_not_a_glitch():
    assert stream([(0, *log(glitches.HEARD_ASKED, 0.3)), (120.1, *log(glitches.HEARD_ASKED, 0.4))]) == []


def test_a_barge_in_under_3x_the_echo_may_be_arvex_hearing_itself():
    found = stream([(0, "log", glitches.BARGE_LEVEL, (0.05, 0.02, 0.02, 0.01, 0.5, "-", "-", ""))])
    assert kinds(found) == ["self_barge_in"] and found[0].detail == {"mic": 0.05, "echo": 0.02}


def test_a_barge_in_at_3x_the_echo_or_with_no_echo_is_not_a_glitch():
    assert stream([(0, "log", glitches.BARGE_LEVEL, (0.06, 0.02, 0.02, 0.01))]) == []
    assert stream([(0, "log", glitches.BARGE_LEVEL, (0.01, 0.02, 0.0, 0.01))]) == []


def test_the_face_closing_on_its_own():
    found = stream([(0, *log(glitches.FACE_GONE, 0)), (6, "tick", "")])
    assert kinds(found) == ["face_closed"]


def test_the_face_closing_after_sleep_or_close_all_screens_or_a_reload_is_not_a_glitch():
    assert stream([(0, *log(glitches.GOING_TO_SLEEP)), (3, *log(glitches.FACE_GONE, 0)), (20, "tick", "")]) == []
    assert stream([(0, *log("Screens command: %s", "off")), (2, *log(glitches.FACE_GONE, 0)),
                   (20, "tick", "")]) == []
    assert stream([(0, *log(glitches.FACE_GONE, 0)), (2, *log(glitches.FACE_BACK, 1)), (20, "tick", "")]) == []
    assert stream([(0, *log(glitches.FACE_GONE, 1)), (20, "tick", "")]) == []  # another face is still open
    assert stream([(0, *log(glitches.FACE_GONE, 0)), (4.9, "tick", "")]) == []  # still inside the grace


def test_the_phone_dropping():
    """The open count is the line's last value; the close code before it is never read as the count (#916)."""
    assert kinds(stream([(0, *log(glitches.PHONE_GONE, 1000, "client closed", 0))])) == ["phone_dropped"]
    assert kinds(stream([(0, *log(glitches.PHONE_GONE, 1006, "connection lost", 0))])) == ["phone_dropped"]
    assert stream([(0, *log(glitches.PHONE_GONE, 1006, "connection lost", 1))]) == []


def test_the_pc_sound_recorder_stopping_is_its_own_kind_not_a_warning():
    clock = Clock()
    found = []
    w = Watcher(GlitchLog(Path("unused")), Rules(wall=lambda: WALL), clock)
    w.log = type("L", (), {"append": lambda self, g: found.append(g)})()
    w.handle(("log", 1.0, logging.WARNING, "arvex.echo", "Lost the PC's sound (%s), so echo cancelling is off "
              "until ARVEX restarts.", ("device gone",)))
    assert kinds(found) == ["recorder_stopped"] and found[0].detail == {}


def test_a_slow_turn():
    found = stream([turn(0, text="3.0 s", voice=4.0), turn(10, text="1.0 s", voice=8.0)])
    assert kinds(found) == ["slow_turn", "slow_turn"]
    assert found[0].detail == {"slow": "text", "voice_s": 4.0, "text_s": 3.0}
    assert found[1].detail == {"slow": "voice", "voice_s": 8.0, "text_s": 1.0}


def test_a_turn_just_under_the_slow_limits_or_typed_is_not_a_glitch():
    assert stream([turn(0, text="2.9 s", voice=7.9)]) == []
    assert stream([turn(0, text="-", voice=12.0, frm="your typed message")]) == []


# ---- the taps ---------------------------------------------------------------------------------------------------

def test_real_log_calls_and_face_states_reach_the_rules(tmp_path):
    """The handler and hub.watch only enqueue; the thread's work is run here by hand with a fake clock."""
    clock = Clock()
    w = Watcher(GlitchLog(tmp_path / "g.jsonl"), Rules(wall=lambda: WALL), clock)
    root = logging.getLogger("test-glitch-root")
    root.setLevel(logging.DEBUG)
    root.addHandler(w.handler)
    try:
        logging.getLogger("test-glitch-root.phone").info(glitches.PHONE_GONE, 1000, "client closed", 0)
        root.info("Something else entirely")  # not a line the rules read: never queued
        w.on_message({"type": "state", "state": "thinking"})
        w.on_message({"type": "transcript", "role": "user", "text": "hello"})  # not a state: never queued
    finally:
        root.removeHandler(w.handler)
    assert w.queue.qsize() == 2
    while not w.queue.empty():
        w.handle(w.queue.get_nowait())
    clock.t = w.rules.now + 16
    w.handle(None)  # a tick
    assert sorted(g.kind for g in w.log.day(WALL.date())) == ["no_reply", "phone_dropped"]


def test_the_watchers_own_lines_never_feed_it():
    w = Watcher(GlitchLog(Path("unused")))
    logger = logging.getLogger("arvex.glitches")
    logger.addHandler(w.handler)
    try:
        logger.warning("The glitch watcher failed (%s)", "X")
    finally:
        logger.removeHandler(w.handler)
    assert w.queue.empty()


def test_a_full_queue_drops_events_and_never_blocks_the_caller():
    w = Watcher(GlitchLog(Path("unused")))
    for _ in range(glitches.QUEUE_MAX + 5):
        w.on_message({"type": "state", "state": "idle"})
    assert w.queue.qsize() == glitches.QUEUE_MAX and w.lost == 5


def test_a_watcher_failure_logs_once_and_carries_on(tmp_path, caplog):
    class Broken(Rules):
        def feed(self, ev):
            raise RuntimeError("boom")

    w = Watcher(GlitchLog(tmp_path / "g.jsonl"), Broken(), Clock())
    with caplog.at_level(logging.WARNING, logger="arvex.glitches"):
        for _ in range(3):
            w.handle(None)  # never raises
    assert w.failed_at is not None
    assert [r.getMessage() for r in caplog.records].count(
        "The glitch watcher failed (RuntimeError); it carries on, but may miss some") == 1


def test_a_disk_error_logs_once_and_carries_on(tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    w = Watcher(GlitchLog(blocker / "g.jsonl"), Rules(wall=lambda: WALL), Clock())
    with caplog.at_level(logging.WARNING, logger="arvex.glitches"):
        w.handle(("log", 1.0, logging.INFO, "arvex.phone", glitches.PHONE_GONE, (1000, "client closed", 0)))
        w.handle(("log", 2.0, logging.INFO, "arvex.phone", glitches.PHONE_GONE, (1000, "client closed", 0)))
    assert w.failed_at is not None and len(caplog.records) == 1


def test_a_broken_hub_watcher_never_stops_a_face_message():
    """hub.broadcast already catches a watcher that raises; ours never raises on odd messages anyway."""
    w = Watcher(GlitchLog(Path("unused")))
    w.on_message({"type": "state"})
    w.on_message({})
    assert w.queue.qsize() == 1


def test_start_and_stop_install_and_remove_the_handler_and_thread(tmp_path, monkeypatch):
    hub = UIHub()
    watcher = glitches.start(hub)
    try:
        assert watcher is glitches.current() and watcher.handler in logging.getLogger().handlers
        assert watcher._thread.is_alive()
    finally:
        glitches.stop()
    assert glitches.current() is None and watcher.handler not in logging.getLogger().handlers
    assert not watcher._thread.is_alive()


def test_off_with_arvex_glitches_0(monkeypatch):
    monkeypatch.setenv("ARVEX_GLITCHES", "0")
    assert glitches.start(UIHub()) is None and glitches.current() is None


# ---- privacy and the file ---------------------------------------------------------------------------------------

def test_what_dilshan_said_never_reaches_the_file(tmp_path):
    w = Watcher(GlitchLog(tmp_path / "g.jsonl"), Rules(wall=lambda: WALL), Clock())
    secret = "please text my sister I love her"
    w.handle(("log", 1.0, logging.WARNING, "arvex.skills.message_me", "Couldn't send %r", (secret,)))
    w.handle(("log", 2.0, logging.WARNING, "arvex.tools", "Bad arguments for tool x: " + secret, ()))
    text = (tmp_path / "g.jsonl").read_text(encoding="utf-8")
    assert secret not in text and "sister" not in text
    rows = [json.loads(line) for line in text.splitlines()]
    assert [r["detail"]["message"] for r in rows] == ["Couldn't send %r", "Bad arguments for tool x"]
    assert all(set(r) == {"at", "kind", "detail"} for r in rows)


def test_a_logged_exception_object_keeps_only_its_type(tmp_path):
    w = Watcher(GlitchLog(tmp_path / "g.jsonl"), Rules(wall=lambda: WALL), Clock())
    logger = logging.getLogger("test-glitch-exc")
    logger.addHandler(w.handler)
    try:
        logger.warning(ValueError("token=abc123 for my sister"))
    finally:
        logger.removeHandler(w.handler)
    w.handle(w.queue.get_nowait())
    text = (tmp_path / "g.jsonl").read_text(encoding="utf-8")
    assert "abc123" not in text and json.loads(text)["detail"]["message"] == "(ValueError)"


def test_one_json_line_per_glitch_newest_first_by_day(tmp_path):
    gl = GlitchLog(tmp_path / "g.jsonl")
    gl.append(Glitch("2026-11-05T23:59:00+11:00", "warning", {}))
    gl.append(Glitch("2026-11-06T09:00:00+11:00", "phone_dropped", {}))
    gl.append(Glitch("2026-11-06T14:02:00+11:00", "no_reply", {"after": "barge_in"}))
    assert [g.kind for g in gl.day(date(2026, 11, 6))] == ["no_reply", "phone_dropped"]
    assert len((tmp_path / "g.jsonl").read_text().splitlines()) == 3


def test_the_file_keeps_7_days_and_2000_lines(tmp_path):
    path = tmp_path / "g.jsonl"
    old = [{"at": "2026-10-20T10:00:00+11:00", "kind": "warning", "detail": {}}]
    recent = [{"at": f"2026-11-05T10:{i // 60 % 60:02d}:{i % 60:02d}+11:00", "kind": "warning", "detail": {}}
              for i in range(2100)]
    path.write_text("".join(json.dumps(r) + "\n" for r in old + recent) + "not json\n", encoding="utf-8")
    gl = GlitchLog(path)
    gl.append(Glitch("2026-11-06T10:00:00+11:00", "phone_dropped", {}))
    lines = path.read_text().splitlines()
    assert len(lines) == 2001 and "2026-10-20" not in lines[0]
    assert json.loads(lines[-1])["kind"] == "phone_dropped"
    assert not path.with_name("g.jsonl.tmp").exists()


def test_a_flood_stops_at_300_a_day_with_one_flood_line(tmp_path):
    gl = GlitchLog(tmp_path / "g.jsonl", day_lines=3)
    results = [gl.append(Glitch(f"2026-11-06T10:00:0{i}+11:00", "warning", {})) for i in range(6)]
    assert results == [True, True, True, False, False, False] and gl.dropped == 2
    assert [g.kind for g in gl.day(date(2026, 11, 6))][0] == glitches.FLOOD
    again = GlitchLog(tmp_path / "g.jsonl", day_lines=3)  # a restart still knows today is full
    assert again.append(Glitch("2026-11-06T11:00:00+11:00", "warning", {})) is False


def test_an_unreadable_file_raises_rather_than_saying_none(tmp_path):
    folder = tmp_path / "g.jsonl"
    folder.mkdir()
    with pytest.raises(OSError):
        GlitchLog(folder).day(date(2026, 11, 6))
    assert GlitchLog(tmp_path / "missing.jsonl").day(date(2026, 11, 6)) == []


def test_nothing_leaves_the_pc(tmp_path, monkeypatch):
    def no_network(*_a, **_k):
        raise AssertionError("the glitch watcher must not use the network")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    w = Watcher(GlitchLog(tmp_path / "g.jsonl"), Rules(wall=lambda: WALL), Clock())
    for item in [("state", 1.0, "thinking"), ("log", 2.0, logging.ERROR, "arvex.brain", "Claude failed", ()),
                 ("log", 3.0, logging.INFO, "arvex.phone", glitches.PHONE_GONE, (1000, "client closed", 0))]:
        w.handle(item)
    w.clock = lambda: 30.0
    w.handle(None)
    assert len(w.log.day(WALL.date())) == 3 and w.failed_at is None


# ---- the page ---------------------------------------------------------------------------------------------------

async def test_bugs_page_and_json_show_today_newest_first_only_on_this_pc():
    gl = GlitchLog()
    gl.append(Glitch("2026-11-06T11:15:00+11:00", "phone_dropped", {}))
    gl.append(Glitch("2026-11-06T14:02:00+11:00", "warning",
                     {"logger": "arvex.tts", "message": "<script>alert(1)</script>"}))
    async with TestClient(TestServer(create_app(UIHub()))) as client:
        here = f"127.0.0.1:{client.server.port}"
        page = await client.get("/bugs?day=2026-11-06", headers={"Host": here})
        body = await page.text()
        assert page.status == 200 and "<script>" not in body and "&lt;script&gt;" in body
        assert body.index("warning") < body.index("phone_dropped")
        data = await (await client.get("/api/glitches?day=2026-11-06", headers={"Host": here})).json()
        assert [g["kind"] for g in data["glitches"]] == ["warning", "phone_dropped"]
        other = await (await client.get("/api/glitches?day=2020-01-01", headers={"Host": here})).json()
        assert other == {"day": "2020-01-01", "glitches": []}
        assert (await client.get("/api/glitches?day=nope", headers={"Host": here})).status == 400
        for path in ("/bugs", "/api/glitches"):
            assert (await client.get(path, headers={"Host": "evil.example:8765"})).status == 403
            assert (await client.get(path, headers={"Host": here, "Origin": "http://evil.example"})).status == 403
        assert (await client.post("/bugs", headers={"Host": here})).status == 405  # read-only
        assert (await client.get("/bugs", headers={"Host": here})).status == 200  # today by default


async def test_bugs_page_says_so_when_the_file_cant_be_read(monkeypatch, tmp_path):
    folder = tmp_path / "locked"
    folder.mkdir()
    monkeypatch.setattr("arvex.glitches.DEFAULT_PATH", folder)
    async with TestClient(TestServer(create_app(UIHub()))) as client:
        here = f"127.0.0.1:{client.server.port}"
        assert (await client.get("/bugs", headers={"Host": here})).status == 503


# ---- contracts --------------------------------------------------------------------------------------------------

def test_the_thresholds_and_noise_match_the_bug_watch_feed():
    assert glitches.WAIT_REPLY == feed.WAIT_REPLY
    assert (glitches.SLOW_TEXT, glitches.SLOW_VOICE) == (feed.SLOW_TEXT, feed.SLOW_VOICE)
    assert glitches._SKIP.pattern == feed._SKIP.pattern
    assert glitches.ECHO_RATIO == audio.POSSIBLE_ECHO_RATIO


@pytest.mark.parametrize("module, line", [
    ("assistant_parts/types.py", glitches.TURN_TIMING),  # TurnTiming moved there (#1754)
    ("audio.py", glitches.BARGE_LEVEL), ("assistant_parts/mic.py", glitches.BARGE_START),  # moved (#1785)
    ("assistant_parts/heard_check.py", glitches.HEARD_ASKED),  # these moved there (#1855)
    ("assistant_parts/heard_check.py", f'"{glitches.HEARD_CORRECTED}"'),
    ("assistant_parts/heard_check.py", '"Heard check: no"'),
    ("assistant_parts/sleep_say.py", f'"{glitches.GOING_TO_SLEEP}"'),
    ("assistant_parts/own_commands.py", f'"{glitches.SLEEP_COMMAND}"'),  # moved there (#1870)
    ("assistant_parts/own_commands.py", f'"{glitches.SCREENS_COMMAND}: %s"'),
    ("startup/serving.py", glitches.OLD_WINDOWS), ("server.py", glitches.FACE_GONE), ("server.py", glitches.FACE_BACK),
    ("phone.py", glitches.PHONE_GONE), ("echo.py", glitches.LOST_SOUND),
])
def test_each_line_the_rules_read_is_still_logged(module, line):
    assert line in (ROOT / "arvex" / module).read_text(encoding="utf-8")
