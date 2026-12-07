"""The autopilot routine (#973): slots, catch-up, saved state, holds and failures, on a fake clock."""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from datetime import time as dtime

import pytest

from arvex.autopilot import default_jobs
from arvex.autopilot.routine import (
    FRI,
    MAX_FAILURES,
    MON,
    WED,
    Daily,
    Hourly,
    Monthly,
    NotBuiltYet,
    Routine,
    RoutineJob,
    Weekly,
    paused_note,
)
from arvex.jobs import CANCELLED, FINISHED, JobManager
from arvex.pause import ToolPause


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Counter:
    """A job body that counts its runs; `fail` makes it raise, `gate` holds it until set."""

    def __init__(self, fail: bool = False) -> None:
        self.runs = 0
        self.fail = fail
        self.gate: asyncio.Event | None = None

    async def __call__(self) -> None:
        self.runs += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("private detail: /home/dilshan/secret.txt")


class Setup:
    def __init__(self, tmp_path, jobs, now=datetime(2026, 10, 27, 22, 15)):
        self.clock = Clock(now)
        self.pause = ToolPause()
        self.manager = JobManager(pause=self.pause)
        self.meeting = False
        self.budget = True
        self.notes: list[str] = []
        self.path = tmp_path / "autopilot" / "state.json"
        self.routine = self.make(jobs)

    def make(self, jobs) -> Routine:
        async def notify(text: str) -> None:
            self.notes.append(text)

        routine = Routine(jobs, self.path, clock=self.clock, runner=lambda: self.manager,
                          tools_paused=lambda: self.pause.paused, in_meeting=lambda: self.meeting,
                          budget_ok=lambda key: self.budget, notify=notify, on=True)
        routine.load()
        return routine

    async def settle(self) -> None:
        """Let every started job finish."""
        tasks = list(self.manager._tasks.values())
        if tasks:
            await asyncio.wait(tasks)

    async def step(self, to: datetime) -> None:
        self.clock.now = to
        await self.routine.tick()
        await self.settle()


# ---------------------------------------------------------------- schedules


def test_hourly_slots():
    s = Hourly()
    assert s.latest(datetime(2026, 10, 27, 22, 15)) == datetime(2026, 10, 27, 22, 0)
    assert s.after(datetime(2026, 10, 27, 22, 15)) == datetime(2026, 10, 27, 23, 0)
    assert s.after(datetime(2026, 10, 27, 23, 0)) == datetime(2026, 10, 28, 0, 0)


def test_daily_slots():
    s = Daily(dtime(7, 0))
    assert s.latest(datetime(2026, 10, 27, 6, 59)) == datetime(2026, 10, 26, 7, 0)
    assert s.latest(datetime(2026, 10, 27, 7, 0)) == datetime(2026, 10, 27, 7, 0)
    assert s.after(datetime(2026, 10, 27, 6, 59)) == datetime(2026, 10, 27, 7, 0)
    assert s.after(datetime(2026, 10, 27, 7, 0)) == datetime(2026, 10, 28, 7, 0)


def test_weekly_slots_default_to_monday_wednesday_friday():
    s = Weekly()
    assert s.days == (MON, WED, FRI) and s.times == 3
    tuesday = datetime(2026, 10, 27, 12, 0)  # 27 Oct 2026 is a Tuesday
    assert s.latest(tuesday) == datetime(2026, 10, 26, 9, 0)  # Monday
    assert s.after(tuesday) == datetime(2026, 10, 28, 9, 0)  # Wednesday
    saturday = datetime(2026, 10, 31, 12, 0)
    assert s.after(saturday) == datetime(2026, 11, 2, 9, 0)  # next Monday


def test_weekly_needs_real_days():
    with pytest.raises(ValueError):
        Weekly(days=())
    with pytest.raises(ValueError):
        Weekly(days=(7,))


def test_two_jobs_with_one_key_are_refused(tmp_path):
    with pytest.raises(ValueError):
        Routine([RoutineJob("a", Hourly()), RoutineJob("a", Hourly())], tmp_path / "s.json")


