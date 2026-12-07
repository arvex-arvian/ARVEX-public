"""The room show's desk part (#1719 part B): lowering, the M4 and M1 taps, desk_last.json, stops and hard limits.
A fake bridge and a fake clock: no hardware, no network, no real waiting."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext
from arvex.skills._desk_last import read_last, save_last
from arvex.skills._show_desk import (
    BURST_GAP,
    LOWER_BURST,
    LOWER_EVERY,
    LOWER_FOR,
    LOWER_PRESS_MS,
    SHOW_PRESET_GAP,
    ShowDesk,
)
from arvex.skills._show_room import RoomShow, ShowSettings
from arvex.tools.policy import ToolPolicy

from .test_assistant import wait_for
from .test_room_show import FakeLights, FakeScreens


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += seconds
        await asyncio.sleep(0)


class Bridge:
    """Records (button, ms, time) per press. `hang_at`: that press (0-based) waits until `answer` is set."""

    def __init__(self, clock: Clock, ok=True, hang_at=None, fail_at=None) -> None:
        self.clock, self.ok, self.hang_at, self.fail_at = clock, ok, hang_at, fail_at
        self.presses, self.stops, self.answer = [], 0, asyncio.Event()

    async def press(self, button, ms):
        n = len(self.presses)
        self.presses.append((button, ms, self.clock()))
        if n == self.hang_at:
            await self.answer.wait()
        return self.ok and n != self.fail_at

    async def stop(self):
        self.stops += 1
        return self.ok


def build(bridge=None, policy=None, paused=False, clock=None):
    clock = clock or Clock()
    bridge = bridge if bridge is not None else Bridge(clock)
    brain = SimpleNamespace(policy=policy or ToolPolicy(), pause=SimpleNamespace(paused=paused))
    skills = [SimpleNamespace(name="desk", bridge=bridge)]
    desk = ShowDesk(SkillContext(assistant=SimpleNamespace(skills=skills, brain=brain)), clock=clock,
                    sleep=clock.sleep)
    return desk, bridge, clock


def show_with(desk):
    return RoomShow(FakeScreens(), FakeLights(), desk, ShowSettings(scenes=True, desk=True), _no_push)


async def _no_push(text):
    pass


def buttons(bridge):
    return [(b, ms) for b, ms, _ in bridge.presses]


def expected_downs(lower_for):
    """#2008: the DOWN starts worked out from the constants alone: bursts LOWER_EVERY apart that end within
    LOWER_BURST, BURST_GAP quiet after each burst's last press ends, and every press ends by `lower_for`."""
    press_s, starts, burst = LOWER_PRESS_MS / 1000, [], 0.0
    while burst + press_s <= lower_for + 1e-9:
        t = burst
        while t + press_s <= lower_for + 1e-9 and t - burst + press_s <= LOWER_BURST + 1e-9:
            starts.append(t)
            t += LOWER_EVERY
        burst = starts[-1] + press_s + BURST_GAP
    return starts


async def test_after_a_sleep_the_wake_taps_m4_twice_1_s_apart_straight_away():
    save_last("m1")
    desk, bridge, clock = build()
    started = clock()
    await desk.move("wake")
    assert bridge.presses == [("m4", 500, started), ("m4", 500, started + SHOW_PRESET_GAP)]  # wake the keypad, then M4
    assert read_last() == "m4"


@pytest.mark.parametrize("saved", [None, "m4", "unknown", "{broken"])
async def test_an_unknown_height_lowers_for_30_s_then_taps_m4(saved, tmp_path):
    if saved == "{broken":
        from arvex.skills import _desk_last
        _desk_last.LAST_FILE.parent.mkdir(parents=True, exist_ok=True)
        _desk_last.LAST_FILE.write_text(saved, encoding="utf-8")
    elif saved:
        save_last(saved)
    desk, bridge, clock = build()
    started = clock()
    await desk.move("wake")
    downs = [p for p in bridge.presses if p[0] == "down"]
    assert all(ms == LOWER_PRESS_MS <= 2000 for _, ms, _ in downs)  # no single hold past 2 s
    gaps = [b[2] - a[2] for a, b in zip(downs, downs[1:], strict=False)]
    burst_gap = LOWER_PRESS_MS / 1000 + BURST_GAP  # #1977: bursts under the bridge's 9 s hold limit
    assert gaps and all(abs(gap - LOWER_EVERY) < 1e-9 or abs(gap - burst_gap) < 1e-9 for gap in gaps)
    assert any(abs(gap - burst_gap) < 1e-9 for gap in gaps)  # at least one quiet gap over 2 s
    hold = downs[0][2]
    for (_, _, a), (_, _, b) in zip(downs, downs[1:], strict=False):  # each burst's hold ends within LOWER_BURST
        if b - a > LOWER_EVERY + 0.5:
            hold = b
        assert b + LOWER_PRESS_MS / 1000 - hold <= LOWER_BURST + 1e-9
    assert downs[-1][2] + LOWER_PRESS_MS / 1000 - started <= LOWER_FOR  # stops at 30 s in total
    expected = expected_downs(LOWER_FOR)  # #2008: exactly the bursts' presses, not "at least 10"
    assert len(downs) == len(expected)
    assert all(abs(t - started - e) < 1e-6 for (_, _, t), e in zip(downs, expected, strict=True))
    up = bridge.presses[len(downs)]
    assert up[:2] == ("up", 1200) and len(bridge.presses) == len(downs) + 3  # then UP, then the two M4 taps
    wake, m4 = bridge.presses[-2:]
    assert wake[:2] == m4[:2] == ("m4", 500) and m4[2] - wake[2] == SHOW_PRESET_GAP
    assert wake[2] >= downs[-1][2] + LOWER_PRESS_MS / 1000  # after the last DOWN ended
    assert read_last() == "m4"


