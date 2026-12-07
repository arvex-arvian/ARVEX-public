"""The keep-warm script (#1121) with a fake schtasks, a fake post and a fake clock: nothing is started or sent."""

import email.message
import io
import json
import subprocess
import sys
import urllib.request
import urllib.response
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.office_checks import Problem
from arvex.watch.rc_warm import BEAT_FILE, SESSION_TASK, SETTING_FILE, TIMING_LOG, rc_results, read_beat, save_setting
from scripts import rc_keepwarm, rc_timing_hook
from scripts.rc_keepwarm import Clock, Setup, beat_url, is_running, laptop_name, run_once, switch_from

NOW = datetime(2026, 11, 9, 1, 0, tzinfo=timezone.utc)
TOKEN = "sentinel-beat-token-do-not-print"
URL = "https://dilshan.example.ts.net:8443"
RUNNING_ROW = f'"\\{SESSION_TASK}","N/A","Running"\n'
READY_ROW = f'"\\{SESSION_TASK}","N/A","Ready"\n'


class FakeTasks:
    """schtasks as Windows answers it. `up_after` queries after a start, the session shows Running. `/End` stops it
    when `end_ok`, unless `end_hangs` (it says SUCCESS but the task keeps running)."""

    def __init__(self, running=False, start_ok=True, up_after=1, query_fails=False, end_ok=True, end_hangs=False):
        self.running = running
        self.start_ok = start_ok
        self.up_after = up_after
        self.query_fails = query_fails
        self.end_ok = end_ok
        self.end_hangs = end_hangs
        self.calls = []
        self._queries_since_start = None

    def __call__(self, args):
        self.calls.append(args)
        if args[0] == "/End":
            assert args == ["/End", "/TN", SESSION_TASK]  # never any other task
            if self.end_ok and not self.end_hangs:
                self.running = False
            return (0, "SUCCESS") if self.end_ok else (1, "")
        if args[0] == "/Run":
            assert args == ["/Run", "/TN", SESSION_TASK]  # never any other task
            if self.start_ok:
                self._queries_since_start = 0
            return (0, "SUCCESS") if self.start_ok else (1, "")
        assert args[:3] == ["/Query", "/TN", SESSION_TASK]
        if self.query_fails:
            return None
        if self._queries_since_start is not None:
            self._queries_since_start += 1
            if self.up_after is not None and self._queries_since_start >= self.up_after:
                self.running = True
        return 0, RUNNING_ROW if self.running else READY_ROW

    @property
    def starts(self):
        return sum(1 for a in self.calls if a[0] == "/Run")

    @property
    def ends(self):
        return sum(1 for a in self.calls if a[0] == "/End")


class FakeClock(Clock):
    def __init__(self):
        self.t = 100.0
        self.at = NOW
        super().__init__(now=lambda: self.at, mono=lambda: self.t, sleep=self._sleep)

    def _sleep(self, seconds):
        self.t += seconds


class FakePost:
    def __init__(self, reply=b'{"keepwarm": "on"}'):
        self.reply = reply
        self.sent = []

    def __call__(self, url, body, token):
        self.sent.append((url, json.loads(body), token))
        return self.reply


def run(tmp_path, tasks, laptop="DILSHAN", env="", post=None, clock=None, dry_run=False, url=URL, token=TOKEN,
        hooked=False):
    return run_once(laptop=laptop, data=tmp_path, env_switch=env, url=url, token=token, dry_run=dry_run,
                    schtasks=tasks, post=post or FakePost(), clock=clock or FakeClock(), hooked=hooked)


def beat(tmp_path):
    return read_beat(tmp_path / BEAT_FILE)


def test_a_running_session_is_left_alone(tmp_path):
    tasks = FakeTasks(running=True)
    out = run(tmp_path, tasks)
    assert tasks.starts == 0 and out == "DILSHAN: running"
    assert beat(tmp_path).status == "alive"


def test_a_gone_session_is_started_and_timed(tmp_path):
    tasks, clock = FakeTasks(up_after=3), FakeClock()
    out = run(tmp_path, tasks, clock=clock)
    assert tasks.starts == 1 and "restarted in 4.0 s" in out
    assert (beat(tmp_path).status, beat(tmp_path).fails) == ("restarted", 0)
    log = (tmp_path / TIMING_LOG).read_text()
    assert log.startswith("rc_restart laptop=DILSHAN at=2026-11-09T01:00:00Z took_s=4.0")


