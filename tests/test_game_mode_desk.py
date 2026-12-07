"""Game mode and the desk and room show (#1944): a stop in the 1 s gap sends no second tap and leaves the screens
black, the voice lock and a pause keep the desk still, a show desk move is stopped first, and while game mode is
on the room show plays lights only and the follower refuses the leader's sand. Fakes only."""

import asyncio
import json
from types import SimpleNamespace

from arvex.actionlog import ActionLog
from arvex.skills import _show_screens
from arvex.skills._show_room import RoomShow, ShowSettings
from arvex.skills.desk import STOPPED, UNREACHABLE
from arvex.tools.policy import ToolPolicy

from .game_mode_fakes import build, say, settle
from .test_room_show import FakeDesk, FakeLights, FakeScreens
from .test_show_follow import hello, make, play
from .test_skill_desk import FakeBridge


async def test_stop_in_the_gap_sends_stop_and_no_second_tap_and_the_screens_stay_black():
    g = build()
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)] and g.gap.asked)  # in the 1 s gap
    assert await g.game.stop_now("stop") == STOPPED
    g.gap.open()
    await asyncio.sleep(0.02)
    assert g.bridge.presses == [("m2", 500)] and g.bridge.stops == 1
    assert g.black.hides == 0 and g.game.active()


async def test_the_stop_button_and_kill_switch_in_the_gap_stop_it_too():
    g = build(bridge=FakeBridge(ok=False))
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)])
    assert await g.game.stop_now(None) == UNREACHABLE  # the bridge said no: say so
    g.gap.open()
    await asyncio.sleep(0.02)
    assert g.bridge.presses == [("m2", 500)]


async def test_a_pause_in_the_gap_sends_no_second_tap():
    g = build()
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)] and g.gap.asked)
    g.brain.pause.paused = True  # the kill switch paused tools
    g.gap.open()
    await asyncio.sleep(0.02)
    assert g.bridge.presses == [("m2", 500)]


async def test_other_words_and_an_idle_desk_are_left_alone():
    g = build()
    assert await g.game.stop_now("stop") is None and await g.game.stop_now(None) is None
    await say(g, "game mode")
    assert await g.game.stop_now("what time is it") is None
    assert g.bridge.stops == 0


async def test_tools_paused_or_an_unknown_voice_keep_the_desk_still_but_the_screens_go_black():
    for kw in ({"paused": True}, {"voice_lock": "actions", "speaker": SimpleNamespace(trigger="wake", verdict="no")}):
        g = build(**kw)
        assert await say(g, "game mode") == "Game mode on."
        await asyncio.sleep(0.02)
        assert g.bridge.presses == [] and len(g.black.shows) == 1, kw


async def test_typed_in_arvexs_chat_moves_the_desk_with_the_voice_lock_on():
    g = build(voice_lock="actions", speaker=SimpleNamespace(trigger="typed", verdict="none"))
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)])


async def test_each_tap_and_stop_reaches_the_action_log(tmp_path):
    path = tmp_path / "actions.jsonl"
    g = build()
    g.brain.policy = ToolPolicy(actions=ActionLog(path))
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)] and path.exists() and path.read_text(encoding="utf-8"))
    await g.game.stop_now("desk stop")
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [(x["tool"], x["inputs"]["button"], x["ok"]) for x in lines] == [
        ("desk_press", "m2", True), ("desk_press", "stop", True)]


def with_show(g, sand_busy=False, desk_busy=False):
    screens, desk = FakeScreens(), FakeDesk()
    screens.playing, desk.moving = sand_busy, desk_busy
    show = RoomShow(screens, FakeLights(), desk, ShowSettings(scenes=True, desk=True), _push)
    g.ctx.assistant.skills.append(SimpleNamespace(name="room_show", show=show, role=None))
    return show


async def _push(text):
    pass


async def test_game_mode_ends_the_sand_and_a_show_desk_move_before_its_taps():
    g = build()
    show = with_show(g, sand_busy=True, desk_busy=True)
    await say(g, "game mode")
    await settle(lambda: g.bridge.presses == [("m2", 500)])
    assert show.desk.halts == 1 and show.screens.stops == 1


async def test_while_game_mode_is_on_the_wake_show_plays_lights_only():
    g = build()
    show = with_show(g)
    await say(g, "game mode")
    await show.wake("wake")
    assert show.lights.scenes == ["wake"] and show.screens.plays == [] and show.desk.moves == []
    g.gap.open()
    await say(g, "game mode off")
    await show.wake("wake")
    assert show.screens.plays and show.desk.moves == ["wake"]


async def test_the_follower_refuses_the_leaders_sand_while_game_mode_is_on(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)  # CI may have no tkinter; never imported here
    g = build()
    follower, spawn, _ = make()
    g.ctx.assistant.skills.append(SimpleNamespace(name="room_show_role", role=SimpleNamespace(follower=follower)))
    with_show(g)
    await say(g, "game mode")
    msg, _ = hello(follower)
    play(follower, msg)
    await asyncio.sleep(0.02)
    assert spawn.argvs == []
    await say(g, "game mode off")
    msg, _ = hello(follower)
    play(follower, msg, play_id="p2")
    await settle(lambda: len(spawn.argvs) == 1)
    await follower.close()


async def test_the_follower_is_told_about_game_mode_even_with_no_room_show_here():
    g = build()
    follower = SimpleNamespace(mode_active=lambda: False)
    g.ctx.assistant.skills.append(SimpleNamespace(name="room_show_role", role=SimpleNamespace(follower=follower)))
    await say(g, "game mode")
    assert follower.mode_active()
    await say(g, "game mode off")
    assert not follower.mode_active()
