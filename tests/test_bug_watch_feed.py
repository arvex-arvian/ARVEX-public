"""The bug watch feed writer (#1187): fixtures only, no network, no real hardware (psutil is faked)."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from scripts import bug_watch_feed as feed

GB = 1024 ** 3
NOW = datetime(2026, 11, 2, 15, 0, 0).timestamp()  # local time, like ARVEX's log


class FakeProc:
    def __init__(self, cmdline, cpu=(0.0, 40.0)):
        self.info = {"cmdline": cmdline}
        self._cpu = list(cpu)

    def cpu_percent(self, interval=None):
        return self._cpu.pop(0) if self._cpu else 0.0


class FakePsutil:
    def __init__(self, procs=(), cpu=(0.0, 37.5), free_gb=6.0, total_gb=32.0, threads=8):
        self.procs, self._cpu, self.threads = list(procs), list(cpu), threads
        self.mem = SimpleNamespace(total=total_gb * GB, available=free_gb * GB)

    def virtual_memory(self):
        return self.mem

    def disk_usage(self, path):
        return SimpleNamespace(free=100 * GB)

    def cpu_count(self, logical=True):
        return self.threads if logical else self.threads // 2

    def cpu_percent(self, interval=None):
        return self._cpu.pop(0) if self._cpu else 0.0

    def process_iter(self, attrs):
        return iter(self.procs)


def no_sleep(_):
    pass


def line(clock: str, level: str, text: str, day: str = "2026-11-02") -> str:
    return f"{day} {clock},000 {level:<5} {text}"


TURN = "arvex.assistant: Turn timing (from the end of your pause): "
LOG = [
    line("08:00:00", "INFO", "arvex.whatever: yesterday-style line", day="2026-11-01"),
    line("10:00:00", "INFO", "arvex.lifeline: ARVEX started (process 1, started by process 2)"),
    line("10:00:05", "INFO", "arvex.stt: Loading Whisper model 'small.en'"),
    line("10:00:06", "INFO", "arvex.echo: Echo cancelling on"),
    line("10:00:07", "INFO", "arvex.echo: Echo delay 103 ms (confidence 74.7)"),
    line("10:00:08", "INFO", "arvex.server: Face connected (1 open)"),
    line("10:00:09", "INFO", "arvex.server: Phone connected (1 open)"),
    line("10:01:00", "INFO", "arvex.assistant: Waking up"),
    line("10:01:01", "INFO", "arvex.mic: Microphone background level: 0.0109"),
    line("10:01:05", "INFO", TURN + "text 0.6 s, reply 1.8 s, voice 2.4 s"),
    line("10:01:06", "INFO", "arvex.brain: Claude read 16526 tokens from the cache, wrote 402 to it, 4 new"),
    line("10:02:00", "INFO", "arvex.assistant: Turn timing (from your typed message): text -, "
         "reply 1.0 s, voice 1.5 s"),
    line("10:03:00", "INFO", "arvex.assistant: Heard check: confidence 0.42, asked"),
    line("10:03:30", "INFO", "arvex.assistant: Heard check: confidence 0.38, asked"),
    line("10:03:40", "INFO", "arvex.assistant: Heard check: corrected"),  # no reply follows: NO REPLY
    line("10:05:00", "INFO", TURN + "text 4.5 s, reply 6.5 s, voice 9.4 s"),
    line("10:05:00", "INFO", "arvex.barge: Barge-in: mic level 0.05 over threshold 0.04 "
         "(ARVEX's echo 0.02, room 0.01)"),
    line("10:06:00", "WARNING", "arvex.echo: Lost the PC's sound (the recorder stopped), so echo cancelling is off"),
    line("10:07:00", "ERROR", "arvex.server: failed to read a request"),  # noise, skipped
    "Traceback (most recent call last):",  # not a log line
    line("10:08:00", "INFO", "arvex.server: Face disconnected (0 open)"),
    line("10:09:00", "INFO", "arvex.server: Phone disconnected (0 open)"),
    line("10:10:00", "INFO", "arvex.assistant: Going to sleep"),
]


def make_root(tmp_path: Path, log=LOG) -> Path:
    root = tmp_path / "arvex"
    (root / "logs").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "logs" / "arvex.log").write_text("\n".join(log) + "\n", encoding="utf-8")
    (root / "logs" / "crash.log").write_text(
        "--- ARVEX process 5 started 2026-10-20 09:00:00 ---\nWindows fatal exception: code 0xc0000374\n"
        "--- ARVEX process 6 started 2026-11-02 11:00:00 ---\nWindows fatal exception: code 0xc0000005\n"
        "--- ARVEX process 7 started 2026-11-02 12:00:00 ---\n", encoding="utf-8")
    # times in this PC's own time zone, so "today" is the same day on a UTC CI runner
    at = lambda *d: datetime(*d).astimezone().isoformat()  # noqa: E731
    rows = [
        {"time": at(2026, 11, 2, 9, 0), "source": "api", "kind": "chat", "model": "m", "cost_usd": 0.05},
        {"time": at(2026, 11, 2, 10, 0), "source": "api", "kind": "chat", "model": "m", "cost_usd": 0.07},
        {"time": at(2026, 11, 2, 10, 30), "source": "plan", "kind": "chat", "model": "m", "cost_usd": 9.0},
        {"time": at(2026, 11, 1, 10, 0), "source": "api", "kind": "stt", "model": "m", "cost_usd": 0.5},
    ]
    ledger = "\n".join(json.dumps(r) for r in rows) + "\nnot json\n"
    (root / "data" / "usage.jsonl").write_text(ledger, encoding="utf-8")
    return root


def test_health_uses_hardware_memory_cpu_and_finds_arvex(tmp_path):
    ps = FakePsutil([FakeProc(["python.exe", "-m", "arvex"], cpu=(0.0, 40.0)), FakeProc(["python.exe", "x.py"]),
                     FakeProc(None)], cpu=(0.0, 37.5), free_gb=6.04)
    prev = [[1.0, 1, 1, 1]] * 400 + [["bad"]]
    h = feed.read_health(prev, NOW, ps, sample=1.0, sleep=no_sleep, folder=tmp_path)
    assert h["running"] is True
    assert (h["ram_free_gb"], h["ram_total_gb"], h["cpu"]) == (6.0, 32, 37.5)
    assert h["vitals"][-1] == [round(NOW, 1), 37.5, 6.0, 5.0]  # ARVEX's 40% of one thread on an 8-thread PC
    assert len(h["vitals"]) == feed.VITALS_KEEP and ["bad"] not in h["vitals"]


def test_health_without_arvex_says_not_running(tmp_path):
    h = feed.read_health([], NOW, FakePsutil(), sample=0, sleep=no_sleep, folder=tmp_path)
    assert h["running"] is False and h["vitals"] == [[round(NOW, 1), 37.5, 6.0, 0.0]]


def test_metrics_come_from_todays_log(tmp_path):
    root = make_root(tmp_path)
    m, events, readable = feed.read_log(root, NOW)
    assert readable
    assert m["count"] == {"wakes": 1, "sleeps": 1, "starts": 1, "typed": 1, "spoken": 2, "corrected": 1, "no": 0}
    assert [t[1:] for t in m["turns"]] == [[0.6, 1.8, 2.4, False], [None, 1.0, 1.5, True], [4.5, 6.5, 9.4, False]]
    assert [h[1] for h in m["heard"]] == [0.42, 0.38]
    assert m["mic_bg"][0][1] == 0.0109 and m["echo"][0][1:] == [103, 74.7] and m["echo_delay"] == 103
    assert m["tokens"][0][1:] == [16526, 402, 4]
    assert m["whisper"] == "small.en" and m["echo_on"] is False  # on, then the PC sound was lost
    assert (m["phone"], m["face"]) == (False, False)
    assert m["state"] == "Asleep" and m["started_at"] == datetime(2026, 11, 2, 10, 0).timestamp()


def test_every_spoken_turns_heard_line_becomes_a_voice_point():  # #922
    m = feed.new_metrics()
    heard = ("arvex.assistant: Heard: speech 2.4 s, mic peak 0.21, mic average 0.06, room 0.011, confidence {}, "
             "model base.en")
    feed.measure(m, line("10:00:00", "INFO", heard.format("0.83")), 1.0)
    feed.measure(m, line("10:00:01", "INFO", heard.format("n/a")), 2.0)  # speech to text failed or wasn't scored
    feed.measure(m, line("10:00:02", "DEBUG", "arvex.assistant: Transcript: 'speech 2.4 s'"), 3.0)  # words: no point
    assert m["voice"] == [[1.0, 2.4, 0.21, 0.06, 0.011, 0.83], [2.0, 2.4, 0.21, 0.06, 0.011, None]]
    assert m["heard"] == [] and m["state"] is None  # not a "Did you mean...?" check
    for k in range(feed.KEEP + 5):
        feed.measure(m, line("10:00:03", "INFO", heard.format("0.50")), 10.0 + k)
    assert len(m["voice"]) == feed.KEEP and m["voice"][-1][0] == 10.0 + feed.KEEP + 4


def test_problems_are_found_with_their_log_times(tmp_path):
    root = make_root(tmp_path)
    _, events, _ = feed.read_log(root, NOW)
    kinds = [e["kind"] for e in events]
    assert kinds.count("EVENT") == 2  # the start and the phone drop
    assert "HEARD CHECKS" in kinds and "NO REPLY" in kinds and "SLOW" in kinds and "SELF CUT-OFF" in kinds
    assert "WARNING" in kinds and "FACE CLOSED" in kinds
    assert not any("failed to read a request" in e["line"] for e in events)
    crashes = [e for e in events if e["kind"] == "CRASH"]
    assert len(crashes) == 1 and "0xc0000005" in crashes[0]["line"]  # the October one is older than a day
    assert [e["at"] for e in events] == sorted(e["at"] for e in events)
    assert all(set(e) == {"at", "kind", "line"} for e in events)


def test_warning_lines_keep_no_words_after_the_first_colon():
    t = datetime(2026, 11, 2, 10, 0).timestamp()
    secret = "SECRET user words " * 20
    lines = [(t, line("10:00:00", "WARNING", f"arvex.brain: Bad arguments for tool x: {secret}")),
             (t + 1, line("10:00:01", "ERROR", "arvex.tts: " + "long " * 80)),
             (t + 2, line("10:00:02", "CRITICAL", f"weird shape {secret}"))]
    out = feed.find_problems(lines, t + 10)
    assert [e["kind"] for e in out] == ["WARNING", "ERROR", "ERROR"]
    assert out[0]["line"] == "2026-11-02 10:00:00,000 WARNING arvex.brain: Bad arguments for tool x"
    assert len(out[1]["line"]) == 160 and out[1]["line"].startswith("2026-11-02 10:00:01,000 ERROR")
    assert "SECRET" not in json.dumps(out)


def test_the_loop_survives_a_bad_round_but_one_shot_and_ctrl_c_do_not(tmp_path, monkeypatch, capsys):
    calls = []

    def run_once(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("bad shorts-settings.json")
        if len(calls) == 3:
            raise KeyboardInterrupt
        return {"health": {"running": False, "cpu": 1, "ram_free_gb": 1}, "events": []}
    monkeypatch.setattr(feed, "run_once", run_once)
    monkeypatch.setattr(feed.time, "sleep", lambda _: None)
    args = ["--root", str(tmp_path), "--out", str(tmp_path / "e.json"), "--no-videos"]
    try:
        feed.main(args + ["--loop", "5"])
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("Ctrl+C must stop the loop")
    assert len(calls) == 3  # the round after the ValueError still ran
    err = capsys.readouterr().err
    assert "ValueError" in err and "bad shorts-settings" not in err
    calls.clear()
    assert feed.main(args) == 1  # one-shot still reports the failure


def test_a_face_closed_by_going_to_sleep_is_not_a_problem():
    t = datetime(2026, 11, 2, 10, 0).timestamp()
    lines = [(t, "x arvex.assistant: Going to sleep"), (t + 2, "x arvex.server: Face disconnected (0 open)"),
             (t + 30, "x arvex.assistant: Waking up")]
    assert feed.find_problems(lines, t + 60) == []


def test_closed_arvex_and_a_finished_reply_set_the_state():
    m = feed.new_metrics()
    feed.measure(m, "Turn timing (from the end of your pause): text 1.0 s, reply 2.0 s, voice 3.0 s", NOW - 60)
    feed.finish_state(m, True, NOW)
    assert m["state"] == "Awake"
    feed.finish_state(m, False, NOW)
    assert m["state"] == "Closed" and [s[1] for s in m["states"]] == ["Speaking", "Awake", "Closed"]


def test_spend_counts_api_dollars_only(tmp_path):
    root = make_root(tmp_path)
    credit = tmp_path / "credit.json"
    s = feed.read_spend(root / "data" / "usage.jsonl", credit, datetime(2026, 11, 2, 15, 0).astimezone().timestamp())
    assert s["answers_today"] == 2 and s["today"] == 0.12 and s["month"] == 0.62
    assert [round(v, 2) for _, v in s["series"]] == [0.05, 0.12]
    assert s["by_kind"] == [["chat · m", 2, 0.12]] and "left" not in s
    credit.write_text(json.dumps({"balance_usd": 20.0, "as_of": "2026-11-02T00:00:00+11:00"}), encoding="utf-8")
    s = feed.read_spend(root / "data" / "usage.jsonl", credit, datetime(2026, 11, 2, 15, 0).astimezone().timestamp())
    assert s["left"] == 19.88 and s["start"] == 20.0
    assert feed.read_spend(tmp_path / "missing.jsonl", credit, NOW) is None


def test_build_keeps_the_old_vitals_and_matches_the_old_pages_shape(tmp_path):
    root = make_root(tmp_path)
    out = tmp_path / "www" / "office" / "bugs" / "events.json"
    out.parent.mkdir(parents=True)
    out.write_text(json.dumps({"health": {"vitals": [[NOW - 60, 10.0, 5.0, 0.0]]}}), encoding="utf-8")
    data = feed.build(root, out, NOW, FakePsutil(), sample=0, sleep=no_sleep)
    assert set(data) == {"host", "beat", "health", "metrics", "spend", "events"}
    assert set(data["health"]) == {"running", "ram_free_gb", "ram_total_gb", "cpu", "vitals"}
    assert data["health"]["vitals"][0] == [NOW - 60, 10.0, 5.0, 0.0] and len(data["health"]["vitals"]) == 2
    assert data["metrics"]["state"] == "Closed"  # the fake PC has no ARVEX running
    feed.write_atomic(out, data)
    assert json.loads(out.read_text(encoding="utf-8"))["beat"] == NOW
    assert not list(out.parent.glob("*.tmp"))


def test_an_empty_pc_writes_empty_sections_not_made_up_ones(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    data = feed.build(root, tmp_path / "events.json", NOW, FakePsutil(), sample=0, sleep=no_sleep)
    assert data["metrics"]["turns"] == [] and data["events"] == [] and data["spend"] is None


# ---- videos -----------------------------------------------------------------------------------------------------

def short(root: Path, name: str, **files) -> Path:
    folder = root / "data" / "youtube" / "shorts" / name
    folder.mkdir(parents=True)
    for fname, body in files.items():
        (folder / fname.replace("_json", ".json").replace("_mp4", ".mp4")).write_text(
            body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return folder


def test_videos_without_any_shorts_show_the_slots_and_nothing_else(tmp_path):
    v = feed.read_videos(tmp_path, datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc))
    assert v["shorts_folder"] is False and v["uploads"] == 0 and v["latest"] is None and v["stats"] is None
    assert [(c["id"], c["slots"], c["published"], c["views"]) for c in v["channels"]] == [
        ("nova", ["11:00"], 0, None), ("byte", ["12:00"], 0, None), ("revo", ["11:00", "18:00"], 0, None)]


def test_videos_count_uploads_views_and_read_the_latest_shorts_steps(tmp_path):
    now = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
    shorts = tmp_path / "data" / "youtube" / "shorts"
    short(tmp_path, "2026-10-30-old", script_json={"topic": "old", "channel": "nova"}, short_mp4="x",
          review_json={"status": "approved"}, uploaded_json={"publish_at": "2026-10-31T11:00+11:00"})
    short(tmp_path, "2026-11-01-engine", script_json={"topic": "Why engines knock", "channel": "revo"},
          storyboard_json={}, short_mp4="x", review_json={"status": "draft"})
    (shorts / "notes.txt").write_text("not a folder", encoding="utf-8")
    uploads = [
        {"video_id": "a", "channel": "revo", "publish_at": "2026-10-29T11:00+11:00",
         "uploaded_at": "2026-10-28T01:00:00+00:00"},
        {"video_id": "b", "channel": "revo", "publish_at": "2026-11-05T18:00+11:00",
         "uploaded_at": "2026-11-01T01:00:00+00:00"},
        {"video_id": "c", "channel": "nova", "publish_at": "2026-10-31T11:00+11:00",
         "uploaded_at": "2026-10-30T01:00:00+00:00"},
    ]
    (shorts / "uploaded.jsonl").write_text("\n".join(json.dumps(u) for u in uploads) + "\n{bad\n", encoding="utf-8")
    (shorts.parent / "shorts-settings.json").write_text(json.dumps({"version": 1, "slots": {"nova": "13:00"}}),
                                                        encoding="utf-8")
    (shorts.parent / "insights.json").write_text(json.dumps({"generated": "2026-11-01", "best": [
        {"video_id": "a", "title": "Knock", "views": 1100}, {"video_id": "c", "title": "Tips", "views": 24}],
        "worst": [{"video_id": "a", "title": "Knock", "views": 1100}]}), encoding="utf-8")
    v = feed.read_videos(tmp_path, now)
    ch = {c["id"]: c for c in v["channels"]}
    assert (ch["revo"]["published"], ch["revo"]["scheduled"], ch["revo"]["views"]) == (1, 1, 1100)
    assert ch["revo"]["next_publish"] == "2026-11-05T18:00+11:00"
    assert ch["revo"]["last_upload"] == "2026-11-01T01:00:00+00:00"
    assert (ch["nova"]["slots"], ch["nova"]["published"], ch["nova"]["views"]) == (["13:00"], 1, 24)
    assert (ch["byte"]["published"], ch["byte"]["last_upload"], ch["byte"]["views"]) == (0, None, None)
    assert v["uploads"] == 3 and len(v["recent"]) == 3 and v["stats"]["generated"] == "2026-11-01"
    latest = v["latest"]
    assert latest["folder"] == "2026-11-01-engine" and latest["channel"] == "revo"
    states = {k: s["state"] for k, s in latest["steps"].items()}
    assert list(states) == list(feed.STEPS)
    assert states == {"idea": "done", "script": "done", "video": "done", "approve": "waiting", "youtube": "todo",
                      "instagram": "untracked", "tiktok": "untracked", "pin": "untracked", "caption": "untracked",
                      "linkcheck": "untracked", "verify": "untracked"}
    assert latest["steps"]["idea"]["note"] == "Why engines knock"


def test_step_states_follow_the_files(tmp_path):
    now = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
    board = short(tmp_path, "a", storyboard_json={})
    assert feed.short_steps(board, now)["script"]["state"] == "todo"
    assert feed.short_steps(board, now)["video"]["note"] == "storyboard waiting for your OK"
    ok = short(tmp_path, "b", script_json={}, storyboard_json={}, storyboard_ok_json={})
    s = feed.short_steps(ok, now)
    assert (s["video"]["state"], s["approve"]["state"]) == ("waiting", "todo")
    up = short(tmp_path, "c", script_json={}, short_mp4="x", review_json={"status": "approved"}, uploading_json={})
    s = feed.short_steps(up, now)
    assert (s["approve"]["state"], s["youtube"]["state"]) == ("done", "working")
    done = short(tmp_path, "d", script_json={}, short_mp4="x", review_json={"status": "approved"},
                 uploaded_json={"publish_at": "2026-11-01T11:00+11:00"})
    assert feed.short_steps(done, now)["youtube"] == {"state": "done", "note": "public since 2026-11-01T11:00+11:00"}


def test_main_writes_both_files_once(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    out = tmp_path / "www" / "office" / "bugs" / "events.json"
    monkeypatch.setattr(feed, "read_health", lambda prev, now, *a, **k: {
        "running": False, "ram_free_gb": 1.0, "ram_total_gb": 32, "cpu": 5.0, "vitals": [[now, 5.0, 1.0, 0.0]]})
    assert feed.main(["--root", str(root), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["health"]["cpu"] == 5.0
    videos = json.loads((tmp_path / "www" / "office" / "videos.json").read_text(encoding="utf-8"))
    assert len(videos["channels"]) == 3
    assert feed.main(["--root", str(root), "--out", str(tmp_path / "o2" / "events.json"), "--no-videos"]) == 0
    assert not (tmp_path / "videos.json").exists()


def test_videos_fall_back_to_what_youtube_shows_when_the_upload_log_is_elsewhere(tmp_path):
    now = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)
    seen = {"revo": [{"published": "2026-10-28T12:17:06+00:00", "views": 1248}]}
    data = feed.read_videos(tmp_path, now, seen)
    revo = next(c for c in data["channels"] if c["id"] == "revo")
    assert (revo["published"], revo["views"], revo["last_upload"]) == (1, 1248, "2026-10-28T12:17:06+00:00")
    assert data["public_feed"] is True and data["recent"][0]["channel"] == "revo"


def test_youtube_is_asked_once_an_hour_and_a_failed_read_keeps_the_last_counts(tmp_path):
    cache, calls = tmp_path / "public.json", []
    now = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)

    def fetch(yt_id):
        calls.append(yt_id)
        return [{"published": "2026-10-28T12:17:06+00:00", "views": 5}]

    first = feed.public_videos(cache, now, fetch)
    assert first["revo"][0]["views"] == 5 and len(calls) == 3
    assert feed.public_videos(cache, now + timedelta(minutes=5), fetch) == first and len(calls) == 3

    def broken(yt_id):
        raise OSError("no network")

    assert feed.public_videos(cache, now + timedelta(hours=2), broken) == first


def test_a_failed_youtube_read_waits_ten_minutes_before_the_next_try(tmp_path):
    cache, calls = tmp_path / "public.json", []
    now = datetime(2026, 11, 5, 1, tzinfo=timezone.utc)

    def broken(yt_id):
        calls.append(yt_id)
        raise OSError("no network")

    assert feed.public_videos(cache, now, broken) == {}
    feed.public_videos(cache, now + timedelta(minutes=5), broken)
    assert len(calls) == 1
    feed.public_videos(cache, now + timedelta(minutes=11), broken)
    assert len(calls) == 2


def test_phone_events_sit_with_the_pc_lines_at_the_time_they_happened(tmp_path):
    phone = "arvex.phone: [phone] "
    log = [
        line("10:00:00", "INFO", TURN + "text 1.0 s, reply 2.0 s, voice 3.0 s"),
        line("10:00:01", "WARNING", phone + "audio interrupted audio-session (phone 10.00.00.700)"),
        line("10:00:02", "INFO", phone + "audio session back (phone 10.00.01.900)"),
        line("10:00:05", "WARNING", "arvex.tts: Edge TTS slow"),
        # sent on reconnect: it happened 4.5 s before it was logged, so before the TTS warning
        line("10:00:06", "WARNING", phone + "socket reconnect code 1006 offline 3.0 s (phone 10.00.01.400, "
                                            "queued 4.5 s)"),
        line("10:00:07", "INFO", "arvex.brain: a PC line quoting [phone] audio start (phone 10.00.07.000)"),
        line("10:00:08", "INFO", phone + "audio start ERROR (phone 10.00.08.000)"),  # a free-text reason
        line("10:00:09", "WARNING", "arvex.phone: [phone] events muted (over 300 in 10 min)"),
    ]
    _, events, _ = feed.read_log(make_root(tmp_path, log), NOW)
    events = [e for e in events if e["kind"] != "CRASH"]
    assert [(e["kind"], e["line"][24:]) for e in events] == [
        ("WARNING", "WARNING arvex.phone: [phone] audio interrupted audio-session (phone 10.00.00.700)"),
        ("WARNING", "WARNING arvex.phone: [phone] socket reconnect code 1006 offline 3.0 s (phone 10.00.01.400, "
                    "queued 4.5 s)"),
        ("PHONE", "INFO  arvex.phone: [phone] audio session back (phone 10.00.01.900)"),
        ("WARNING", "WARNING arvex.tts: Edge TTS slow"),
        ("PHONE", "INFO  arvex.phone: [phone] audio start ERROR (phone 10.00.08.000)"),
        ("WARNING", "WARNING arvex.phone: [phone] events muted (over 300 in 10 min)"),
    ]
    assert events[1]["at"] == datetime(2026, 11, 2, 10, 0, 1, 500000).timestamp()


def test_an_evening_of_phone_audio_does_not_push_a_morning_error_off_the_bug_watch(tmp_path):
    log = [line("08:00:00", "ERROR", "arvex.tts: Edge TTS failed")]
    log += [line(f"{12 + i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}", "INFO",
                 f"arvex.phone: [phone] audio start (phone 12.00.00.{i % 1000:03d})") for i in range(400)]
    _, events, _ = feed.read_log(make_root(tmp_path, log), NOW)
    assert [e["kind"] for e in events if e["kind"] not in ("PHONE", "CRASH")] == ["ERROR"]
    phone = [e for e in events if e["kind"] == "PHONE"]
    assert len(phone) == feed.PHONE_KEEP and phone[-1]["line"].endswith("(phone 12.00.00.399)")  # the newest
    assert events == sorted(events, key=lambda e: e["at"])