def test_job_names_and_labels():
    jobs = {j.key: j for j in default_jobs()}
    assert jobs["gig_check"].spoken == "the gig check"
    assert jobs["gig_check"].label == "autopilot gig check"
    assert jobs["short"].label == "autopilot Short"
    assert RoutineJob("test_job", Hourly()).spoken == "the test job"
    assert [k for k, j in jobs.items() if j.run is None] == []  # #974's four and #975's niche scan


# ---------------------------------------------------------------- running on schedule


async def test_hourly_job_runs_once_an_hour(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)], now=datetime(2026, 10, 27, 0, 5))
    t = s.clock.now
    for _ in range(24 * 6):  # every 10 minutes for a day
        await s.step(t)
        t += timedelta(minutes=10)
    assert body.runs == 24


async def test_daily_job_runs_once_a_day(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("daily", Daily(dtime(7, 0)), body)], now=datetime(2026, 10, 27, 7, 30))
    await s.step(s.clock.now)  # never ran: catches up on this morning's slot
    t = s.clock.now
    for _ in range(3 * 24 * 6):
        t += timedelta(minutes=10)
        await s.step(t)
    assert body.runs == 4  # the catch-up plus three more mornings


async def test_weekly_job_runs_three_times_a_week(tmp_path):
    body = Counter()
    started = []
    job = RoutineJob("weekly", Weekly(), body)
    s = Setup(tmp_path, [job], now=datetime(2026, 10, 26, 0, 0))  # a Monday, before 9 AM
    s.routine.state["weekly"].last_slot = datetime(2026, 10, 23, 9, 0)  # last Friday's ran
    t = s.clock.now
    for _ in range(7 * 24 * 6):
        await s.step(t)
        if s.routine.state["weekly"].last_run == t:
            started.append(t.weekday())
        t += timedelta(minutes=10)
    assert body.runs == 3
    assert started == [MON, WED, FRI]


async def test_catch_up_after_a_long_gap_runs_once(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)], now=datetime(2026, 10, 27, 20, 5))
    await s.step(s.clock.now)
    assert body.runs == 1
    await s.step(datetime(2026, 10, 28, 6, 30))  # the PC was off for ten hours
    assert body.runs == 2
    await s.step(datetime(2026, 10, 28, 6, 40))
    await s.step(datetime(2026, 10, 28, 6, 50))
    assert body.runs == 2