def test_a_failed_query_counts_as_gone(tmp_path):
    tasks = FakeTasks(query_fails=True)
    run(tmp_path, tasks)
    assert tasks.starts == 1 and beat(tmp_path).status == "failed"  # started, but never seen running


def test_two_failed_starts_then_one_try_every_ten_minutes(tmp_path):
    tasks, clock = FakeTasks(start_ok=False), FakeClock()
    assert "start failed" in run(tmp_path, tasks, clock=clock)
    clock.at += timedelta(minutes=1)
    run(tmp_path, tasks, clock=clock)
    assert (beat(tmp_path).status, beat(tmp_path).fails, tasks.starts) == ("failed", 2, 2)
    clock.at += timedelta(minutes=1)
    assert "next try within 10 minutes" in run(tmp_path, tasks, clock=clock)
    assert tasks.starts == 2 and beat(tmp_path).fails == 2
    clock.at += timedelta(minutes=10)
    run(tmp_path, tasks, clock=clock)
    assert tasks.starts == 3 and beat(tmp_path).fails == 3
    assert "result=failed" in (tmp_path / TIMING_LOG).read_text()


def test_a_session_that_comes_up_and_dies_each_minute_is_told_and_backs_off(tmp_path):
    clock, starts = FakeClock(), 0
    for _ in range(2):  # a fresh fake each run: Running once after /Run, gone again by the next run (expired login)
        tasks = FakeTasks(up_after=1)
        assert "restarted in" in run(tmp_path, tasks, laptop="PRIVATE", clock=clock)
        starts += tasks.starts
        clock.at += timedelta(minutes=1)
    tasks = FakeTasks(up_after=1)
    assert "next try within 10 minutes" in run(tmp_path, tasks, laptop="PRIVATE", clock=clock)
    assert (starts, tasks.starts) == (2, 0)
    assert (beat(tmp_path).status, beat(tmp_path).fails) == ("failed", 2)
    assert rc_results(beat(tmp_path), clock.at, True)["rc_failed:PRIVATE"] == Problem("rc_failed:PRIVATE", True, 2)


def test_a_start_that_never_shows_running_fails(tmp_path):
    tasks, clock = FakeTasks(up_after=None), FakeClock()
    assert "start failed" in run(tmp_path, tasks, clock=clock)
    assert clock.t - 100.0 <= rc_keepwarm.COME_UP_WITHIN + rc_keepwarm.POLL_EVERY  # it gave up in time


def test_the_env_switch_starts_nothing_and_asks_nothing(tmp_path):
    tasks = FakeTasks()
    out = run(tmp_path, tasks, env="off")
    assert tasks.calls == [] and "keep-warm off, started nothing" in out
    assert beat(tmp_path).status == "off"


def test_the_voice_switch_starts_nothing(tmp_path):
    save_setting(tmp_path / SETTING_FILE, False)
    tasks = FakeTasks()
    run(tmp_path, tasks)
    assert tasks.calls == [] and beat(tmp_path).status == "off"


def test_dry_run_starts_writes_and_posts_nothing(tmp_path):
    tasks, post = FakeTasks(), FakePost()
    out = run(tmp_path, tasks, laptop="PRIVATE", post=post, dry_run=True)
    assert "would start 'ARVEX RC session'" in out
    assert tasks.starts == 0 and post.sent == [] and list(tmp_path.iterdir()) == []
    out = run(tmp_path, FakeTasks(running=True), laptop="PRIVATE", post=post, dry_run=True)
    assert "wrote and posted nothing" in out and post.sent == [] and list(tmp_path.iterdir()) == []


def test_private_posts_its_beat_and_keeps_the_switch_it_gets_back(tmp_path):
    post = FakePost(b'{"keepwarm": "off"}')
    out = run(tmp_path, FakeTasks(running=True), laptop="PRIVATE", post=post)
    assert "post: sent, keep-warm off" in out and TOKEN not in out and "ts.net" not in out
    url, body, token = post.sent[0]
    assert (url, token, body["laptop"], body["status"]) == (URL, TOKEN, "PRIVATE", "alive")
    tasks = FakeTasks()
    run(tmp_path, tasks, laptop="PRIVATE", post=FakePost(b'{"keepwarm": "off"}'))
    assert tasks.calls == [] and beat(tmp_path).status == "off"  # the next run obeys it


