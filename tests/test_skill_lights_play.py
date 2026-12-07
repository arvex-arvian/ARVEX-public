"""Playing and stopping a light scene (#1702) with fake lights and the real job manager: the kill switch and
"lights off" end it within a second, one scene at a time, the time cap, the paused switch, and the desk left alone."""

from __future__ import annotations

import asyncio
import logging
import time

from arvex.skills import _lights_base as B

from .lights_helpers import BLUE, RED, FakeLights, assistant_ctx, build, scene


def play(skill, ctx, text: str) -> str:
    return asyncio.run(_go(skill, ctx, text))


async def _go(skill, ctx, text: str) -> str:
    return await skill.run(ctx, skill.match(text))


def test_a_scene_plays_its_steps_in_order_and_loops():
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(loop=True)})

    async def go():
        ctx = assistant_ctx()
        assert await _go(skill, ctx, "party mode") == "Party scene on."
        assert [j.label for j in ctx.assistant.jobs.running()] == ["lights: party"]
        await asyncio.sleep(0.5)
        await ctx.assistant.jobs.cancel_all()

    asyncio.run(go())
    states = [state for zone, state in lights.calls if zone == "desk"]
    assert states[:3] == [RED, BLUE, RED]
    assert {zone for zone, _ in lights.calls} == {"desk", "shelf"}


def test_the_kill_switch_ends_a_scene_within_a_second_and_nothing_more_is_sent():
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(steps=((RED, 30), (BLUE, 30)), loop=True)})

    async def go():
        ctx = assistant_ctx()
        await _go(skill, ctx, "party mode")
        sent = len(lights.calls)
        started = time.monotonic()
        assert await ctx.assistant.jobs.cancel_all() == 1  # what "ARVEX, stop" runs
        assert time.monotonic() - started < 1.0
        await asyncio.sleep(0.3)
        assert len(lights.calls) == sent

    asyncio.run(go())


def test_lights_off_ends_the_scene_and_turns_every_zone_off_even_while_paused():
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(loop=True)})

    async def go():
        ctx = assistant_ctx()
        await _go(skill, ctx, "party mode")
        ctx.assistant.pause.pause()
        started = time.monotonic()
        assert await _go(skill, ctx, "lights off") == B.LIGHTS_OFF
        assert time.monotonic() - started < 1.0
        assert ctx.assistant.jobs.running() == []
        assert lights.calls[-2:] == [("desk", "off"), ("shelf", "off")]
        sent = len(lights.calls)
        await asyncio.sleep(0.5)
        assert len(lights.calls) == sent

    asyncio.run(go())


def test_a_new_scene_ends_the_one_playing():
    skill = build(scenes={"party": scene(loop=True), "calm": scene("calm", loop=True)})

    async def go():
        ctx = assistant_ctx()
        await _go(skill, ctx, "party mode")
        await _go(skill, ctx, "calm scene")
        assert [j.label for j in ctx.assistant.jobs.running()] == ["lights: calm"]
        await ctx.assistant.jobs.cancel_all()

    asyncio.run(go())


def test_paused_tools_start_nothing():
    lights = FakeLights()
    skill = build(lights)
    ctx = assistant_ctx()
    ctx.assistant.pause.pause()
    assert play(skill, ctx, "party mode") == B.PAUSED
    assert lights.calls == []


def test_too_many_jobs_says_so():
    skill = build(scenes={"party": scene(loop=True)})

    async def go():
        ctx = assistant_ctx(max_jobs=1)
        ctx.assistant.jobs.start_task("other", lambda: asyncio.sleep(5))
        assert await _go(skill, ctx, "party mode") == B.BUSY
        await ctx.assistant.jobs.cancel_all()

    asyncio.run(go())


def test_a_looping_scene_stops_at_its_time_limit():
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(loop=True, max_seconds=0.5)})

    async def go():
        ctx = assistant_ctx()
        await _go(skill, ctx, "party mode")
        await asyncio.sleep(1.0)
        assert ctx.assistant.jobs.running() == []

    asyncio.run(go())
    assert 2 <= len(lights.calls) <= 8


def test_a_scene_ends_when_the_lights_stop_answering(caplog):
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(loop=True)})

    async def go():
        ctx = assistant_ctx()
        await _go(skill, ctx, "party mode")
        lights.down = {"desk", "shelf"}
        await asyncio.sleep(0.6)
        assert ctx.assistant.jobs.running() == []

    with caplog.at_level(logging.WARNING):
        asyncio.run(go())
    assert "stopped answering" in caplog.text


def test_a_one_step_scene_needs_no_job_and_a_scene_for_no_known_zone_says_so():
    one = scene("glow", steps=((RED, 1),))
    nowhere = scene("nowhere")
    nowhere.steps[0].zones["garden"] = nowhere.steps[0].zones.pop("all")
    skill = build(scenes={"glow": one, "nowhere": nowhere})
    ctx = assistant_ctx()
    assert play(skill, ctx, "glow scene") == "Glow scene on."
    assert ctx.assistant.jobs.list() == []
    assert play(skill, ctx, "nowhere scene") == B.NOTHING_TO_PLAY


def test_a_named_zone_overrides_all_and_unknown_zones_are_skipped():
    lights = FakeLights()
    s = scene("mix", steps=((RED, 1),))
    s.steps[0].zones.update(shelf=BLUE, garden=BLUE)
    skill = build(lights, scenes={"mix": s})
    play(skill, assistant_ctx(), "mix scene")
    assert sorted(lights.calls) == [("desk", RED), ("shelf", BLUE)]


def test_a_desk_move_in_a_scene_is_logged_and_left_alone(caplog):
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(steps=((RED, 1),), desk="bounce")})
    with caplog.at_level(logging.INFO):
        assert play(skill, assistant_ctx(), "party mode") == "Party scene on."
    assert "desk stays put" in caplog.text


def test_without_a_job_manager_the_scene_still_stops():
    lights = FakeLights()
    skill = build(lights, scenes={"party": scene(steps=((RED, 30), (BLUE, 30)), loop=True)})

    async def go():
        ctx = assistant_ctx()
        ctx.assistant = None
        await _go(skill, ctx, "party mode")
        assert await skill.player.stop(None) is True
        assert await skill.player.stop(None) is False
        await skill.close()

    asyncio.run(go())
