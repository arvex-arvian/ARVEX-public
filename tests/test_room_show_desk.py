"""The desk in the room show, through the real assistant (#1719 part B): start-up, sleep and wake move it, stops
reach it (also while asleep), and a phone ask, "ARVEX, stop" or a restart after a crash never moves it."""

import asyncio
import json
import logging

import pytest

from arvex import lifeline
from arvex.actionlog import ActionLog
from arvex.assistant import Assistant, Event
from arvex.skills import SkillContext
from arvex.skills._desk_last import read_last, save_last
from arvex.skills._show_desk import STOP_WINDOW, attended_start
from arvex.skills._show_desk_rules import sleeping_may_move, waking_may_move
from arvex.skills.desk import STOPPED, DeskSkill
from arvex.skills.room_show import RoomShowSkill
from arvex.tools.policy import ToolPolicy

from .fakes import FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_desk_stop import GatedBrain, said
from .test_room_show import FakeLights
from .test_show_desk import build
from .test_skill_desk import M1, M4, FakeBridge


@pytest.fixture(autouse=True)
def _quick_preset_gap(monkeypatch):
    """These run on the real clock: the show's 2.5 s gap between the two preset clicks (#1977) is cut short here."""
    monkeypatch.setattr("arvex.skills._show_desk.SHOW_PRESET_GAP", 0.05)


@pytest.fixture(autouse=True)
def _no_preset_gap(monkeypatch):
    """The real assistant sleeps for real: no 1 s gap between a preset's two presses (timed in test_show_desk)."""
    monkeypatch.setattr("arvex.skills._desk_bridge.PRESET_GAP", 0.0)


def start(running, tmp_path, bridge=None, last="m1"):  # noqa: F811
    if last:
        save_last(last)  # "m1": the wake goes to M4 straight away, without the 30 s lowering
    hub, brain, bridge = RecordingHub(), GatedBrain(), bridge or FakeBridge()
    ctx = SkillContext(hub=hub)
    desk, show = DeskSkill(bridge), RoomShowSkill(settings_file=tmp_path / "room_show.json")
    desk.setup(ctx)
    show.setup(ctx)
    show.settings.scenes = show.settings.desk = True
    show.show.lights = FakeLights()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[desk, show],
                                  skill_context=ctx))
    ctx.assistant = assistant
    return hub, brain, bridge, show, assistant


async def asleep(hub, assistant, trigger="typed"):
    await wait_for(lambda: hub.states()[-1:] == ["idle"])
    assistant.ask("go to sleep", trigger)
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])


async def test_start_up_lifts_sleep_lowers_and_waking_lifts_again(running, tmp_path):  # noqa: F811
    hub, brain, bridge, _, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)  # the real start-up
    await asleep(hub, assistant)
    await wait_for(lambda: bridge.presses[-2:] == M1)
    await wait_for(lambda: read_last() == "m1")
    assistant.ask("what time is it")
    await wait_for(lambda: bridge.presses == M4 + M1 + M4 and brain.prompts)
    assert bridge.stops == 0


async def test_a_phone_sleep_and_a_phone_wake_never_move_the_desk(running, tmp_path):  # noqa: F811
    hub, brain, bridge, _, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)
    await asleep(hub, assistant, "remote")
    assistant.ask("what time is it", "remote")
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert bridge.presses == M4


async def test_the_stop_button_while_asleep_stops_the_m1_move(running, tmp_path):  # noqa: F811
    hub, _, bridge, _, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)  # the start-up move is done before the sleep replaces it
    await asleep(hub, assistant)
    await wait_for(lambda: bridge.presses[-2:] == M1)
    assistant.stop()
    await wait_for(lambda: bridge.stops == 1)
    await wait_for(lambda: read_last() == "unknown")  # the next wake lowers first


async def test_arvex_stop_while_asleep_stops_the_desk_and_never_lifts_it(running, tmp_path):  # noqa: F811
    hub, _, bridge, show, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)  # the start-up move is done before the sleep replaces it
    await asleep(hub, assistant)
    await wait_for(lambda: bridge.presses[-2:] == M1)
    wakes, real_wake = [], show.show.wake
    show.show.wake = lambda why, desk=True: wakes.append(desk) or real_wake(why, desk)
    assistant.events.put_nowait(Event("wake", "stop"))
    await wait_for(lambda: bridge.stops >= 1)
    await wait_for(lambda: hub.states()[-1:] == ["idle"])
    assert wakes == [False]  # the wake show never even starts a desk move, so no race with the stop
    assert bridge.presses == M4 + M1


async def test_a_plain_stop_during_a_show_move_stops_the_desk_first(running, tmp_path):  # noqa: F811
    hub, brain, bridge, _, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4 and hub.states()[-1:] == ["idle"])
    assistant.ask("stop")
    await wait_for(lambda: said(hub) == [STOPPED])
    assert bridge.stops == 1 and brain.prompts == []


