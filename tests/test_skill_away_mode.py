"""Away mode (#808) with a fake power plan: no real PC settings change."""

from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.commands import wake_up_command
from arvex.skills import SkillContext, discover
from arvex.skills.away_mode import (
    HIBERNATE,
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_BROKEN,
    SAID_FAILED,
    SAID_NOT_WINDOWS,
    SAID_OFF,
    SAID_ON,
    SAID_RESTORE_FAILED,
    SAID_STATUS_OFF,
    STANDBY,
    AwayModeSkill,
    UnavailablePowerAdapter,
    away_command,
)

NOW = dt.datetime(2026, 11, 2, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=11)))
PLAN, OTHER = "381b4222-f694-41f0-9685-ff5bb260df2e", "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


class FakePower:
    def __init__(self, scheme=PLAN, fail_on=None):
        self.scheme = scheme
        self.values = {(PLAN, STANDBY): 1800, (PLAN, HIBERNATE): 3600, (OTHER, STANDBY): 600, (OTHER, HIBERNATE): 0}
        self.fail_on = fail_on  # (setting, seconds) that raises
        self.writes: list[tuple[str, str, int]] = []

    def active_scheme(self):
        return self.scheme

    def read_ac(self, scheme, setting):
        return self.values[(scheme, setting)]

    def write_ac(self, scheme, setting, seconds):
        if self.fail_on == (setting, seconds):
            raise OSError("access denied")
        self.writes.append((scheme, setting, seconds))
        self.values[(scheme, setting)] = seconds


def build(tmp_path, power=None):
    power = power or FakePower()
    log_path = tmp_path / "actions.jsonl"
    skill = AwayModeSkill(power, tmp_path / "away_mode.json", clock=lambda: NOW)
    ctx = SkillContext(assistant=SimpleNamespace(brain=SimpleNamespace(policy=SimpleNamespace(
        actions=ActionLog(log_path)))))
    skill.setup(ctx)
    return skill, ctx, power, log_path


async def say(skill, ctx, text):
    return await skill.run(ctx, skill.match(text))


def test_found_automatically():
    assert AwayModeSkill in discover("arvex.skills")
    assert AwayModeSkill.guest_ok is False


@pytest.mark.parametrize("text, kind", [
    ("ARVEX, I'm going away", "on"), ("I'm going on a trip", "on"), ("keep the PC awake", "on"),
    ("keep the computer awake please", "on"), ("turn on away mode", "on"),
    ("I'm back home", "off"), ("I'm home", "off"), ("let the PC sleep again", "off"), ("turn off away mode", "off"),
    ("is away mode on?", "status"), ("is the PC staying awake", "status"),
])
def test_commands(text, kind):
    assert away_command(text) == kind


@pytest.mark.parametrize("text", ["I'm back", "keep me awake", "is the PC awake",
                                  "I'm going away for the weekend, remind me to pack my charger",
                                  "what is away mode", "I'm going"])
def test_near_misses_are_not_ours(text):
    assert away_command(text) is None


def test_bare_im_back_stays_the_wake_up_phrase():
    assert wake_up_command("I'm back")


async def test_going_away_saves_then_sets_never(tmp_path):
    skill, ctx, power, log_path = build(tmp_path)
    assert await say(skill, ctx, "I'm going away") == SAID_ON
    saved = json.loads((tmp_path / "away_mode.json").read_text(encoding="utf-8"))
    assert saved == {"version": 1, "scheme": PLAN, "standby_ac": 1800, "hibernate_ac": 3600,
                     "since": "2026-11-02T09:00:00+11:00"}
    assert power.values[(PLAN, STANDBY)] == 0 and power.values[(PLAN, HIBERNATE)] == 0
    line = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    assert line["tool"] == "away_mode" and line["inputs"] == {"mode": "on"} and line["ok"] is True


