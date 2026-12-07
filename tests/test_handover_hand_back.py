"""Handing the screen back always finishes (#1037): failures, cancels, a closed face, two steps at once."""

import asyncio

import pytest

from arvex.handover import HAND_BACK

from .handover_fakes import rig


async def test_a_failing_step_still_hands_back():
    handover, _, desk, said, *_ = rig()
    with pytest.raises(RuntimeError):
        async with handover.take("x"):
            raise RuntimeError("the dialog moved")
    assert said[-1] == HAND_BACK and len(desk.put_back) == 2


async def test_a_cancelled_step_still_hands_back():
    handover, _, desk, said, *_ = rig()
    with pytest.raises(asyncio.CancelledError):
        async with handover.take("x"):
            raise asyncio.CancelledError
    assert said[-1] == HAND_BACK and len(desk.put_back) == 2


async def test_putting_back_that_fails_does_not_stop_the_hand_back():
    handover, _, desk, said, _, shown = rig()

    def broken(at):
        raise OSError("no desktop")

    desk.set_cursor = broken
    async with handover.take("x"):
        pass
    assert said[-1] == HAND_BACK and desk.put_back == [("window", 42)] and shown[-1]["on"] is False


async def test_a_closed_face_does_not_stop_the_spoken_hand_back_or_hide_the_error():
    async def show(card):
        if not card["on"]:
            raise ConnectionError("face gone")

    handover, _, desk, said, *_ = rig(last_input=0.0, show=show)
    with pytest.raises(RuntimeError, match="the dialog moved"):
        async with handover.take("x"):
            raise RuntimeError("the dialog moved")
    assert said[-1] == HAND_BACK and len(desk.put_back) == 2


async def test_only_one_handover_has_the_screen_at_a_time():
    handover, *_ = rig(last_input=0.0)
    events = []

    async def step(name):
        async with handover.take(name):
            events.append(("in", name))
            await asyncio.sleep(0)  # let the other step try to take the screen
            events.append(("out", name))

    await asyncio.gather(step("a"), step("b"))
    assert events == [("in", "a"), ("out", "a"), ("in", "b"), ("out", "b")]