async def test_nothing_runs_while_off(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    s.routine.on = False
    assert await s.routine.tick() is None
    assert body.runs == 0


async def test_waits_for_the_job_manager(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    s.routine.runner = lambda: None  # ARVEX still starting
    assert await s.routine.tick() is None
    s.routine.runner = lambda: s.manager
    assert await s.routine.tick() is not None


# ---------------------------------------------------------------- saved state


async def test_restart_keeps_the_last_runs(tmp_path):
    body = Counter()
    jobs = [RoutineJob("hourly", Hourly(), body), RoutineJob("daily", Daily(dtime(7, 0)), body)]
    s = Setup(tmp_path, jobs, now=datetime(2026, 10, 27, 8, 5))
    await s.step(s.clock.now)
    await s.step(s.clock.now)
    assert body.runs == 2
    saved = json.loads(s.path.read_text(encoding="utf-8"))
    assert saved["jobs"]["hourly"]["last_run"] == "2026-10-27T08:05:00"
    assert saved["jobs"]["hourly"]["failures"] == 0

    s.routine = s.make(jobs)  # a restart in the same slot
    await s.step(datetime(2026, 10, 27, 8, 30))
    assert body.runs == 2
    await s.step(datetime(2026, 10, 27, 9, 0))  # the next hourly slot
    assert body.runs == 3


async def test_restart_keeps_the_failure_count(tmp_path):
    body = Counter(fail=True)
    jobs = [RoutineJob("hourly", Hourly(), body)]
    s = Setup(tmp_path, jobs, now=datetime(2026, 10, 27, 8, 5))
    await s.step(s.clock.now)
    s.routine = s.make(jobs)
    assert s.routine.state["hourly"].failures == 1


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"jobs": 3}', "\x00\xff"])
async def test_a_corrupt_state_file_counts_as_never_ran(tmp_path, caplog, content):
    body = Counter()
    s = Setup(tmp_path, [])
    s.path.parent.mkdir(parents=True)
    s.path.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        s.routine = s.make([RoutineJob("hourly", Hourly(), body)])
    assert "Autopilot state" in caplog.text
    await s.step(s.clock.now)
    assert body.runs == 1


async def test_one_broken_entry_leaves_the_others(tmp_path):
    body, other = Counter(), Counter()
    s = Setup(tmp_path, [])
    s.path.parent.mkdir(parents=True)
    s.path.write_text(json.dumps({"jobs": {
        "broken": {"last_slot": "yesterday-ish"},
        "fine": {"last_slot": "2026-10-27T22:00:00", "last_run": "2026-10-27T22:01:00", "failures": 1}}}),
        encoding="utf-8")
    s.routine = s.make([RoutineJob("broken", Hourly(), body), RoutineJob("fine", Hourly(), other)])
    assert s.routine.state["fine"].failures == 1
    await s.step(s.clock.now)
    await s.step(s.clock.now)
    assert body.runs == 1 and other.runs == 0


async def test_a_missing_state_file_is_fine(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    assert not s.path.exists()
    await s.step(s.clock.now)
    assert body.runs == 1 and s.path.exists()


async def test_a_state_file_that_cannot_be_written_never_stops_the_routine(tmp_path, caplog):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    s.path.parent.parent.mkdir(parents=True, exist_ok=True)
    s.path.parent.write_text("a file where the folder should be", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        await s.step(s.clock.now)
    assert body.runs == 1
    assert "could not be saved" in caplog.text


# ---------------------------------------------------------------- one at a time


async def test_only_one_job_runs_at_a_time(tmp_path):
    first, second = Counter(), Counter()
    first.gate = asyncio.Event()
    s = Setup(tmp_path, [RoutineJob("first", Hourly(), first), RoutineJob("second", Hourly(), second)])
    started = await s.routine.tick()  # returns at once: the job runs in the background
    assert started is not None and started.key == "first"
    await asyncio.sleep(0)
    assert await s.routine.tick() is None
    assert first.runs == 1 and second.runs == 0
    assert s.routine.running() is started
    assert [j.label for j in s.manager.running()] == ["autopilot first"]
    first.gate.set()
    await s.settle()
    assert s.routine.running() is None
    assert (await s.routine.tick()).key == "second"
    await s.settle()
    assert second.runs == 1


# ---------------------------------------------------------------- holds


@pytest.mark.parametrize("hold", ["paused", "meeting", "budget"])
async def test_a_held_slot_is_skipped_not_queued(tmp_path, hold):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    if hold == "paused":
        s.pause.pause()
    elif hold == "meeting":
        s.meeting = True
    else:
        s.budget = False
    await s.step(s.clock.now)
    assert body.runs == 0
    s.pause.resume()
    s.meeting, s.budget = False, True
    await s.step(s.clock.now + timedelta(minutes=10))  # same slot: it was skipped, not queued
    assert body.runs == 0
    await s.step(datetime(2026, 10, 27, 23, 0))  # the next slot runs
    assert body.runs == 1


async def test_hold_reasons(tmp_path):
    s = Setup(tmp_path, [])
    assert s.routine.hold_reason() is None
    s.meeting = True
    assert s.routine.hold_reason() == "meeting notes run"
    s.pause.pause()
    assert s.routine.hold_reason() == "tools are paused"


# ---------------------------------------------------------------- not built yet


async def test_a_job_that_is_not_built_is_skipped_quietly(tmp_path, caplog):
    built = Counter()
    s = Setup(tmp_path, [RoutineJob("later", Hourly()), RoutineJob("built", Hourly(), built)])
    with caplog.at_level(logging.INFO):
        await s.step(s.clock.now)
    assert "later is not built yet" in caplog.text
    assert built.runs == 1
    assert s.routine.state["later"].failures == 0
    assert [j.key for j in s.routine.scheduled()] == ["built"]
    assert s.notes == []


async def test_not_built_yet_raised_is_not_a_failure(tmp_path):
    async def missing():
        raise NotBuiltYet

    s = Setup(tmp_path, [RoutineJob("later", Hourly(), missing)])
    for hour in range(5):
        await s.step(datetime(2026, 10, 28, hour, 0))
    assert s.routine.state["later"].failures == 0
    assert s.routine.paused() == [] and s.notes == []


# ---------------------------------------------------------------- failures


async def test_three_failures_pause_the_job_with_one_note(tmp_path):
    body = Counter(fail=True)
    job = RoutineJob("niche_scan", Hourly(), body)
    s = Setup(tmp_path, [job])
    for hour in range(MAX_FAILURES + 3):
        await s.step(datetime(2026, 10, 28, hour, 0))
    assert body.runs == MAX_FAILURES  # paused: no more runs
    assert s.routine.paused() == [job]
    assert s.notes == ["The niche scan failed three times in a row, so I've paused it. "
                       "Say start the autopilot to try again."]
    assert "secret" not in s.notes[0] and "/home" not in s.notes[0]
    assert s.routine.next_up() is None  # a paused job isn't on the schedule

    assert s.routine.unpause() == [job]  # "start the autopilot"
    body.fail = False
    await s.step(datetime(2026, 10, 28, 7, 0))
    assert body.runs == MAX_FAILURES + 1
    assert s.routine.state["niche_scan"].failures == 0


async def test_a_success_resets_the_count(tmp_path):
    body = Counter(fail=True)
    s = Setup(tmp_path, [RoutineJob("flaky", Hourly(), body)])
    await s.step(datetime(2026, 10, 28, 0, 0))
    await s.step(datetime(2026, 10, 28, 1, 0))
    assert s.routine.state["flaky"].failures == 2
    body.fail = False
    await s.step(datetime(2026, 10, 28, 2, 0))
    assert s.routine.state["flaky"].failures == 0
    body.fail = True
    await s.step(datetime(2026, 10, 28, 3, 0))
    await s.step(datetime(2026, 10, 28, 4, 0))
    assert s.routine.paused() == [] and s.notes == []


async def test_a_cancelled_job_is_not_a_failure(tmp_path):
    body = Counter()
    body.gate = asyncio.Event()
    s = Setup(tmp_path, [RoutineJob("gig_check", Hourly(), body)])
    await s.routine.tick()
    await asyncio.sleep(0)
    assert await s.manager.cancel_by_name("gig check") == "Cancelled the autopilot gig check."
    assert s.manager.list()[0].status == CANCELLED
    assert s.routine.state["gig_check"].failures == 0
    assert s.routine.running() is None


async def test_a_note_that_fails_to_send_never_stops_the_routine(tmp_path, caplog):
    body = Counter(fail=True)
    s = Setup(tmp_path, [RoutineJob("broken", Hourly(), body)])

    async def broken_notify(text):
        raise OSError("no network")

    s.routine.notify = broken_notify
    with caplog.at_level(logging.WARNING):
        for hour in range(MAX_FAILURES):
            await s.step(datetime(2026, 10, 28, hour, 0))
    assert "pause note could not be sent" in caplog.text
    assert len(s.routine.paused()) == 1


async def test_a_job_that_cannot_start_is_tried_again(tmp_path):
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("hourly", Hourly(), body)])
    s.manager.max_jobs = 0  # every slot taken: TooManyJobs
    assert await s.routine.tick() is None
    s.manager.max_jobs = 20
    await s.step(s.clock.now)
    assert body.runs == 1
    assert s.manager.list()[0].status == FINISHED


# ---------------------------------------------------------------- daylight saving


async def _walk(s: Setup, times: list[datetime]) -> None:
    for t in times:
        await s.step(t)


def _every_10_minutes(start: datetime, end: datetime) -> list[datetime]:
    out, t = [], start
    while t <= end:
        out.append(t)
        t += timedelta(minutes=10)
    return out


async def test_a_daily_job_runs_once_when_the_clocks_go_forward(tmp_path):
    # Melbourne, Sunday 4 Oct 2026: 2:00 AM jumps to 3:00 AM, so 2:30 AM never shows on the clock.
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("night", Daily(dtime(2, 30)), body)], now=datetime(2026, 10, 3, 3, 0))
    await s.step(s.clock.now)
    assert body.runs == 1
    day = datetime(2026, 10, 4)
    times = [t for t in _every_10_minutes(day, day + timedelta(hours=23, minutes=50)) if not 2 <= t.hour < 3]
    await _walk(s, times)
    assert body.runs == 2  # exactly once on the change day, at 3:00


