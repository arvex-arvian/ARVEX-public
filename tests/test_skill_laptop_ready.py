"""Is the laptop ready? (#1121): the heartbeats read from files, no network, a fake clock."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.skills import SkillContext
from arvex.skills.laptop_ready import (
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_ENV_OFF,
    SAID_OFF,
    SAID_ON,
    SAID_SAVE_FAILED,
    LaptopReadySkill,
)
from arvex.tools import Tier
from arvex.watch.rc_warm import Beat, beat_dict, read_setting, save_beat

NOW = datetime(2026, 11, 9, 1, 0, tzinfo=timezone.utc)


def make(tmp_path, env=""):
    skill = LaptopReadySkill(tmp_path, now=lambda: NOW)
    if env:
        import os

        os.environ["ARVEX_RC_KEEPWARM"] = env
    assert skill.setup(SkillContext())
    return skill


def beat(laptop, status="alive", age=0, since=3, fails=0):
    return Beat(laptop, NOW - timedelta(minutes=age), status, fails, NOW - timedelta(minutes=since))


def write(tmp_path, own=None, private=None):
    if own is not None:
        save_beat(tmp_path / "rc_heartbeat.json", own)
    if private is not None:
        (tmp_path / "rc_beats.json").write_text(json.dumps({"v": 1, "beats": {"PRIVATE": beat_dict(private)}}))


@pytest.mark.parametrize("said,want", [
    ("ARVEX, is the laptop ready?", "status"), ("are the laptops ready", "status"),
    ("is PRIVATE ready?", "PRIVATE"), ("Is the private laptop ready", "PRIVATE"), ("is dilshan ready", "DILSHAN"),
    ("ARVEX, stop keeping the laptop warm", "off"), ("don't keep the laptops warm", "off"),
    ("keep the laptop warm", "on"), ("please start keeping the laptops warm", "on"),
])
def test_it_hears_its_phrases(tmp_path, said, want):
    assert make(tmp_path).match(said) == want


@pytest.mark.parametrize("said", [
    "how is the laptop", "keep the laptop awake", "is the laptop ready to be sold", "is the pizza ready",
    "move this to the laptop", "why is the laptop never ready when I need it",
])
def test_it_leaves_near_misses_alone(tmp_path, said):
    assert make(tmp_path).match(said) is None


async def test_both_laptops_answered_from_their_beats(tmp_path):
    write(tmp_path, own=beat("DILSHAN"), private=beat("PRIVATE", "restarted", since=3))
    said = await make(tmp_path).run(SkillContext(), "status")
    assert said == "DILSHAN is ready. PRIVATE dropped 3 minutes ago, restarting."


async def test_an_old_or_missing_beat_is_cant_tell(tmp_path):
    write(tmp_path, private=beat("PRIVATE", age=6))
    skill = make(tmp_path)
    assert await skill.run(SkillContext(), "PRIVATE") == "I can't tell if PRIVATE is ready."
    assert await skill.run(SkillContext(), "DILSHAN") == "I can't tell if DILSHAN is ready."


async def test_a_broken_beats_file_is_cant_tell(tmp_path):
    (tmp_path / "rc_beats.json").write_text("{broken")
    assert await make(tmp_path).run(SkillContext(), "PRIVATE") == "I can't tell if PRIVATE is ready."


async def test_the_switch_is_saved_and_stays(tmp_path):
    skill = make(tmp_path)
    assert await skill.run(SkillContext(), "on") == SAID_ALREADY_ON
    assert await skill.run(SkillContext(), "off") == SAID_OFF
    assert read_setting(tmp_path / "rc_keepwarm.json") is False
    again = make(tmp_path)  # after a restart
    assert await again.run(SkillContext(), "off") == SAID_ALREADY_OFF
    assert await again.run(SkillContext(), "on") == SAID_ON
    assert read_setting(tmp_path / "rc_keepwarm.json") is True


async def test_the_env_off_is_said_not_overridden(tmp_path):
    skill = make(tmp_path, env="off")
    assert await skill.run(SkillContext(), "on") == SAID_ENV_OFF
    assert await skill.run(SkillContext(), "off") == SAID_ALREADY_OFF
    assert not (tmp_path / "rc_keepwarm.json").exists()


async def test_a_save_that_fails_says_nothing_changed(tmp_path):
    (tmp_path / "rc_keepwarm.json").mkdir()
    assert await make(tmp_path).run(SkillContext(), "off") == SAID_SAVE_FAILED


def test_switching_needs_dilshans_voice_but_asking_doesnt(tmp_path):
    skill = make(tmp_path)
    assert skill.tier_for("on") is Tier.CONFIRM and skill.tier_for("off") is Tier.CONFIRM
    assert skill.tier_for("status") is Tier.SAFE and skill.tier_for("PRIVATE") is Tier.SAFE