async def test_a_voice_desk_command_takes_over_from_the_lowering(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("arvex.skills._show_desk.LOWER_EVERY", 0.05)
    hub, _, bridge, show, assistant = start(running, tmp_path, last=None)
    await wait_for(lambda: len(bridge.presses) >= 2 and hub.states()[-1:] == ["idle"])
    assistant.ask("desk up")
    await wait_for(lambda: ("up", 1000) in bridge.presses)
    await wait_for(lambda: show.show._desk_task is None or show.show._desk_task.done())
    up = bridge.presses.index(("up", 1000))
    assert bridge.presses[up + 1:] == [] and read_last() == "unknown"


async def test_no_desk_url_skips_the_desk_and_the_lights_still_play(running, tmp_path, caplog):  # noqa: F811
    caplog.set_level(logging.INFO, "arvex.room_show")
    hub, _, _, show, assistant = start(running, tmp_path)
    assistant.skills[0].bridge = None  # ARVEX_DESK_URL blank: the desk skill has no bridge
    await asleep(hub, assistant)
    await wait_for(lambda: show.show.lights.scenes[-1:] == ["sleep"])
    await wait_for(lambda: "desk part skipped (ARVEX_DESK_URL not set)" in caplog.text)


class HangingBridge(FakeBridge):
    async def press(self, button, ms):
        self.presses.append((button, ms))
        await asyncio.sleep(3600)  # the bridge never answers


async def test_a_hanging_bridge_never_delays_listening(running, tmp_path):  # noqa: F811
    hub, brain, bridge, _, assistant = start(running, tmp_path, HangingBridge())
    await wait_for(lambda: bridge.presses == M4[:1])  # the wake press never answers, so no preset press
    await asleep(hub, assistant)
    assistant.ask("what time is it")
    await wait_for(lambda: brain.prompts == ["what time is it"], timeout=2.0)


async def test_stop_now_leaves_other_words_and_an_idle_desk_alone(running, tmp_path):  # noqa: F811
    hub, _, bridge, show, _ = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4 and not show.show.desk._moving)  # the move has saved and ended
    assert await show.stop_now("what time is it") is None and bridge.stops == 0
    show.show.desk._last_press -= 60  # the M4 travel is long over
    for text in ("stop", None):
        assert await show.stop_now(text) is None
    assert bridge.stops == 0


async def test_desk_moves_off_stops_a_show_move(running, tmp_path):  # noqa: F811
    _, _, bridge, show, _ = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)
    await show.run(SkillContext(), ("desk", False))
    assert bridge.stops == 1 and show.settings.desk is False


def test_what_woke_arvex_decides_if_the_desk_may_rise():
    assert waking_may_move("", "") and waking_may_move("typed", "what time is it")
    assert not waking_may_move("remote", "what time is it") and not waking_may_move("internal", "emergency stop")
    for stop in ("stop", "desk stop", "stop everything", "halt"):
        assert not waking_may_move("", stop), stop


def test_a_phone_moves_the_desk_only_when_the_owner_opted_in(monkeypatch):
    assert not sleeping_may_move("remote", True) and not waking_may_move("remote", "wake up")  # off by default
    monkeypatch.setenv("ARVEX_SHOW_DESK_REMOTE", "true")
    assert sleeping_may_move("remote", True) and not sleeping_may_move("remote")  # "turn off all screens"
    for ask in ("are you there", "awake", "I'm back"):
        assert not waking_may_move("remote", ask), ask
    assert waking_may_move("remote", "wake up") and waking_may_move("remote", "ARVEX.")
    assert not waking_may_move("remote", "what time is it")  # an ordinary ask that only happens to wake it
    for stop in ("stop", "desk stop", "stop everything", "halt"):
        assert not waking_may_move("remote", stop), stop
    assert not sleeping_may_move("internal") and not waking_may_move("internal", "")
    monkeypatch.setenv("ARVEX_UNATTENDED_START", "1")
    assert attended_start() is False  # the phone's Start button stays out of it


async def test_a_phone_sleep_and_wake_move_the_desk_when_opted_in(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ARVEX_SHOW_DESK_REMOTE", "true")
    hub, brain, bridge, _, assistant = start(running, tmp_path)
    await wait_for(lambda: bridge.presses == M4)
    await asleep(hub, assistant, "remote")
    await wait_for(lambda: bridge.presses == M4 + M1)
    await wait_for(lambda: read_last() == "m1")
    assistant.ask("wake up", "remote")
    await wait_for(lambda: bridge.presses == M4 + M1 + M4)


def test_a_restart_after_a_crash_leaves_the_desk_alone(monkeypatch):
    for ended, keep_running, attended in ((None, "", True), (lifeline.QUIT, "", True),
                                          (lifeline.CRASHED, "", False), (lifeline.CLOSED, "", True),
                                          (lifeline.CLOSED, "1", False), (lifeline.RUNNING, "1", False)):
        monkeypatch.setenv("ARVEX_KEEP_RUNNING", keep_running)
        monkeypatch.setattr(lifeline, "_previous", [ended])
        assert attended_start() is attended, (ended, keep_running)


async def test_every_show_press_and_stop_reaches_the_action_log(tmp_path):
    path = tmp_path / "actions.jsonl"
    save_last("m1")
    desk, _, _ = build(policy=ToolPolicy(actions=ActionLog(path)))
    await desk.move("wake")
    await desk.halt()
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [(x["tool"], x["inputs"]["button"], x["ok"], x["tier"]) for x in lines] == [
        ("desk_press", "m4", True, "safe"), ("desk_press", "m4", True, "safe"), ("desk_press", "stop", True, "safe")]


async def test_busy_lasts_while_a_preset_may_still_travel():
    save_last("m1")
    desk, _, clock = build()
    await desk.move("wake")
    assert desk.busy()
    clock.t += STOP_WINDOW
    assert not desk.busy()


def test_watch_exit_keeps_how_the_last_run_ended(tmp_path):
    exit_file = tmp_path / "lifeline.json"
    lifeline.mark_exit(lifeline.CRASHED, exit_file)
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    assert lifeline.previous_exit() == lifeline.CRASHED
    assert lifeline._read(exit_file)["state"] == lifeline.RUNNING


def test_a_phone_start_never_moves_the_desk(monkeypatch):
    # 24 Nov: the phone's Start tried to move the desk; only a wrong desk address stopped it (#2001)
    monkeypatch.setenv("ARVEX_UNATTENDED_START", "1")
    assert attended_start() is False