async def test_a_daily_job_runs_once_when_the_clocks_go_back(tmp_path):
    # Melbourne, Sunday 5 Apr 2026: 3:00 AM goes back to 2:00 AM, so 2:00 to 2:59 shows twice.
    body = Counter()
    s = Setup(tmp_path, [RoutineJob("night", Daily(dtime(2, 30)), body)], now=datetime(2026, 4, 4, 3, 0))
    await s.step(s.clock.now)
    assert body.runs == 1
    day = datetime(2026, 4, 5)
    first = _every_10_minutes(day, day + timedelta(hours=2, minutes=50))
    again = _every_10_minutes(day + timedelta(hours=2), day + timedelta(hours=23, minutes=50))
    await _walk(s, first + again)
    assert body.runs == 2  # exactly once on the change day


def test_paused_note_uses_the_spoken_name_only():
    assert paused_note(RoutineJob("gig_check", Hourly())).startswith("The gig check failed three times")


# ---------------------------------------------------------------- result lines and the log (#974)


class Says:
    """A job body that returns a result line, or raises `error`."""

    def __init__(self, line="2 reply drafts", error=None):
        self.line, self.error, self.runs = line, error, 0
        self.gate: asyncio.Event | None = None

    async def __call__(self):
        self.runs += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        return self.line