def test_a_post_that_fails_keeps_the_old_switch(tmp_path):
    save_setting(tmp_path / SETTING_FILE, True)
    out = run(tmp_path, FakeTasks(running=True), laptop="PRIVATE", post=FakePost(None))
    assert "DILSHAN didn't take it" in out
    assert json.loads((tmp_path / SETTING_FILE).read_text())["on"] is True


def test_dilshan_never_posts_and_private_without_a_url_says_so(tmp_path):
    post = FakePost()
    run(tmp_path, FakeTasks(running=True), post=post)
    assert post.sent == []
    assert "post: not set up" in run(tmp_path, FakeTasks(running=True), laptop="PRIVATE", url="", post=post)
    assert post.sent == []


def test_a_beat_from_another_laptop_starts_the_count_afresh(tmp_path):
    (tmp_path / BEAT_FILE).write_text(json.dumps({"v": 1, "laptop": "PRIVATE", "at": "2026-11-09T00:59:00Z",
                                                  "status": "failed", "fails": 7, "since": "2026-11-09T00:00:00Z",
                                                  "tried": "2026-11-09T00:59:00Z"}))
    tasks = FakeTasks(start_ok=False)
    run(tmp_path, tasks)
    assert tasks.starts == 1 and (beat(tmp_path).laptop, beat(tmp_path).fails) == ("DILSHAN", 1)


def test_is_running_reads_the_status_column_only():
    assert is_running(lambda a: (0, RUNNING_ROW))
    assert not is_running(lambda a: (0, READY_ROW))
    assert not is_running(lambda a: (1, RUNNING_ROW))  # schtasks said it failed
    assert not is_running(lambda a: None)
    assert not is_running(lambda a: (0, '"Running","N/A"\n'))


def test_only_the_two_laptops_may_run_it():
    assert laptop_name(" private ") == "PRIVATE"
    for name in ("", None, "OTHER-PC"):
        with pytest.raises(Setup):
            laptop_name(name)


@pytest.mark.parametrize("url", ["http://dilshan.example.ts.net", "https://evil.example.com",
                                 "https://dilshan.example.ts.net/elsewhere", "https://dilshan.example.ts.net:99999"])
def test_the_token_only_goes_to_a_tailnet_https_address(url):
    with pytest.raises(Setup):
        beat_url(url)


def test_a_good_address_is_kept():
    assert beat_url(f" {URL}/ ") == f"{URL}/"


class Redirecting(urllib.request.BaseHandler):
    """Answers every https request in place of the network: DILSHAN's address redirects, anything else is 200."""

    handler_order = 100  # before the real HTTPSHandler

    def __init__(self):
        self.seen = []

    def https_open(self, req):
        self.seen.append((req.full_url, req.get_header("Authorization")))
        headers = email.message.Message()
        if "elsewhere" in req.full_url:
            reply = urllib.response.addinfourl(io.BytesIO(b'{"keepwarm": "on"}'), headers, req.full_url, 200)
        else:
            headers["Location"] = "https://elsewhere.example.com/api/rc/beat"
            reply = urllib.response.addinfourl(io.BytesIO(b""), headers, req.full_url, 302)
        reply.msg = "OK" if reply.code == 200 else "Found"  # urllib's error check reads it
        return reply


def test_a_redirect_is_not_followed_so_the_token_stays_put(monkeypatch):
    fake, build = Redirecting(), urllib.request.build_opener
    monkeypatch.setattr(rc_keepwarm.urllib.request, "build_opener", lambda *handlers: build(*handlers, fake))
    assert rc_keepwarm.post_beat(URL, b"{}", TOKEN) is None  # "DILSHAN didn't take it"
    assert fake.seen == [(f"{URL}/api/rc/beat", f"Bearer {TOKEN}")]  # never sent on to the new host


