"""The keep-warm idle refresh (#1835) with a fake schtasks, a fake clock and a timing log in tmp_path. Nothing is
started, ended or sent, and no prompt ever goes into the session."""

import json
from datetime import timedelta

from arvex.notify import Urgency
from arvex.watch.rc_warm import BEAT_FILE, SESSION_TASK, SETTING_FILE, TIMING_LOG, read_beat, save_setting
from scripts import rc_keepwarm
from scripts.office_alarm import rc_check
from scripts.rc_keepwarm import read_tail
from tests.test_office_rccheck import FakeNtfy
from tests.test_rc_keepwarm import NOW, TOKEN, FakeClock, FakePost, FakeTasks, run


def log(tmp_path, *lines):
    with (tmp_path / TIMING_LOG).open("a", encoding="utf-8", newline="\n") as f:
        for line in lines:
            f.write(line + "\n")


def done(minutes, laptop="DILSHAN"):
    return f"rc_timing laptop={laptop} done_at={(NOW - timedelta(minutes=minutes)):%Y-%m-%dT%H:%M:%S.%fZ}"


def accepted(minutes, laptop="DILSHAN"):
    return f"rc_timing laptop={laptop} accepted_at={(NOW - timedelta(minutes=minutes)):%Y-%m-%dT%H:%M:%S.%fZ}"


def go(tmp_path, tasks, clock=None, hooked=True, **kw):
    return run(tmp_path, tasks, clock=clock, hooked=hooked, **kw)


def beat(tmp_path):
    return read_beat(tmp_path / BEAT_FILE)


def test_a_running_session_idle_40_minutes_is_ended_and_started_once(tmp_path):
    log(tmp_path, accepted(42), done(41))
    tasks, clock = FakeTasks(running=True), FakeClock()
    out = go(tmp_path, tasks, clock)
    assert "idle 41 min, refreshed in" in out
    assert [a[0] for a in tasks.calls if a[0] != "/Query"] == ["/End", "/Run"]  # one of each, the one task only
    assert all(a[2] == SESSION_TASK for a in tasks.calls)
    assert (beat(tmp_path).status, beat(tmp_path).fails) == ("restarted", 0)
    assert "why=idle" in (tmp_path / TIMING_LOG).read_text(encoding="utf-8")
    clock.at += timedelta(minutes=1)
    tasks = FakeTasks(running=True)
    assert go(tmp_path, tasks, clock) == "DILSHAN: running"  # the restart is activity: not again
    assert tasks.ends == 0 and beat(tmp_path).status == "alive"


def test_an_answered_session_is_alive_and_nothing_is_restarted_or_pushed(tmp_path):
    log(tmp_path, accepted(6), done(5))
    tasks = FakeTasks(running=True)
    assert go(tmp_path, tasks) == "DILSHAN: running"
    assert tasks.ends == tasks.starts == 0
    assert (beat(tmp_path).status, beat(tmp_path).answered_at) == ("alive", NOW - timedelta(minutes=5))


def test_a_reply_still_being_written_is_never_ended(tmp_path):
    log(tmp_path, done(100), accepted(90))  # a long job, taken 90 minutes ago and not finished
    tasks = FakeTasks(running=True)
    assert go(tmp_path, tasks) == "DILSHAN: running" and tasks.ends == 0


def test_without_the_timing_hooks_nothing_is_refreshed(tmp_path):
    log(tmp_path, f"rc_restart laptop=DILSHAN at={(NOW - timedelta(hours=5)):%Y-%m-%dT%H:%M:%SZ} took_s=2.0")
    tasks = FakeTasks(running=True)
    assert go(tmp_path, tasks, hooked=False) == "DILSHAN: running" and tasks.ends == 0
    assert "timing hooks not installed, no refresh" in go(tmp_path, tasks, hooked=False, dry_run=True)


def test_keep_warm_off_by_env_or_voice_ends_nothing(tmp_path):
    log(tmp_path, done(300))
    tasks = FakeTasks(running=True)
    go(tmp_path, tasks, env="off")
    assert tasks.calls == [] and beat(tmp_path).status == "off"
    save_setting(tmp_path / SETTING_FILE, False)
    go(tmp_path, tasks)
    assert tasks.calls == []