def log_lines(s):
    return [json.loads(x) for x in s.routine.log_path.read_text(encoding="utf-8").splitlines()]


async def test_each_run_logs_its_result_line(tmp_path):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says("2 reply drafts\nand more"))])
    await s.step(s.clock.now)
    assert s.routine.log_path == tmp_path / "autopilot" / "log.jsonl"
    assert log_lines(s) == [{"time": "2026-10-27T22:15:00", "job": "email_check",
                             "result": "2 reply drafts and more"}]
    assert [(j.key, r) for j, r in s.routine.last_results()] == [("email_check", "2 reply drafts and more")]


@pytest.mark.parametrize("error, line", [
    (NotBuiltYet("Gumroad isn't connected"), "not built yet: Gumroad isn't connected"),
    (NotBuiltYet(), "not built yet"),
    (RuntimeError("private detail"), "failed"),
])
async def test_a_job_that_did_not_finish_logs_why_without_detail(tmp_path, error, line):
    s = Setup(tmp_path, [RoutineJob("sales_check", Hourly(), Says(error=error))])
    await s.step(s.clock.now)
    assert [x["result"] for x in log_lines(s)] == [line]
    assert "private detail" not in s.routine.log_path.read_text(encoding="utf-8")


async def test_a_result_that_is_not_text_is_done_and_long_ones_are_cut(tmp_path):
    s = Setup(tmp_path, [RoutineJob("a", Hourly(), Says(None)), RoutineJob("b", Hourly(), Says("x" * 500))])
    await s.step(s.clock.now)
    await s.step(s.clock.now + timedelta(minutes=1))
    assert [len(r) if j.key == "b" else r for j, r in s.routine.last_results()] == ["done", 120]


async def test_last_results_survive_a_restart(tmp_path):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says("no new buyer mail"))])
    await s.step(s.clock.now)
    again = s.make([RoutineJob("email_check", Hourly(), Says())])
    assert [r for _, r in again.last_results()] == ["no new buyer mail"]


async def test_a_log_that_cannot_be_written_never_stops_the_job(tmp_path, caplog):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says())])
    s.routine.log_path.mkdir(parents=True)  # a folder where the file should be
    await s.step(s.clock.now)
    assert "autopilot log could not be written" in caplog.text
    assert s.routine.state["email_check"].failures == 0


async def test_the_log_keeps_its_newest_lines(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.autopilot.routine.LOG_MAX_BYTES", 300)
    monkeypatch.setattr("arvex.autopilot.routine.LOG_KEEP", 3)
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says())], now=datetime(2026, 10, 27, 0, 5))
    for hour in range(8):
        await s.step(datetime(2026, 10, 27, hour, 5))
    times = [x["time"] for x in log_lines(s)]
    assert len(times) <= 4 and times[-1] == "2026-10-27T07:05:00"


