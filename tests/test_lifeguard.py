"""Restart after a crash (#979): only after a crash, after 2 minutes, at most every 10 minutes and 3 a day."""

import asyncio
from datetime import datetime, timedelta

from arvex.lifeguard import (
    DOWN_TEXT,
    GIVE_UP,
    GIVE_UP_TEXT,
    PUSH,
    RESTART,
    RESTART_TEXT,
    WAIT,
    DownWatch,
    Lifeguard,
    watch,
)
from arvex.lifeline import CLOSED, CRASHED, QUIT, RUNNING, SHUTDOWN, UPDATE


class Clock:
    def __init__(self):
        self.now = datetime(2026, 10, 28, 2, 0)

    def __call__(self):
        return self.now

    def tick(self, **kw):
        self.now += timedelta(**kw)


def test_running_or_quit_never_restarts():
    clock = Clock()
    guard = Lifeguard(clock)
    assert guard.decide(True, CRASHED) == WAIT
    for ending in (QUIT, SHUTDOWN, RUNNING, None):  # RUNNING: no crash evidence (killed, or a close not reported)
        clock.tick(minutes=5)
        assert guard.decide(False, ending) == WAIT


def test_a_crash_restarts_after_two_minutes_gone():
    clock = Clock()
    guard = Lifeguard(clock)
    assert guard.decide(False, CRASHED) == WAIT
    clock.tick(seconds=119)
    assert guard.decide(False, CRASHED) == WAIT
    clock.tick(seconds=1)
    assert guard.decide(False, CRASHED) == RESTART


def test_at_most_one_restart_every_ten_minutes_and_three_a_day_then_one_push():
    clock = Clock()
    guard = Lifeguard(clock)
    results = []
    for _ in range(60):  # five hours of checks, ARVEX crashing every time
        results.append(guard.decide(False, CRASHED))
        clock.tick(minutes=5)
    assert results.count(RESTART) == 3 and results.count(GIVE_UP) == 1
    times = guard.restarts
    assert all(b - a >= timedelta(minutes=10) for a, b in zip(times, times[1:], strict=False))
    clock.now = datetime(2026, 10, 29, 2, 0)  # a new day, still gone: it may try again
    assert guard.decide(False, CRASHED) == RESTART


async def test_watch_launches_and_pushes():
    clock = Clock()
    guard = Lifeguard(clock)
    launched, pushed = [], []

    async def gone():
        clock.tick(minutes=11)
        return False

    async def push(text):
        pushed.append(text)

    task = asyncio.create_task(watch(guard, gone, lambda: CRASHED, lambda: launched.append(1), push, interval=0))
    for _ in range(200):
        await asyncio.sleep(0.01)
        if pushed:
            break
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert len(launched) == 3 and pushed == [GIVE_UP_TEXT]


async def test_a_failing_check_never_stops_the_loop():
    calls = []

    async def broken():
        calls.append(1)
        raise OSError("probe failed")

    task = asyncio.create_task(watch(Lifeguard(), broken, lambda: CRASHED, lambda: None, None, interval=0))
    for _ in range(20):
        await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert len(calls) > 2


def gone_two_minutes(guard, clock, last):
    guard.decide(False, last)
    clock.tick(seconds=121)
    return guard.decide(False, last)


def test_a_closed_window_is_only_restarted_with_keep_running():
    clock = Clock()
    assert gone_two_minutes(Lifeguard(clock), clock, CLOSED) == WAIT
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, CLOSED) == RESTART


def test_keep_running_restarts_after_a_kill_or_a_reboot():
    clock = Clock()
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, RUNNING) == RESTART
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, None) == RESTART


def test_keep_running_leaves_a_chosen_stop_alone():
    clock = Clock()
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, QUIT) == WAIT
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, SHUTDOWN) == WAIT
    assert gone_two_minutes(Lifeguard(clock, keep_running=True), clock, UPDATE) == WAIT  # the updater has it


async def test_keep_running_pushes_each_restart():
    clock = Clock()
    guard = Lifeguard(clock, keep_running=True)
    guard.decide(False, CLOSED)
    clock.tick(seconds=121)
    launched, pushed = [], []

    async def gone():
        return False

    async def push(text):
        pushed.append(text)

    task = asyncio.create_task(watch(guard, gone, lambda: CLOSED, lambda: launched.append(1), push, interval=0))
    while not pushed:
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert launched == [1] and pushed == [RESTART_TEXT]


# ---------------------------------------------------------------- #1579: a push after 5 minutes down

def test_down_five_minutes_without_dilshan_stopping_it_pushes_once():
    clock = Clock()
    down = DownWatch(clock)
    assert down.decide(True, False) == WAIT
    assert down.decide(False, False) == WAIT  # killed, a closed console or a crash: the timer starts
    clock.tick(seconds=299)
    assert down.decide(False, False) == WAIT
    clock.tick(seconds=1)
    assert down.decide(False, False) == PUSH
    for _ in range(20):  # still down for hours: no second push for the same outage
        clock.tick(minutes=10)
        assert down.decide(False, False) == WAIT