async def test_a_20_s_lowering_takes_at_most_10_presses_and_logs_count_and_time(monkeypatch, caplog):
    # #2008: once LOWER_FOR is his measured time plus 3 s (about 20 s), the presses stop by then
    from arvex.skills import _show_desk
    monkeypatch.setattr(_show_desk, "LOWER_FOR", 20.0)
    caplog.set_level(logging.INFO, "arvex.room_show")
    desk, bridge, clock = build()
    started = clock()
    await desk.move("wake")
    downs = [p for p in bridge.presses if p[0] == "down"]
    assert len(downs) == len(expected_downs(20.0)) <= 10
    ended = downs[-1][2] + LOWER_PRESS_MS / 1000 - started
    assert ended <= 20.0
    assert f"lowered the desk ({len(downs)} presses, {ended:.1f} s)" in caplog.text
    assert buttons(bridge)[-3:] == [("up", 1200), ("m4", 500), ("m4", 500)] and read_last() == "m4"


async def test_sleep_taps_m1_twice_1_s_apart_and_remembers_it():
    desk, bridge, clock = build()
    started = clock()
    await desk.move("sleep")
    assert bridge.presses == [("m1", 500, started), ("m1", 500, started + SHOW_PRESET_GAP)] and read_last() == "m1"


async def test_one_refused_down_press_only_ends_that_burst_and_m4_still_comes():
    # #1977: the bridge's 9 s hold guard answers 423 once; the show waits a quiet gap and goes on to M4
    desk, bridge, _ = build()
    bridge.fail_at = 2
    await desk.move("wake")
    assert buttons(bridge)[-2:] == [("m4", 500), ("m4", 500)] and read_last() == "m4"


async def test_two_refused_presses_in_a_row_end_the_desk_part_and_leave_the_height_unknown():
    desk, bridge, _ = build()
    real = bridge.press

    async def press(button, ms):
        ok = await real(button, ms)
        return ok and len(bridge.presses) not in (3, 4)  # the 3rd and 4th presses are refused
    bridge.press = press
    await desk.move("wake")
    assert buttons(bridge) == [("down", LOWER_PRESS_MS)] * 4  # no M4 when the bridge keeps refusing
    assert read_last() == "unknown"


async def test_a_bridge_that_refuses_everything_sends_one_press_and_says_why(caplog):
    save_last("m1")
    desk, bridge, _ = build()
    bridge.ok = False  # PRIVATE's allow rule isn't there yet: the bridge says 403
    await desk.move("wake")
    assert buttons(bridge) == [("m4", 500)] and read_last() == "unknown"  # no second press after a refused one
    assert "desk part ended early" in caplog.text


async def test_a_stop_during_lowering_sends_no_more_presses_and_stops_twice_for_one_in_flight():
    desk, bridge, clock = build()
    bridge.hang_at = 3  # the 4th DOWN press is still on its way when the stop comes
    show = show_with(desk)
    show.wake("wake")
    await wait_for(lambda: len(bridge.presses) == 4)
    assert desk.busy()
    assert await show.stop_desk() is True
    bridge.answer.set()
    await desk.follow_up
    await wait_for(lambda: not desk.busy())  # the move is over: nothing more can be sent (#2206)
    assert buttons(bridge) == [("down", LOWER_PRESS_MS)] * 4 and bridge.stops == 2
    assert read_last() == "unknown" and not desk.busy()


