"""Desk up on wake and down on sleep (#1666), the voice switches and the saved settings."""

import json

import pytest

from arvex.skills._desk_wake_store import read_saved
from arvex.skills.desk_wake import NOT_ASKED, NOT_SET, SAVE_FAILED
from arvex.tools import Tier

from .desk_wake_kit import FakeBridge, make


async def switch_on(skill, ctx, which="wake"):
    return await skill.run(ctx, ("switch", which, True))


@pytest.mark.parametrize("text, want", [
    ("turn on desk up on wake", ("switch", "wake", True)),
    ("ARVEX, turn desk-up on wake off", ("switch", "wake", False)),
    ("turn on desk-down on sleep", ("switch", "sleep", True)),
    ("switch desk down on sleep off", ("switch", "sleep", False)),
    ("desk up on wake preset M3", ("preset", "wake", "m3")),
    ("desk down on sleep preset two", ("preset", "sleep", "m2")),
    ("is desk up on wake on?", ("status", "wake")),
    ("is desk-down on sleep on", ("status", "sleep")),
    ("desk up", None), ("turn it off", None), ("desk up on wake preset 9", None), ("turn on the desk", None),
    ("what is desk up on wake", None),
])
def test_match(tmp_path, text, want):
    assert make(tmp_path, FakeBridge())[0].match(text) == want


def test_turn_it_off_means_the_setting_just_talked_about_for_a_couple_of_minutes(tmp_path):
    skill, _, _, clock, *_ = make(tmp_path, FakeBridge())
    skill._last = ("sleep", clock.now)
    assert skill.match("turn it off") == ("switch", "sleep", False)
    clock.now += 121
    assert skill.match("turn it off") is None


def test_only_turning_on_needs_the_owner(tmp_path):
    skill = make(tmp_path, FakeBridge())[0]
    assert skill.tier_for(("switch", "wake", True)) is Tier.CONFIRM
    assert skill.tier_for(("switch", "wake", False)) is Tier.SAFE
    assert skill.tier_for(("preset", "wake", "m2")) is Tier.SAFE and skill.tier_for(("status", "wake")) is Tier.SAFE


async def test_turning_on_asks_and_is_kept_after_a_restart(tmp_path):
    skill, _, _, _, _, asked, ctx = make(tmp_path, FakeBridge())
    assert await switch_on(skill, ctx) == "Desk up on wake is on."
    assert asked == [{"which": "wake"}] and skill.settings.wake is True
    assert json.loads((tmp_path / "desk_wake.json").read_text(encoding="utf-8"))["wake"] is True
    again = make(tmp_path, FakeBridge())[0]
    assert again.settings.wake is True and again.settings.sleep is False


async def test_a_no_to_the_question_changes_nothing(tmp_path):
    skill, _, _, _, _, _, ctx = make(tmp_path, FakeBridge(), say_yes=False)
    assert await switch_on(skill, ctx, "sleep") == NOT_ASKED
    assert skill.settings.sleep is False and not (tmp_path / "desk_wake.json").exists()


async def test_turning_off_is_immediate(tmp_path):
    skill, _, _, _, _, asked, ctx = make(tmp_path, FakeBridge())
    skill.settings.wake = True
    assert await skill.run(ctx, ("switch", "wake", False)) == "Desk up on wake is off."
    assert asked == [] and skill.settings.wake is False


async def test_turning_on_without_a_bridge_says_it_isnt_set_up(tmp_path):
    skill, _, _, _, _, asked, ctx = make(tmp_path, None)
    assert await switch_on(skill, ctx) == NOT_SET
    assert asked == [] and skill.settings.wake is False


async def test_preset_pick_is_saved_and_status_reads_it_back(tmp_path):
    skill, _, _, _, _, _, ctx = make(tmp_path, FakeBridge())
    assert await skill.run(ctx, ("preset", "sleep", "m2")) == "Desk down on sleep will use preset 2."
    assert await skill.run(ctx, ("status", "sleep")) == "Desk down on sleep is off, preset 2."
    assert make(tmp_path, FakeBridge())[0].settings.sleep_preset == "m2"


async def test_a_failed_save_changes_nothing_and_says_so(tmp_path):
    skill, _, _, _, _, _, ctx = make(tmp_path, FakeBridge())
    skill.settings_file = tmp_path / "blocked" / "desk_wake.json"
    (tmp_path / "blocked").write_text("a file, not a folder", encoding="utf-8")
    assert await skill.run(ctx, ("switch", "wake", False)) == "Desk up on wake is off."  # already off: nothing to save
    skill.settings.wake = True
    assert await skill.run(ctx, ("switch", "wake", False)) == SAVE_FAILED
    assert skill.settings.wake is True


def test_env_sets_the_defaults_a_bad_value_falls_back_and_the_saved_file_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_DESK_UP_ON_WAKE", "true")
    monkeypatch.setenv("ARVEX_DESK_WAKE_PRESET", "m2")
    monkeypatch.setenv("ARVEX_DESK_SLEEP_PRESET", "m9")
    monkeypatch.setenv("ARVEX_DESK_WAKE_COOLDOWN_MIN", "5")
    monkeypatch.setenv("ARVEX_DESK_SLEEP_COOLDOWN_MIN", "-3")
    s = make(tmp_path, FakeBridge())[0].settings
    assert (s.wake, s.wake_preset, s.sleep_preset, s.wake_cooldown, s.sleep_cooldown) == (True, "m2", "m1", 300, 1800)
    (tmp_path / "desk_wake.json").write_text('{"v": 1, "wake": false, "wake_preset": "m3"}', encoding="utf-8")
    s = make(tmp_path, FakeBridge())[0].settings
    assert s.wake is False and s.wake_preset == "m3"


def test_a_broken_saved_file_means_nothing_saved(tmp_path):
    path = tmp_path / "desk_wake.json"
    assert read_saved(path) == {}
    path.write_text("not json", encoding="utf-8")
    assert read_saved(path) == {}
    path.write_text('{"wake": "yes", "sleep_preset": "m7", "sleep": true}', encoding="utf-8")
    assert read_saved(path) == {"sleep": True}


def test_the_desk_skill_does_not_take_these_phrases():
    from arvex.skills._desk_words import desk_command
    for text in ("turn on desk up on wake", "desk up on wake preset 3", "is desk down on sleep on"):
        assert desk_command(text) is None