def test_stopped_by_dilshan_never_pushes_however_long():
    clock = Clock()
    down = DownWatch(clock)
    for _ in range(50):
        assert down.decide(False, True) == WAIT
        clock.tick(minutes=10)
    assert down.pushes == []


def test_back_within_five_minutes_never_pushes_and_the_timer_starts_again():
    clock = Clock()
    down = DownWatch(clock)
    down.decide(False, False)
    clock.tick(minutes=4)  # the lifeguard (or Dilshan) opened it again in time
    assert down.decide(True, False) == WAIT
    clock.tick(seconds=30)
    assert down.decide(False, False) == WAIT
    clock.tick(minutes=4)
    assert down.decide(False, False) == WAIT  # only 4 minutes into this outage
    clock.tick(minutes=1)
    assert down.decide(False, False) == PUSH


def test_a_new_outage_after_running_again_pushes_again_up_to_three_a_day():
    clock = Clock()
    down = DownWatch(clock)
    results = []
    for _ in range(6):  # six outages in one day, each 6 minutes long
        down.decide(True, False)
        down.decide(False, False)
        clock.tick(minutes=6)
        results.append(down.decide(False, False))
        clock.tick(minutes=30)
    assert results == [PUSH, PUSH, PUSH, WAIT, WAIT, WAIT]
    clock.now = datetime(2026, 10, 29, 9, 0)  # a new day
    down.decide(True, False)
    down.decide(False, False)
    clock.tick(minutes=5)
    assert down.decide(False, False) == PUSH


def test_dilshan_stopping_it_mid_outage_stops_the_timer():
    clock = Clock()
    down = DownWatch(clock)
    down.decide(False, False)
    clock.tick(minutes=4)
    assert down.decide(False, True) == WAIT  # the record now says he stopped it
    clock.tick(minutes=2)
    assert down.decide(False, False) == WAIT  # a later crash record starts a fresh 5 minutes
    clock.tick(minutes=5)
    assert down.decide(False, False) == PUSH


async def _run_watch(guard, down, running, last_exit, by_owner, clock, rounds):
    """Run the starter's loop for `rounds` checks, one fake minute apart; returns (pushes, launches)."""
    pushed, launched, seen = [], [], []

    async def is_running():
        seen.append(1)
        clock.tick(minutes=1)
        return running()

    async def push(text):
        pushed.append(text)

    task = asyncio.create_task(watch(guard, is_running, last_exit, lambda: launched.append(1), push, interval=0,
                                     down=down, by_owner=by_owner))
    for _ in range(2000):
        await asyncio.sleep(0.001)
        if len(seen) >= rounds:
            break
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return pushed, launched


async def test_the_down_watch_runs_with_the_autopilot_off():
    clock = Clock()
    pushed, launched = await _run_watch(None, DownWatch(clock), lambda: False, lambda: CLOSED, lambda: False,
                                        clock, rounds=30)
    assert pushed == [DOWN_TEXT] and launched == []  # with the autopilot off nothing is ever opened


async def test_the_watch_loop_sends_nothing_when_dilshan_stopped_it():
    clock = Clock()
    pushed, _ = await _run_watch(None, DownWatch(clock), lambda: False, lambda: QUIT, lambda: True, clock, rounds=30)
    assert pushed == []


async def test_one_push_per_outage_between_the_lifeguard_and_the_down_watch():
    """ARVEX crashes at every start: the down-watch tells Dilshan at 5 minutes; the give-up later stays quiet."""
    clock = Clock()
    pushed, launched = await _run_watch(Lifeguard(clock), DownWatch(clock), lambda: False, lambda: CRASHED,
                                        lambda: False, clock, rounds=200)
    assert len(launched) == 3
    assert pushed == [DOWN_TEXT]


async def test_after_the_lifeguard_gave_up_the_down_watch_stays_quiet():
    clock = Clock()
    guard = Lifeguard(clock)
    guard.restarts = [clock.now - timedelta(hours=1)] * 3  # three restarts already today
    pushed, _ = await _run_watch(guard, DownWatch(clock), lambda: False, lambda: CRASHED, lambda: False,
                                 clock, rounds=30)
    assert pushed == [GIVE_UP_TEXT]


async def test_a_failing_owner_check_never_stops_the_lifeguard_or_the_loop():
    clock = Clock()

    def broken():
        raise OSError("disk")

    pushed, launched = await _run_watch(Lifeguard(clock), DownWatch(clock), lambda: False, lambda: CRASHED, broken,
                                        clock, rounds=15)
    assert launched and pushed == []
