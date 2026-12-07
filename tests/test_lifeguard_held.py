"""#2220: with keep-running on, a restart held back by the 10-minute gap is told once, with when it will happen;
without keep-running it stays quiet as before. The give-up line never claims crashes."""

import asyncio

from arvex.lifeguard import GIVE_UP_TEXT, HELD, HELD_TEXT, RESTART, RESTART_GAP, WAIT, Lifeguard, watch
from arvex.lifeline import CLOSED, CRASHED

from .test_lifeguard import Clock, gone_two_minutes


def test_a_held_restart_is_told_once_with_its_time_then_it_restarts():
    clock = Clock()
    guard = Lifeguard(clock, keep_running=True)
    assert gone_two_minutes(guard, clock, CLOSED) == RESTART  # 02:02
    first = guard.restarts[-1]
    assert gone_two_minutes(guard, clock, CLOSED) == HELD  # stopped again at once: the next waits for the gap
    assert guard.held_until == first + RESTART_GAP
    clock.tick(seconds=60)
    assert guard.decide(False, CLOSED) == WAIT  # told once, not every check
    clock.now = first + RESTART_GAP
    assert guard.decide(False, CLOSED) == RESTART


def test_without_keep_running_a_held_crash_restart_stays_quiet():
    clock = Clock()
    guard = Lifeguard(clock)
    assert gone_two_minutes(guard, clock, CRASHED) == RESTART
    assert gone_two_minutes(guard, clock, CRASHED) == WAIT


async def test_the_watch_pushes_the_held_line_with_the_time():
    clock = Clock()
    guard = Lifeguard(clock, keep_running=True)
    gone_two_minutes(guard, clock, CLOSED)
    guard.decide(False, CLOSED)
    clock.tick(seconds=121)
    pushed = []

    async def gone():
        return False

    async def push(text):
        pushed.append(text)

    task = asyncio.create_task(watch(guard, gone, lambda: CLOSED, lambda: None, push, interval=0))
    while not pushed:
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert pushed == [HELD_TEXT.format(at=guard.held_until.strftime("%H:%M"))] and "02:12" in pushed[0]


def test_the_give_up_line_says_stopped_not_crashed():
    assert "stopped 3 times" in GIVE_UP_TEXT and "crash" not in GIVE_UP_TEXT
