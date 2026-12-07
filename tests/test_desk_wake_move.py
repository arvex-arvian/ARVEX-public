"""Desk up on wake and down on sleep (#1666), the move: off by default, one preset (a wake tap and the preset tap,
#1945), cooldown, failures, stop. The bridge is a fake: no serial port, no network, no real desk."""

import asyncio
from types import SimpleNamespace

from arvex.skills._desk_bridge import PRESET_GAP, PRESET_MS
from arvex.skills._desk_wake import NO_MOVE
from arvex.skills._show_room import RoomShow, ShowSettings

from .desk_wake_kit import FakeBridge, Nap, make, noop, settle
from .test_room_show import FakeDesk, FakeLights, FakeScreens

M4 = [("m4", PRESET_MS)] * 2  # one preset move: the tap that wakes the keypad, then the preset tap
M1 = [("m1", PRESET_MS)] * 2


class SlowBridge(FakeBridge):
    """The bridge takes its time: `started` is set once the press is at the bridge, `gate` lets it answer."""

    def __init__(self):
        super().__init__()
        self.started, self.gate = asyncio.Event(), asyncio.Event()

    async def press(self, button, ms):
        self.presses.append((button, ms))
        self.started.set()
        await self.gate.wait()
        return True


class SecondTapFails(FakeBridge):
    async def press(self, button, ms):
        self.presses.append((button, ms))
        return len(self.presses) == 1


async def test_off_by_default_nothing_is_sent(tmp_path):
    skill, _, bridge, *_ = make(tmp_path, FakeBridge())
    assert (skill.settings.wake, skill.settings.sleep) == (False, False)
    assert skill.mover.rise() is None and skill.mover.sleep() is None
    assert bridge.presses == []


async def test_wake_sends_the_preset_as_two_taps_a_gap_apart(tmp_path):
    nap = Nap()
    skill, _, bridge, *_ = make(tmp_path, FakeBridge(), nap=nap)
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == M4  # 500 ms taps: never a hold, and never `save`
    assert nap.slept == [PRESET_GAP]


async def test_a_second_wake_inside_the_cooldown_sends_nothing_and_one_after_it_sends_again(tmp_path):
    skill, _, bridge, clock, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake = True
    await settle(skill.mover.rise())
    clock.now += 29 * 60
    assert skill.mover.rise() is None
    clock.now += 2 * 60
    await settle(skill.mover.rise())
    assert bridge.presses == M4 * 2


async def test_a_failed_send_does_not_start_the_cooldown_and_says_so_once(tmp_path):
    bridge = FakeBridge(ok=False)
    skill, _, _, _, pushed, *_ = make(tmp_path, bridge)
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert pushed == [NO_MOVE] and bridge.presses == M4[:1]  # no preset tap after a failed wake tap
    bridge.ok = True
    await settle(skill.mover.rise())  # straight away: the failure didn't start the clock
    assert bridge.presses == M4[:1] + M4 and pushed == [NO_MOVE]


async def test_a_failed_preset_tap_is_a_failed_move(tmp_path):
    skill, _, bridge, _, pushed, *_ = make(tmp_path, SecondTapFails())
    skill.settings.wake = True
    await settle(skill.mover.rise())  # only the keypad woke: the desk didn't move
    assert bridge.presses == M4 and pushed == [NO_MOVE]
    assert skill.mover.rise() is not None  # and the clock did not start


async def test_a_stop_in_the_gap_sends_no_preset_tap_and_no_complaint(tmp_path):
    nap = Nap()
    skill, desk, bridge, _, pushed, *_ = make(tmp_path, FakeBridge(), nap=nap)

    async def say_stop():
        assert await desk.stop_now("stop") == "Stopped."

    nap.then = say_stop
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == M4[:1] and bridge.stops == 1 and pushed == []
    assert skill.mover.rise() is None  # the owner stopped it: the cooldown runs, so the next wake leaves it


async def test_a_pause_in_the_gap_sends_no_preset_tap(tmp_path):
    nap = Nap()
    skill, _, bridge, _, pushed, _, ctx = make(tmp_path, FakeBridge(), nap=nap)

    async def pause():
        ctx.assistant.brain.pause.paused = True

    nap.then = pause
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == M4[:1] and pushed == []


async def test_a_pause_while_a_failed_wake_tap_is_out_is_still_a_failed_move(tmp_path):
    bridge = FakeBridge(ok=False)
    skill, _, _, _, pushed, _, ctx = make(tmp_path, bridge)

    async def press(button, ms):  # the bridge is down, and tools are paused before it answers: not a gap stop
        bridge.presses.append((button, ms))
        ctx.assistant.brain.pause.paused = True
        return False

    bridge.press = press
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == M4[:1] and pushed == [NO_MOVE]
    ctx.assistant.brain.pause.paused = False
    assert skill.mover.rise() is not None  # the clock did not start