async def test_a_stop_between_presses_sends_one_stop():
    clock = Clock()
    hold, waiting = asyncio.Event(), asyncio.Event()

    async def sleep(seconds):
        waiting.set()
        await hold.wait()  # the show waits for its next press

    desk, bridge, _ = build(clock=clock)
    desk._sleep = sleep
    show = show_with(desk)
    show.wake("wake")
    await wait_for(lambda: len(bridge.presses) == 1)
    await asyncio.wait_for(waiting.wait(), 3)  # the press was answered: the show now waits for its next one
    assert await show.stop_desk() is True
    hold.set()
    await wait_for(lambda: not desk.busy())
    assert buttons(bridge) == [("down", LOWER_PRESS_MS)] and bridge.stops == 1 and desk.follow_up is None


@pytest.mark.parametrize("show_name, button", [("wake", "m4"), ("sleep", "m1")])
async def test_a_stop_in_a_presets_1_s_gap_sends_only_stop(show_name, button):
    save_last("m1")
    gap, waiting = asyncio.Event(), asyncio.Event()

    async def sleep(seconds):
        waiting.set()
        await gap.wait()  # the gap between the wake press and the preset press

    desk, bridge, _ = build()
    desk._sleep = sleep
    show = show_with(desk)
    show.wake("wake") if show_name == "wake" else show.sleep()
    await wait_for(lambda: len(bridge.presses) == 1)
    await asyncio.wait_for(waiting.wait(), 3)  # the wake press was answered: the show waits in the gap
    assert await show.stop_desk() is True
    gap.set()
    await wait_for(lambda: not desk.busy())
    assert buttons(bridge) == [(button, 500)] and bridge.stops == 1 and desk.follow_up is None
    assert read_last() == "unknown"


async def test_a_stop_during_the_wake_press_stops_twice_and_sends_no_preset_press():
    save_last("m1")
    desk, bridge, _ = build()
    bridge.hang_at = 0  # the wake press is still on its way when the stop comes
    show = show_with(desk)
    show.wake("wake")
    await wait_for(lambda: len(bridge.presses) == 1)
    assert await show.stop_desk() is True
    bridge.answer.set()
    await desk.follow_up
    await wait_for(lambda: not desk.busy())
    assert buttons(bridge) == [("m4", 500)] and bridge.stops == 2 and read_last() == "unknown"


async def test_a_new_show_cancels_the_old_desk_move_first():
    desk, bridge, _ = build()
    bridge.hang_at = 1
    show = show_with(desk)
    show.wake("wake")
    await wait_for(lambda: len(bridge.presses) == 2)
    await show.sleep()
    await show._desk_task
    down = ("down", LOWER_PRESS_MS)
    assert buttons(bridge) == [down, down, ("m1", 500), ("m1", 500)] and read_last() == "m1"


async def test_a_press_cancelled_by_a_desk_command_is_not_in_flight_for_a_later_stop():
    desk, bridge, _ = build()
    bridge.hang_at = 1
    show = show_with(desk)
    show.wake("wake")
    await wait_for(lambda: len(bridge.presses) == 2)
    show.cancel_desk()  # a voice desk command takes over mid-press
    await asyncio.wait({show._desk_task})
    assert await desk.halt() is True and desk.follow_up is None and bridge.stops == 1


async def test_paused_tools_or_desk_press_switched_off_move_nothing(caplog):
    caplog.set_level(logging.INFO, "arvex.room_show")
    for kwargs in ({"paused": True}, {"policy": ToolPolicy(enabled=frozenset({"get_weather"}))}):
        desk, bridge, _ = build(**kwargs)
        await desk.move("wake")
        await desk.move("sleep")
        assert bridge.presses == []
    assert "tools are paused" in caplog.text and "desk_press is switched off" in caplog.text


async def test_no_desk_url_skips_the_desk_and_says_why(caplog):
    caplog.set_level(logging.INFO, "arvex.room_show")
    desk, _, _ = build()
    desk._ctx.assistant.skills[0].bridge = None
    await desk.move("wake")
    assert "desk part skipped (ARVEX_DESK_URL not set)" in caplog.text
    assert await desk.halt() is False


async def test_the_show_never_sends_save_up_or_other_presets_or_a_long_hold():
    desk, bridge, _ = build()
    for button, ms in (("save", None), ("up", 1000), ("m2", 500), ("m3", 500), ("down", 8000), ("m4", None),
                       ("m4", 2000), ("m1", 8000)):
        with pytest.raises(ValueError):
            await desk._press(bridge, None, button, ms)
    assert bridge.presses == []



async def test_after_lowering_one_short_up_then_the_m4_double_click():
    # #1977: right after the bottom the box ignored M4; a short UP first, a pause, then M4 twice 1 s apart
    desk, bridge, _ = build()
    await desk.move("wake")
    tail = buttons(bridge)[-3:]
    assert tail == [("up", 1200), ("m4", 500), ("m4", 500)]
    up, wake = bridge.presses[-3][2], bridge.presses[-2][2]
    assert wake - up >= 1.2 + 2.5  # the UP has ended and settled before the first M4