async def test_a_job_that_hangs_times_out_as_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.autopilot.routine.RUN_TIMEOUT", 0.01)
    body = Says()
    body.gate = asyncio.Event()  # never set
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), body)])
    await s.step(s.clock.now)
    assert s.routine.state["email_check"].failures == 1
    assert [x["result"] for x in log_lines(s)] == ["failed"]


async def test_a_job_that_said_not_built_drops_out_of_next_up_until_it_works(tmp_path):
    gigs = Says(error=NotBuiltYet("later"))
    jobs = [RoutineJob("gig_check", Hourly(), gigs), RoutineJob("email_check", Daily(dtime(23, 30)), Says())]
    s = Setup(tmp_path, jobs)
    s.routine.state["email_check"].last_slot = datetime(2026, 10, 26, 23, 30)
    assert s.routine.next_up()[0].key == "gig_check"  # never ran: it might be built
    await s.step(s.clock.now)
    assert s.routine.next_up()[0].key == "email_check"
    assert [j.key for j in s.routine.scheduled()] == ["email_check"]
    gigs.error = None
    await s.step(datetime(2026, 10, 27, 23, 0))  # still tried each slot; now it works
    assert gigs.runs == 2
    assert [j.key for j in s.routine.scheduled()] == ["gig_check", "email_check"]


# ---------------------------------------------------------------- run by hand (#974)


async def test_run_now_starts_the_job_and_notes_its_result(tmp_path):
    body = Says("1 reply draft")
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), body)])
    s.routine.on = False  # works with the autopilot off too
    s.routine.state["email_check"].last_slot = datetime(2026, 10, 27, 22, 0)
    assert await s.routine.run_now("email_check") == "started"
    await s.settle()
    assert body.runs == 1
    assert s.notes == ["The email check: 1 reply draft."]
    assert s.routine.state["email_check"].last_slot == datetime(2026, 10, 27, 22, 0)  # the slot is untouched
    assert s.routine.state["email_check"].last_run == s.clock.now


async def test_a_scheduled_run_sends_no_note(tmp_path):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says())])
    await s.step(s.clock.now)
    assert s.notes == []


# ---------------------------------------------------------------- monthly jobs that announce themselves (#1073)


def test_monthly_slots():
    s = Monthly(1, dtime(9, 0))
    assert s.latest(datetime(2026, 11, 1, 8, 59)) == datetime(2026, 10, 1, 9, 0)
    assert s.latest(datetime(2026, 11, 1, 9, 0)) == datetime(2026, 11, 1, 9, 0)
    assert s.latest(datetime(2026, 11, 30, 23, 59)) == datetime(2026, 11, 1, 9, 0)
    assert s.after(datetime(2026, 11, 1, 8, 59)) == datetime(2026, 11, 1, 9, 0)
    assert s.after(datetime(2026, 11, 1, 9, 0)) == datetime(2026, 12, 1, 9, 0)
    assert s.after(datetime(2026, 12, 1, 9, 0)) == datetime(2027, 1, 1, 9, 0)  # across the year
    assert s.latest(datetime(2027, 1, 1, 8, 0)) == datetime(2026, 12, 1, 9, 0)


def test_monthly_on_the_31st_takes_a_short_months_last_day():
    s = Monthly(31, dtime(9, 0))
    assert s.latest(datetime(2026, 3, 1, 0, 0)) == datetime(2026, 2, 28, 9, 0)
    assert s.after(datetime(2026, 3, 31, 10, 0)) == datetime(2026, 4, 30, 9, 0)


def test_monthly_needs_a_real_day():
    with pytest.raises(ValueError):
        Monthly(0)
    with pytest.raises(ValueError):
        Monthly(32)


async def test_a_monthly_job_runs_once_a_month_even_across_restarts(tmp_path):
    body = Says("October's report is in")
    job = RoutineJob("apify_check", Monthly(1, dtime(9, 0)), body)
    s = Setup(tmp_path, [job], now=datetime(2026, 11, 1, 8, 0))
    s.routine.state["apify_check"].last_slot = datetime(2026, 10, 1, 9, 0)  # October's run is done
    await s.step(datetime(2026, 11, 1, 8, 59))
    assert body.runs == 0
    await s.step(datetime(2026, 11, 1, 9, 0))
    assert body.runs == 1
    await s.step(datetime(2026, 11, 1, 10, 0))
    await s.step(datetime(2026, 11, 15, 9, 0))
    assert body.runs == 1
    s.routine = s.make([job])  # ARVEX restarts twice in the month: the saved slot keeps it from running again
    await s.step(datetime(2026, 11, 20, 9, 0))
    s.routine = s.make([job])
    await s.step(datetime(2026, 11, 30, 23, 0))
    assert body.runs == 1
    await s.step(datetime(2026, 12, 1, 9, 0))
    assert body.runs == 2