async def test_status(tmp_path):
    skill, ctx, _, _ = build(tmp_path)
    assert await say(skill, ctx, "is away mode on") == SAID_STATUS_OFF
    await say(skill, ctx, "I'm going away")
    assert await say(skill, ctx, "is away mode on") == "Away mode is on, since Monday 2 November."


async def test_going_away_twice_keeps_the_first_saved_values(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    await say(skill, ctx, "I'm going away")
    power.values[(PLAN, STANDBY)] = 900  # Windows Update reset the plan
    assert await say(skill, ctx, "keep the PC awake") == SAID_ALREADY_ON
    assert power.values[(PLAN, STANDBY)] == 0
    assert json.loads((tmp_path / "away_mode.json").read_text(encoding="utf-8"))["standby_ac"] == 1800


async def test_back_restores_the_saved_plan_even_after_a_switch(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    await say(skill, ctx, "I'm going away")
    power.scheme = OTHER  # the plan was switched while away
    assert await say(skill, ctx, "I'm back home") == SAID_OFF
    assert power.values[(PLAN, STANDBY)] == 1800 and power.values[(PLAN, HIBERNATE)] == 3600
    assert power.values[(OTHER, STANDBY)] == 600
    assert not (tmp_path / "away_mode.json").exists()


async def test_back_with_nothing_saved_changes_nothing(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    assert await say(skill, ctx, "I'm back home") == SAID_ALREADY_OFF
    assert power.writes == []


async def test_a_failed_write_puts_back_what_changed(tmp_path):
    skill, ctx, power, _ = build(tmp_path, FakePower(fail_on=(HIBERNATE, 0)))
    assert await say(skill, ctx, "I'm going away") == SAID_FAILED
    assert power.values[(PLAN, STANDBY)] == 1800 and power.values[(PLAN, HIBERNATE)] == 3600
    assert not (tmp_path / "away_mode.json").exists()


async def test_a_failed_restore_keeps_the_file_for_a_retry(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    await say(skill, ctx, "I'm going away")
    power.fail_on = (HIBERNATE, 3600)
    assert await say(skill, ctx, "I'm back home") == SAID_RESTORE_FAILED
    assert (tmp_path / "away_mode.json").exists()
    power.fail_on = None
    assert await say(skill, ctx, "I'm back home") == SAID_OFF


async def test_broken_file_counts_as_on_and_is_left_alone(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    (tmp_path / "away_mode.json").write_text("{nope", encoding="utf-8")
    assert await say(skill, ctx, "I'm back home") == SAID_BROKEN
    assert (tmp_path / "away_mode.json").exists() and power.writes == []
    assert await say(skill, ctx, "is away mode on") == "Away mode is on."


async def test_file_that_cannot_be_written_changes_nothing(tmp_path):
    skill, ctx, power, _ = build(tmp_path)
    skill.path = tmp_path / "file.txt" / "away_mode.json"
    (tmp_path / "file.txt").write_text("in the way", encoding="utf-8")
    assert await say(skill, ctx, "I'm going away") == SAID_FAILED
    assert power.writes == []


async def test_reading_the_plan_fails(tmp_path):
    class Broken(FakePower):
        def active_scheme(self):
            raise OSError("no")

    skill, ctx, _, _ = build(tmp_path, Broken())
    assert await say(skill, ctx, "I'm going away") == SAID_FAILED


async def test_not_windows(tmp_path):
    skill = AwayModeSkill(UnavailablePowerAdapter(), tmp_path / "away.json")
    for text in ("I'm going away", "I'm back home", "is away mode on"):
        assert await say(skill, SkillContext(), text) == SAID_NOT_WINDOWS
    assert not (tmp_path / "away.json").exists()


@pytest.mark.parametrize("request_, tier", [("on", "confirm"), ("off", "confirm"), ("status", "safe")])
def test_on_and_off_are_held_by_voice_lock(request_, tier):
    from arvex.skills.away_mode import AwayModeSkill

    assert AwayModeSkill().tier_for(request_).value == tier
