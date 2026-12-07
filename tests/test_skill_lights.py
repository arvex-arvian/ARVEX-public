"""The lights skill by voice (#1702), with fake lights: phrases, replies, no lights set up, lights that are off or
hang (the reply still starts within 2 s), and the setup paths. Playing and stopping: test_skill_lights_play.py."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from arvex.scenes import load_scenes
from arvex.skills import SkillContext, discover
from arvex.skills import _lights_base as B
from arvex.skills.lights import LightsSkill

from .lights_helpers import ZONES, FakeLights, assistant_ctx, build


def say(skill: LightsSkill, text: str, ctx: SkillContext | None = None) -> str:
    request = skill.match(text)
    assert request is not None, text
    return asyncio.run(skill.run(ctx or SkillContext(), request))


def shipped() -> LightsSkill:
    return build(scenes=load_scenes())


def test_is_discovered():
    assert LightsSkill in discover("arvex.skills")


@pytest.mark.parametrize("text, want", [
    ("party mode", ("scene", "party")), ("Hey ARVEX, party mode please", ("scene", "party")),
    ("dance", ("scene", "party")), ("Let's dance!", ("scene", "party")), ("start the party", ("scene", "party")),
    ("wake scene", ("scene", "wake")), ("lights to wake", ("scene", "wake")), ("sleep scene", ("scene", "sleep")),
    ("play the sleep scene", ("scene", "sleep")), ("party scene", ("scene", "party")),
    ("lights off", ("off", "")), ("turn the lights off", ("off", "")), ("turn off all the lights", ("off", "")),
    ("stop the lights", ("off", "")), ("stop party mode", ("off", "")), ("party mode off", ("off", "")),
    ("what scenes do you have", ("list", "")), ("Which scenes have you got?", ("list", "")),
    ("list the scenes", ("list", "")),
])
def test_phrases_match(text, want):
    assert shipped().match(text) == want


@pytest.mark.parametrize("text", [
    "is it party mode time", "what is party mode", "lights", "turn the lights on", "lights off in an hour please",
    "party", "desk lights", "wake up", "go to sleep", "stop", "the disco scene", "lights to disco", "",
])
def test_near_misses_are_not_taken(text):
    assert shipped().match(text) is None


def test_what_scenes_lists_them_and_says_when_there_are_none():
    assert say(shipped(), "what scenes do you have") == "I have the party, sleep and wake scenes."
    assert say(build(scenes={}), "list the scenes") == B.NO_SCENES


def test_the_zones_file_in_the_repo_is_an_example_and_sends_nothing(monkeypatch):
    monkeypatch.delenv("ARVEX_LIGHTS_ZONES", raising=False)
    lights = FakeLights()
    skill = LightsSkill(lights)
    assert skill.setup(SkillContext()) is True
    assert skill.zones == {}
    assert say(skill, "party mode") == B.NOT_SET
    assert say(skill, "lights off") == B.NOT_SET
    assert lights.calls == []


def test_the_example_zones_have_a_valid_shape_and_private_addresses_only():
    data = json.loads(B.ZONES_FILE.read_text(encoding="utf-8"))
    assert data["example"] is True
    del data["example"]
    zones = B.parse_zones(data)
    assert all(str(z.host).startswith("192.168.") for z in zones.values())


def test_switched_off_says_so_and_sends_nothing(monkeypatch):
    monkeypatch.setenv("ARVEX_LIGHTS", "false")
    lights = FakeLights()
    skill = build(lights, scenes=load_scenes())
    assert say(skill, "party mode") == B.SWITCHED_OFF
    assert say(skill, "lights off") == B.SWITCHED_OFF
    assert lights.calls == []


def test_every_light_down_is_one_short_line_and_no_job():
    ctx = assistant_ctx()
    skill = build(FakeLights(down=("desk", "shelf")))
    assert say(skill, "party mode", ctx) == B.NO_ANSWER
    assert ctx.assistant.jobs.list() == []
    assert say(skill, "lights off", ctx) == B.NO_ANSWER


def test_one_light_down_is_named_and_the_rest_play():
    lights = FakeLights(down=("shelf",))
    skill = build(lights, scenes=load_scenes())
    assert say(skill, "wake scene") == "Wake scene on, but the shelf lights didn't answer."
    assert [c[0] for c in lights.calls] == ["desk"]


def test_a_hanging_controller_still_gets_a_reply_within_the_step_timeout():
    # #1978: the step timeout is 3 s now (a busy PC at start-up needed it), so a hung controller costs that once
    skill = build(FakeLights(hang=("desk", "shelf")))
    started = time.monotonic()
    assert say(skill, "party mode", assistant_ctx()) == B.NO_ANSWER
    assert time.monotonic() - started < B.TIMEOUT + 1.0


def test_setup_reads_the_zones_file_from_the_setting(tmp_path, monkeypatch):
    path = tmp_path / "zones.json"
    path.write_text(json.dumps({"zones": {"desk": {"host": "10.0.0.7"}}}), encoding="utf-8")
    monkeypatch.setenv("ARVEX_LIGHTS_ZONES", str(path))
    skill = LightsSkill(FakeLights(), scenes={})
    assert skill.setup(SkillContext()) is True
    assert list(skill.zones) == ["desk"] and str(skill.zones["desk"].host) == "10.0.0.7"


@pytest.mark.parametrize("content", ["{not json", "[1]", json.dumps({"zones": {"desk": {"host": "lights.local"}}})])
def test_a_bad_or_missing_zones_file_means_no_lights_not_a_crash(tmp_path, content):
    bad = tmp_path / "zones.json"
    bad.write_text(content, encoding="utf-8")
    for path in (bad, tmp_path / "missing.json"):
        skill = LightsSkill(FakeLights(), scenes={}, zones_file=path)
        assert skill.setup(SkillContext()) is True and skill.zones == {}


@pytest.mark.parametrize("raw, want", [("abc", B.TIMEOUT), ("5", B.MAX_TIMEOUT), ("0", B.MIN_TIMEOUT), ("0.5", 0.5)])
def test_the_timeout_setting_is_clamped_and_a_bad_one_falls_back(monkeypatch, raw, want):
    monkeypatch.setenv("ARVEX_LIGHTS_TIMEOUT", raw)
    skill = LightsSkill(scenes={}, zones=ZONES)
    assert skill.setup(SkillContext()) is True
    assert skill.adapter.timeout == pytest.approx(want)
    assert skill.player.frame_timeout == pytest.approx(want + B.FRAME_SLACK)


def test_lights_commands_are_safe_and_never_go_to_claude():
    skill = shipped()
    assert skill.tier_for(skill.match("party mode")).value == "safe"
    assert skill.tools() == []


@pytest.mark.parametrize("old", [
    {"wled_host": "192.168.1.101", "zones": {"desk_front": [233, 299], "ps5": [233, 254]}},
    {"zones": {"desk_front": [233, 299]}},
])
def test_the_old_prototype_zones_file_says_so_in_one_clear_line(tmp_path, caplog, old):
    """#1978: PRIVATE's old file turned the lights off with only a puzzling zone error in the log."""
    path = tmp_path / "lights_zones.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(ValueError, match="old prototype shape"):
        B.load_zones(path)
    skill = LightsSkill(FakeLights(), scenes={}, zones_file=path)
    with caplog.at_level("WARNING"):
        assert skill.setup(SkillContext()) is True and skill.zones == {}
    lines = [r.getMessage() for r in caplog.records if "old prototype shape" in r.getMessage()]
    assert len(lines) == 1 and "segment" in lines[0] and "docs/scenes.md" in lines[0]


@pytest.mark.parametrize("zones", [["desk_front"], "desk", None, {}])
def test_zones_that_are_not_an_object_of_zones_are_a_plain_error_not_a_crash(zones):
    """PR 2111 review: a list or a string used to raise AttributeError, which dropped the whole Lights skill."""
    with pytest.raises(ValueError, match="zones must name"):
        B.parse_zones({"zones": zones})


def test_a_stray_wled_host_beside_new_shape_zones_still_loads():
    zones = B.parse_zones({"wled_host": "10.0.0.7", "zones": {"desk": {"host": "10.0.0.7"}}})
    assert list(zones) == ["desk"]