def test_only_on_or_off_is_taken_from_the_reply():
    assert switch_from(b'{"keepwarm": "on"}') is True
    assert switch_from(b'{"keepwarm": "off"}') is False
    for reply in (None, b"", b"oops", b'{"keepwarm": "maybe"}', b'["off"]', b'{"keepwarm": false}'):
        assert switch_from(reply) is None


def test_main_refuses_a_pc_that_isnt_a_laptop(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(rc_keepwarm, "load_env_file", lambda path: None)
    monkeypatch.setenv("COMPUTERNAME", "SOMEONE-ELSE")
    assert rc_keepwarm.main(["--data-dir", str(tmp_path)]) == 2
    assert "isn't one of DILSHAN, PRIVATE" in capsys.readouterr().out


def test_main_never_prints_the_token_or_address(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(rc_keepwarm, "load_env_file", lambda path: None)
    monkeypatch.setattr(rc_keepwarm, "run_schtasks", lambda args: None)
    monkeypatch.setattr(rc_keepwarm, "post_beat", lambda url, body, token: None)
    monkeypatch.setenv("COMPUTERNAME", "PRIVATE")
    monkeypatch.setenv("ARVEX_RC_BEAT_TOKEN", TOKEN)
    monkeypatch.setenv("ARVEX_RC_BEAT_URL", "http://not-safe.example.com")
    assert rc_keepwarm.main(["--data-dir", str(tmp_path), "--dry-run"]) == 2
    out = capsys.readouterr().out
    assert TOKEN not in out and "not-safe" not in out


# -- the timing hook

def test_the_hook_line_has_the_laptop_and_time_only():
    assert rc_timing_hook.line("private", NOW) == "rc_timing laptop=PRIVATE accepted_at=2026-11-09T01:00:00.000000Z"
    assert rc_timing_hook.line("bad name; rm", NOW).startswith("rc_timing laptop=unknown ")
    assert rc_timing_hook.line("private", NOW, "done") == "rc_timing laptop=PRIVATE done_at=2026-11-09T01:00:00.000000Z"


def test_only_exactly_event_done_is_the_stop_line():
    assert rc_timing_hook.event_from(["--event", "done"]) == "done"
    for argv in ([], ["--event"], ["--event", "accepted"], ["--event", "done", "x"], ["done"]):
        assert rc_timing_hook.event_from(argv) == "accepted"


def test_the_stop_hook_logs_done_and_prints_nothing(tmp_path):
    script = tmp_path / "scripts" / "rc_timing_hook.py"
    script.parent.mkdir()
    script.write_text(open(rc_timing_hook.__file__, encoding="utf-8").read(), encoding="utf-8")
    stop = json.dumps({"hook_event_name": "Stop", "last_assistant_message": "secret reply"})
    done = subprocess.run([sys.executable, "-I", str(script), "--event", "done"], input=stop, capture_output=True,
                          text=True, timeout=30, env={"COMPUTERNAME": "PRIVATE"})
    assert done.returncode == 0 and done.stdout == "" and done.stderr == ""  # can never block or steer the session
    log = (tmp_path / "data" / "rc_timing.log").read_text(encoding="utf-8")
    assert log.startswith("rc_timing laptop=PRIVATE done_at=") and "secret" not in log


def test_the_hook_never_keeps_the_prompt_and_prints_nothing(tmp_path):
    script = tmp_path / "scripts" / "rc_timing_hook.py"
    script.parent.mkdir()
    script.write_text(open(rc_timing_hook.__file__, encoding="utf-8").read(), encoding="utf-8")
    prompt = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "secret plans for tuesday"})
    done = subprocess.run([sys.executable, "-I", str(script)], input=prompt, capture_output=True, text=True,
                          timeout=30, env={"COMPUTERNAME": "PRIVATE"})
    assert done.returncode == 0 and done.stdout == "" and done.stderr == ""
    log = (tmp_path / "data" / "rc_timing.log").read_text()
    assert log.startswith("rc_timing laptop=PRIVATE accepted_at=") and "secret" not in log


def test_the_hook_survives_a_folder_it_cant_write(tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.write_text("x")
    monkeypatch.setattr(rc_timing_hook, "LOG", blocked / "data" / "rc_timing.log")
    monkeypatch.setattr(sys, "stdin", None)
    assert rc_timing_hook.main() == 0