async def test_sleep_goes_to_its_own_preset_with_its_own_cooldown(tmp_path):
    skill, _, bridge, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake = skill.settings.sleep = True
    await settle(skill.mover.rise())
    await settle(skill.mover.sleep())  # the wake clock does not hold the sleep move back
    assert skill.mover.sleep() is None
    assert bridge.presses == M4 + M1


async def test_the_preset_pick_is_used(tmp_path):
    skill, _, bridge, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake, skill.settings.wake_preset = True, "m3"
    await settle(skill.mover.rise())
    assert bridge.presses == [("m3", PRESET_MS)] * 2


async def test_no_bridge_no_move_and_no_complaint(tmp_path):
    skill, _, _, _, pushed, *_ = make(tmp_path, None)
    skill.settings.wake = True
    assert skill.mover.rise() is None and pushed == []


async def test_paused_tools_or_a_switched_off_desk_send_nothing(tmp_path):
    skill, _, bridge, _, pushed, *_ = make(tmp_path, FakeBridge(), paused=True)
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == [] and pushed == []
    skill, _, bridge, _, pushed, *_ = make(tmp_path, FakeBridge(), enabled=set())
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert bridge.presses == [] and pushed == []


async def test_the_room_show_moving_the_desk_means_this_sends_nothing_but_the_clock_starts(tmp_path):
    shown = RoomShow(FakeScreens(), FakeLights(), FakeDesk(), ShowSettings(scenes=True, desk=True), noop)
    show_skill = SimpleNamespace(name="room_show", show=shown)
    skill, _, bridge, clock, *_ = make(tmp_path, FakeBridge(), show=show_skill)
    skill.settings.wake = True
    assert skill._show_moves_desk() and skill.mover.rise() is None
    assert bridge.presses == []
    shown.settings.desk = False  # the show lets go of the desk, but the clock is already running
    assert skill.mover.rise() is None
    clock.now += 31 * 60
    await settle(skill.mover.rise())
    assert bridge.presses == M4


async def test_a_plain_stop_just_after_a_wake_move_reaches_the_desk(tmp_path):
    skill, desk, bridge, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake = True
    await settle(skill.mover.rise())
    assert await desk.stop_now("stop") == "Stopped." and bridge.stops == 1


async def test_the_kill_switch_drops_a_move_that_is_not_sent_yet(tmp_path):
    skill, _, bridge, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake = True
    task = skill.mover.rise()
    await skill.stop_now(None)  # before the task has run
    await asyncio.gather(task, return_exceptions=True)
    assert bridge.presses == [] and task.cancelled()


async def test_ordinary_words_do_not_drop_a_move_but_a_stop_does(tmp_path):
    skill, _, bridge, *_ = make(tmp_path, FakeBridge())
    skill.settings.wake = True
    task = skill.mover.rise()
    assert await skill.stop_now("what time is it") is None
    await task
    assert bridge.presses == M4
    skill.mover._last_sent.clear()
    task = skill.mover.rise()
    await skill.stop_now("stop")
    await asyncio.gather(task, return_exceptions=True)
    assert bridge.presses == M4 and task.cancelled()


async def test_waking_never_waits_for_the_desk(tmp_path):
    bridge = SlowBridge()
    skill, *_ = make(tmp_path, bridge)
    skill.settings.wake = True
    task = skill.mover.rise()
    assert task is not None and not task.done()  # the hook returned at once
    bridge.gate.set()
    await task


async def test_a_stop_while_the_bridge_takes_the_press_still_starts_the_clock(tmp_path):
    bridge = SlowBridge()
    skill, _, _, _, pushed, *_ = make(tmp_path, bridge)
    skill.settings.wake = True
    task = skill.mover.rise()
    await bridge.started.wait()
    await skill.stop_now("stop")  # the press is already at the bridge: it finishes and is counted
    bridge.gate.set()
    await asyncio.gather(task, return_exceptions=True)
    await skill.mover.close()
    assert skill.mover.rise() is None and bridge.presses == M4 and pushed == []


async def test_a_wake_while_the_sleep_move_is_on_its_way_sends_nothing_more(tmp_path, caplog):
    bridge = SlowBridge()
    skill, *_ = make(tmp_path, bridge)
    skill.settings.wake = skill.settings.sleep = True
    first = skill.mover.sleep()
    await bridge.started.wait()
    with caplog.at_level("INFO", logger="arvex.desk_wake"):
        assert skill.mover.rise() is None  # one move at a time, and the owner can read why in the log
    assert "still on its way" in caplog.text
    bridge.gate.set()
    await first
    assert bridge.presses == M1