async def test_a_monthly_job_missed_while_the_pc_was_off_runs_once(tmp_path):
    body = Says()
    s = Setup(tmp_path, [RoutineJob("apify_check", Monthly(1, dtime(9, 0)), body)], now=datetime(2026, 9, 1, 9, 0))
    await s.step(s.clock.now)
    assert body.runs == 1
    await s.step(datetime(2026, 12, 20, 12, 0))  # off for three months: only the newest slot is due
    assert body.runs == 2
    assert s.routine.state["apify_check"].last_slot == datetime(2026, 12, 1, 9, 0)


async def test_a_scheduled_run_of_a_job_that_announces_sends_one_note(tmp_path):
    s = Setup(tmp_path, [RoutineJob("apify_check", Hourly(), Says("October's report is in"), announce=True)])
    await s.step(s.clock.now)
    assert s.notes == ["The Apify check: October's report is in."]
    await s.step(s.clock.now + timedelta(minutes=5))  # the same slot: no second run, no second note
    assert s.notes == ["The Apify check: October's report is in."]


async def test_a_job_that_announces_says_nothing_when_it_fails_or_is_not_built(tmp_path):
    s = Setup(tmp_path, [RoutineJob("apify_check", Hourly(), Says(error=NotBuiltYet("Apify isn't connected")),
                                    announce=True)])
    await s.step(s.clock.now)
    assert s.notes == [] and s.routine.state["apify_check"].failures == 0
    s = Setup(tmp_path / "b", [RoutineJob("apify_check", Hourly(), Says(error=RuntimeError("down")), announce=True)])
    await s.step(s.clock.now)
    assert s.notes == [] and s.routine.state["apify_check"].failures == 1


async def test_run_now_of_a_job_not_built_yet_says_so_in_its_note(tmp_path):
    s = Setup(tmp_path, [RoutineJob("gig_check", Hourly(), Says(error=NotBuiltYet("later")))])
    assert await s.routine.run_now("gig_check") == "started"
    await s.settle()
    assert s.notes == ["The gig check: not built yet: later."]


async def test_run_now_follows_the_rules(tmp_path):
    first, second = Says(), Says()
    first.gate = asyncio.Event()
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), first), RoutineJob("sales_check", Hourly(), second),
                         RoutineJob("niche_scan", Hourly())])
    assert await s.routine.run_now("nope") == "unknown"
    assert await s.routine.run_now("niche_scan") == "not built"
    s.pause.pause()
    assert await s.routine.run_now("email_check") == "tools are paused"
    s.pause.resume()
    s.meeting = True
    assert await s.routine.run_now("email_check") == "meeting notes run"
    s.meeting, s.budget = False, False
    assert await s.routine.run_now("email_check") == "budget"
    s.budget = True
    assert await s.routine.run_now("email_check") == "started"
    await asyncio.sleep(0)
    assert await s.routine.run_now("email_check") == "already running"
    assert await s.routine.run_now("sales_check") == "busy"
    assert await s.routine.tick() is None  # one autopilot job at a time, by hand or not
    first.gate.set()
    await s.settle()
    assert (first.runs, second.runs) == (1, 0)


async def test_run_now_before_arvex_is_ready(tmp_path):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says())])
    s.routine.runner = lambda: None
    assert await s.routine.run_now("email_check") == "not ready"


async def test_run_now_on_a_paused_job_that_works_unpauses_it(tmp_path):
    s = Setup(tmp_path, [RoutineJob("email_check", Hourly(), Says())])
    s.routine.state["email_check"].failures = MAX_FAILURES
    assert await s.routine.run_now("email_check") == "started"
    await s.settle()
    assert s.routine.state["email_check"].failures == 0
