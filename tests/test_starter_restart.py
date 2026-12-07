"""The starter notices new code and restarts itself, but never mid-launch or mid-update (#1968). Fake clock,
fake versions, a fake sleep and a fake handover: no processes and no network."""

from __future__ import annotations

import asyncio
import logging
import sys
from types import SimpleNamespace

import pytest

from arvex import starter_restart
from arvex.starter_restart import RESTART, STAY, WAIT, after_pid, decide, successor_command, watch


@pytest.mark.parametrize("started, disk, busy, updating, expected", [
    ("aaa", "aaa", False, False, STAY),
    ("aaa", None, False, False, STAY),  # can't read the disk: stay put, never restart on a guess
    (None, "bbb", False, False, STAY),  # didn't know its own version: same
    ("aaa", "bbb", False, False, RESTART),
    ("aaa", "bbb", True, False, WAIT),  # a launch is in progress
    ("aaa", "bbb", False, True, WAIT),  # the updater (pip) is still running
])
def test_decide(started, disk, busy, updating, expected):
    assert decide(started, disk, busy, updating) == expected


class Sleeps:
    """A sleep that moves a fake clock on and ends the watch after `limit` checks."""

    def __init__(self, limit: int) -> None:
        self.calls, self.limit, self.now = 0, limit, 1000.0

    async def __call__(self, seconds: float) -> None:
        self.calls += 1
        self.now += seconds
        if self.calls > self.limit:
            raise asyncio.CancelledError

    def clock(self) -> float:
        return self.now


def run_watch(versions: list, *, busy=lambda: False, updating=lambda: False, handover_results=(True,),
              every: float = starter_restart.CHECK_EVERY):
    handovers: list[tuple] = []
    results = list(handover_results)

    async def handover(old, new) -> bool:
        handovers.append((old, new))
        return results.pop(0)

    reads = iter(versions)
    sleep = Sleeps(len(versions))

    async def go():
        try:
            await watch("aaa", handover, busy, read=lambda: next(reads), updating=updating, every=every,
                        sleep=sleep, clock=sleep.clock)
            return "returned"
        except asyncio.CancelledError:
            return "still watching"

    return asyncio.run(go()), handovers


def test_new_code_on_disk_hands_over_and_the_watch_ends(caplog):
    outcome, handovers = run_watch(["aaa", "aaa", "bbb"])
    assert (outcome, handovers) == ("returned", [("aaa", "bbb")])


def test_no_restart_while_busy_then_restart_once_it_is_done(caplog):
    caplog.set_level(logging.INFO, logger="arvex.starter")
    busy = iter([True, True, False])
    outcome, handovers = run_watch(["bbb", "bbb", "bbb"], busy=lambda: next(busy))
    assert (outcome, handovers) == ("returned", [("aaa", "bbb")])
    assert caplog.text.count("restarting once the launch or update is done") == 1  # said once, not every minute


def test_no_restart_while_the_updater_runs():
    outcome, handovers = run_watch(["bbb", "bbb"], updating=lambda: True)
    assert (outcome, handovers) == ("still watching", [])


def test_a_phone_start_during_the_updater_scan_still_holds_the_restart():
    started = []

    def updating() -> bool:  # the scan yields the loop; a phone's Start takes the lock meanwhile
        started.append(True)
        return False

    outcome, handovers = run_watch(["bbb"], busy=lambda: bool(started), updating=updating)
    assert (outcome, handovers) == ("still watching", [])


def test_the_same_code_never_scans_for_the_updater():
    scans = []
    outcome, handovers = run_watch(["aaa", "aaa", None], updating=lambda: scans.append(1) or False)
    assert (outcome, handovers, scans) == ("still watching", [], [])


def test_a_version_whose_new_starter_failed_is_not_tried_again_soon():
    outcome, handovers = run_watch(["bbb", "bbb", "bbb", "ccc"], handover_results=(False, True))
    assert (outcome, handovers) == ("returned", [("aaa", "bbb"), ("aaa", "ccc")])


def test_a_failed_version_is_tried_again_after_half_an_hour():
    # a hand `git pull` whose `pip install` came later: the new starter can work on the second try
    checks = int(starter_restart.RETRY_AFTER / starter_restart.CHECK_EVERY)
    outcome, handovers = run_watch(["bbb"] * (checks + 1), handover_results=(False, True))
    assert (outcome, handovers) == ("returned", [("aaa", "bbb"), ("aaa", "bbb")])
    outcome, handovers = run_watch(["bbb"] * checks, handover_results=(False, True))
    assert (outcome, handovers) == ("still watching", [("aaa", "bbb")])  # not a minute sooner


def test_a_failing_check_never_stops_the_watch(caplog):
    reads = iter([OSError("disk"), "bbb"])

    def read():
        value = next(reads)
        if isinstance(value, Exception):
            raise value
        return value

    handovers = []

    async def handover(old, new) -> bool:
        handovers.append(new)
        return True

    async def go():
        await watch("aaa", handover, lambda: False, read=read, updating=lambda: False, sleep=Sleeps(5))

    asyncio.run(go())
    assert handovers == ["bbb"] and "The starter's code check failed (OSError)" in caplog.text


def test_a_launch_counts_as_busy_for_two_minutes(monkeypatch):
    now = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(starter_restart, "_last_launch", None)
    assert not starter_restart.launched_recently(lambda: now.t)
    starter_restart.note_launch(lambda: now.t)
    now.t += starter_restart.LAUNCH_GAP - 1
    assert starter_restart.launched_recently(lambda: now.t)
    now.t += 2
    assert not starter_restart.launched_recently(lambda: now.t)


def test_the_new_starter_is_the_venv_pythonw_when_there_is_one(tmp_path):
    pythonw = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    pythonw.parent.mkdir(parents=True)
    pythonw.write_bytes(b"")
    assert successor_command(tmp_path, pid=42) == [str(pythonw), "-m", "arvex.starter", "--after", "42"]
    assert successor_command(tmp_path / "no-venv", pid=42)[0] == sys.executable


def test_after_pid_is_read_and_optional():
    assert (after_pid([]), after_pid(["--after", "1234"])) == (None, 1234)
    with pytest.raises(SystemExit):
        after_pid(["--after", "not-a-pid"])


def test_updater_running_reads_processes_and_survives_errors(monkeypatch):
    psutil = pytest.importorskip("psutil")
    procs = [SimpleNamespace(info={"cmdline": ["pythonw", "-m", "arvex.starter"]}),
             SimpleNamespace(info={"cmdline": None})]
    monkeypatch.setattr(psutil, "process_iter", lambda _attrs: iter(procs))
    assert starter_restart.updater_running() is False
    procs.append(SimpleNamespace(info={"cmdline": [r"C:\ARVEX\.venv\Scripts\python.exe", "-m", "arvex.updater",
                                                   "--wait-pid", "9"]}))
    assert starter_restart.updater_running() is True

    def broken(_attrs):
        raise psutil.AccessDenied()

    monkeypatch.setattr(psutil, "process_iter", broken)
    assert starter_restart.updater_running() is False
