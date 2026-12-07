"""A stop or a sleep said while the start-up show still waits for the windows wins (security review of #1996)."""

import asyncio

from .test_room_show import make


class Gate:
    def __init__(self):
        self.open = asyncio.Event()

    async def wait(self, start):
        await self.open.wait()
        start()


async def started(act):
    show, *_ = make()
    asked, gate = [], Gate()
    real = show._start
    show._start = lambda which, why, desk: (asked.append((which, desk)), real(which, why, desk))[1]
    task = show.start_later(gate.wait, True)
    await asyncio.sleep(0)
    await act(show)
    gate.open.set()
    await asyncio.gather(task, return_exceptions=True)
    await show.stop()
    return asked


async def test_the_start_moves_the_desk_once_the_windows_are_up():
    async def nothing(show):
        pass
    assert await started(nothing) == [("wake", True)]


async def test_a_stop_meanwhile_keeps_the_desk_still():
    async def stop(show):
        await show.stop_desk()
    assert await started(stop) == [("wake", False)]


async def test_a_sleep_meanwhile_ends_the_start():
    async def sleep(show):
        await show.sleep(False)
    assert await started(sleep) == [("sleep", False)]