def test_dry_run_says_when_the_refresh_is_due_and_does_nothing(tmp_path):
    log(tmp_path, done(37))
    tasks, post = FakeTasks(running=True), FakePost()
    out = go(tmp_path, tasks, laptop="DILSHAN", post=post, dry_run=True)
    assert out == "DILSHAN: running, idle 37 min, refresh due in 3 min; dry run, wrote and posted nothing"
    log(tmp_path, accepted(1))
    assert "turn open, no refresh" in go(tmp_path, tasks, dry_run=True)
    (tmp_path / TIMING_LOG).write_text(done(50) + "\n", encoding="utf-8", newline="\n")
    out = go(tmp_path, tasks, dry_run=True)
    assert out == f"DILSHAN: idle 50 min; dry run, would end and start '{SESSION_TASK}'"
    assert tasks.ends == tasks.starts == 0 and post.sent == []
    assert sorted(p.name for p in tmp_path.iterdir()) == [TIMING_LOG]  # wrote nothing


def test_an_end_that_leaves_it_running_is_parked_without_a_second_copy(tmp_path):
    log(tmp_path, done(60))
    tasks, clock = FakeTasks(running=True, end_hangs=True), FakeClock()
    assert "idle 60 min, refresh failed" in go(tmp_path, tasks, clock)
    assert (tasks.ends, tasks.starts) == (1, 0)  # never /Run while the old one still runs
    assert clock.t - 100.0 <= rc_keepwarm.END_WITHIN + rc_keepwarm.POLL_EVERY
    assert (beat(tmp_path).status, beat(tmp_path).fails) == ("parked", 1)
    assert "result=failed why=idle" in (tmp_path / TIMING_LOG).read_text(encoding="utf-8")


async def test_two_failed_refreshes_push_rc_parked_once_an_hour_then_back_to_normal(tmp_path):
    log(tmp_path, done(60))
    clock, ntfy = FakeClock(), FakeNtfy()

    async def alarm(minutes):
        clock.at += timedelta(minutes=minutes)
        return await rc_check(state_path=tmp_path / "office_rccheck.json", beat_path=tmp_path / BEAT_FILE,
                              setting_path=tmp_path / SETTING_FILE, env_switch="", now=clock.at, channel=ntfy)

    for _ in range(2):
        go(tmp_path, FakeTasks(running=True, end_ok=False), clock)
        await alarm(0)
        clock.at += timedelta(minutes=1)
    assert (beat(tmp_path).status, beat(tmp_path).fails) == ("parked", 2)
    assert len(ntfy.sent) == 1 and ntfy.sent[0][1] is Urgency.NORMAL and "PRIVATE" not in ntfy.sent[0][0]
    assert "DILSHAN's Remote Control session is idle and couldn't be refreshed (2 tries)" in ntfy.sent[0][0]
    for _ in range(8):  # keep-warm and the alarm every minute, inside the backoff
        tasks = FakeTasks(running=True, end_ok=False)
        assert "not refreshed after 2 tries" in go(tmp_path, tasks, clock) and tasks.ends == 0
        await alarm(1)
    assert len(ntfy.sent) == 1  # once in the hour
    clock.at += timedelta(minutes=1)
    assert "refreshed in" in go(tmp_path, FakeTasks(running=True), clock)
    await alarm(0)  # the alarm lands in the minute the beat says `restarted`: it came up, so nothing urgent
    assert all(urgency is Urgency.NORMAL for _, urgency in ntfy.sent[1:])
    assert not any("couldn't be restarted" in text for text, _ in ntfy.sent)
    clock.at += timedelta(minutes=1)
    go(tmp_path, FakeTasks(running=True), clock)
    assert beat(tmp_path).status == "alive"
    await alarm(0)
    assert len(ntfy.sent) == 2 and ntfy.sent[1][0].startswith("Back to normal: DILSHAN's")


def test_the_beat_and_the_log_hold_no_prompt_token_or_path(tmp_path):
    log(tmp_path, accepted(61, "PRIVATE"), done(60, "PRIVATE"))
    post = FakePost()
    out = go(tmp_path, FakeTasks(running=True), laptop="PRIVATE", post=post)
    texts = [out, (tmp_path / BEAT_FILE).read_text(encoding="utf-8"), (tmp_path / TIMING_LOG).read_text("utf-8"),
             json.dumps(post.sent[0][1])]
    for text in texts:
        assert TOKEN not in text and "\\" not in text and str(tmp_path) not in text and "ts.net" not in text
    assert set(post.sent[0][1]) == {"v", "laptop", "at", "status", "fails", "since", "tried", "answered_at"}


def test_the_tail_reads_the_end_and_tops_up_from_the_moved_log(tmp_path):
    path = tmp_path / TIMING_LOG
    path.with_name(TIMING_LOG + ".1").write_text("old line\n" * 10 + done(50) + "\n", encoding="utf-8", newline="\n")
    path.write_text(accepted(51) + "\n", encoding="utf-8", newline="\n")
    tail = read_tail(path, size=200)
    assert tail.endswith(accepted(51) + "\n") and done(50) in tail and len(tail.encode()) <= 200
    assert read_tail(tmp_path / "missing.log") == ""
