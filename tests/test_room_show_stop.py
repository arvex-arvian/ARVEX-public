"""The room show's stop (#1719), moved out of test_room_show.py to keep it in size (#2206). Fakes only."""

import asyncio

from .show_link_helpers import wait_for
from .test_room_show import FakeDesk, FakeLights, FakeScreens, make


async def test_stop_also_stops_a_scene_still_playing():
    show, _, lights, _, _ = make(FakeScreens(hang="play"), FakeLights(hang="wake"))
    task = show.wake("wake")
    await wait_for(lambda: lights.started == ["wake"])
    started = asyncio.get_running_loop().time()
    await show.stop()
    assert asyncio.get_running_loop().time() - started < 1.0  # not after the 3 s lights cap
    assert task.done() and lights.cancelled == ["wake"] and lights.scenes == []


async def test_stop_cancels_the_desk_and_ends_the_show():
    show, _, _, desk, _ = make(FakeScreens(hang="play"), desk=FakeDesk(hang=True), desk_on=True)
    task = show.wake("wake")
    await wait_for(lambda: desk.moving)
    await show.stop()
    assert desk.moves == ["wake"] and desk.halts == 1 and task.done()
    assert await show.stop_desk() is None and desk.halts == 1  # nothing moving: no /stop
