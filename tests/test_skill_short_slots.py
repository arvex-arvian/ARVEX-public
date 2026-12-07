"""Shorts settings by voice (#1054): the voiceover voice and each channel's posting slot, kept across a restart.
tmp_path only; no network, microphone or API key."""

import asyncio
import json
from datetime import time

import pytest

from arvex.commands import preset_command, voice_command
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills import short_slots as ss
from arvex.skills.short_slots import ShortSlotsSkill, clock, parse_time
from arvex.youtube import slots
from arvex.youtube.upload import UPLOADED_LOG


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "shorts"
    path.mkdir()
    return path


def say(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), request)]

    [line] = asyncio.run(go())
    return line


def test_found_automatically_and_before_the_shorts_skill():
    names = [c.__name__ for c in discover()]
    assert names.index("ShortSlotsSkill") < names.index("ShortsSkill")  # "when does Nova post?" is answered here


# ---------------------------------------------------------------- the settings file


def test_settings_default_and_survive_a_restart(root):
    assert slots.load(root) == slots.ShortsSettings("edge", {})
    slots.save(root, slots.ShortsSettings("own", {"nova": time(13, 0)}))
    assert (root.parent / slots.SETTINGS).is_file()
    again = slots.load(root)
    assert again.voice == "own" and again.slot("nova") == time(13, 0) and again.slot("byte") == time(12, 0)


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({"voice": "clone", "slots": {"nova": "25:00",
                                                                                           "zed": "10:00"}})])
def test_a_broken_settings_file_gives_the_defaults(root, text):
    (root.parent / slots.SETTINGS).write_text(text, encoding="utf-8")
    settings = slots.load(root)
    assert settings.voice == "edge" and settings.slots == {}


def test_the_time_zone_is_melbourne_or_an_error(monkeypatch):
    assert str(slots.zone()) == "Australia/Melbourne"

    def missing(key):
        raise slots.ZoneInfoNotFoundError(key)

    monkeypatch.setattr(slots, "ZoneInfo", missing)
    with pytest.raises(slots.SlotError):
        slots.zone()


# ---------------------------------------------------------------- the Shorts voice


def test_switching_the_shorts_voice_survives_a_restart(root):
    skill = ShortSlotsSkill(root)
    assert say(skill, "use your own voice for Shorts") == ss.SAID_VOICE_OWN
    assert slots.load(root).voice == "own"
    assert say(ShortSlotsSkill(root), "Use your own voice for Shorts.") == ss.SAID_VOICE_ALREADY.format(
        voice="my own voice")
    assert say(skill, "ARVEX, use the Edge voice for Shorts") == ss.SAID_VOICE_EDGE
    assert slots.load(root).voice == "edge"
    assert say(skill, "Shorts in the Edge voice") == ss.SAID_VOICE_ALREADY.format(voice="the Edge voice")


@pytest.mark.parametrize("text, voice", [("use Ryan for Shorts", "edge"), ("shorts in your own voice", "own"),
                                         ("switch to the edge voice for the shorts", "edge")])
def test_voice_phrases(root, text, voice):
    assert ShortSlotsSkill(root).match(text) == ("voice", voice)


@pytest.mark.parametrize("text", ["use your own voice", "change voice", "should I use the Edge voice for Shorts",
                                  "make the voiceover", "what voice do Shorts use", "move the meeting to one pm",
                                  "remind me to move Nova to one pm", "why did Nova move to one pm",
                                  "move the Nova Short to Friday", "move it to three", "when does it post"])
def test_other_phrases_are_left_alone(root, text):
    assert ShortSlotsSkill(root).match(text) is None


def test_a_failed_save_keeps_the_old_voice(root, monkeypatch):
    def broken(*args):
        raise PermissionError("locked")

    monkeypatch.setattr(slots, "save", broken)
    assert say(ShortSlotsSkill(root), "use your own voice for Shorts") == ss.SAID_VOICE_SAVE_FAILED.format(
        voice="the Edge voice")
    assert slots.load(root).voice == "edge"


@pytest.mark.parametrize("text", ["use your own voice for Shorts", "use the Edge voice for Shorts",
                                  "use your own voice for the voiceover"])
def test_the_live_voice_switchers_leave_shorts_phrases_alone(text):
    assert voice_command(text) is None and preset_command(text) is None


@pytest.mark.parametrize("text", ["move Nova to one pm", "move Revo A to 10 am", "when does Nova post",
                                  "use your own voice for Shorts", "use the Edge voice for Shorts",
                                  "move Zed channel to 1 pm", "set Nova's slot to 2 pm", "move Nova to seven"])
def test_no_earlier_skill_takes_these_phrases(text):
    for cls in discover():
        if cls is ShortSlotsSkill:
            break
        try:
            skill = cls()
        except TypeError:  # needs arguments; not a skill ARVEX builds itself
            continue
        assert skill.match(text) is None, cls.__name__


def test_the_live_voice_switchers_still_work():
    assert voice_command("use your own voice") == "edge"
    assert preset_command("change voice") == "next"


# ---------------------------------------------------------------- posting slots


def test_moving_a_slot_survives_a_restart_and_is_reported(root):
    assert say(ShortSlotsSkill(root), "move Nova to one pm") == ss.SAID_MOVED.format(name="Nova", clock="1 PM")
    assert slots.load(root).slot("nova") == time(13, 0)
    again = ShortSlotsSkill(root)  # a restart
    assert say(again, "when does Nova post?") == "Nova posts at 1 PM, Melbourne time."
    assert say(again, "move Nova to 13:00") == "Nova already posts at 1 PM, Melbourne time."
    assert say(again, "when does Byte post") == "Byte posts at 12 PM, Melbourne time."


@pytest.mark.parametrize("said, want", [
    ("1 pm", time(13, 0)), ("one pm", time(13, 0)), ("13 00", time(13, 0)), ("1 30 pm", time(13, 30)),
    ("half past one pm", time(13, 30)), ("noon", time(12, 0)), ("midday", time(12, 0)), ("12", time(12, 0)),
    ("10am", time(10, 0)), ("ten in the morning", time(10, 0)), ("seven in the evening", time(19, 0)),
    ("12 am", time(0, 0)), ("six thirty pm", time(18, 30)),
    ("seven", 7), ("half past one", 1), ("1 30", 1),
    ("later", None), ("friday", None), ("25 00", None), ("13 pm", None), ("1 75 pm", None),
])
def test_parse_time(said, want):
    assert parse_time(said) == want


def test_clock():
    assert [clock(time(13, 0)), clock(time(13, 30)), clock(time(10, 0)), clock(time(12, 0))] == [
        "1 PM", "1:30 PM", "10 AM", "12 PM"]


def test_a_time_without_am_or_pm_is_asked_about(root):
    assert say(ShortSlotsSkill(root), "move Nova to seven") == (
        "Seven in the morning or the evening? Say move Nova to seven am or seven pm.")
    assert slots.load(root).slots == {}


def test_no_time_heard(root):
    assert say(ShortSlotsSkill(root), "move Byte to later") == "I didn't catch a time. Try move Byte to one pm."
    assert not (root.parent / slots.SETTINGS).exists()


def test_an_unknown_channel(root):
    assert say(ShortSlotsSkill(root), "move Zed channel to 1 pm") == "I run Nova, Byte and Revo."
    assert not (root.parent / slots.SETTINGS).exists()


def test_stt_spellings_and_set_phrasing(root):
    skill = ShortSlotsSkill(root)
    assert skill.match("move bite to 1 pm") == ("move", "byte", None, "1 pm")
    assert skill.match("set Nova's slot to 2 pm") == ("move", "nova", None, "2 pm")
    assert skill.match("move rivo hey to 10 am") == ("move", "revo", "A", "10 am")
    assert skill.match("move revo bee to 7 pm") == ("move", "revo", "B", "7 pm")
    assert skill.match("move Nova B to 7 pm") == ("move", "nova", "B", "7 pm")  # the daily slot B (#1850)


def test_revo_needs_a_slot_letter(root):
    assert say(ShortSlotsSkill(root), "move Revo to two pm") == (
        "Revo alternates two slots: A at 11 AM and B at 6 PM. Say move Revo A or move Revo B, then a time.")
    assert slots.load(root).slots == {}


def test_moving_revo_a_keeps_b(root):
    skill = ShortSlotsSkill(root)
    assert say(skill, "move Revo A to 10 am") == (
        "Done. Revo's slot A is now 10 AM, Melbourne time. Slot B stays at 6 PM.")
    assert slots.load(root).slot("revo:A") == time(10, 0) and slots.load(root).slot("revo:B") == time(18, 0)
    assert say(skill, "move Revo A to 10 am") == "Revo's slot A is already 10 AM, Melbourne time."


def test_when_does_revo_post_names_the_next_slot(root):
    skill = ShortSlotsSkill(root)
    assert say(skill, "when does Revo post") == (
        "Revo alternates: slot A at 11 AM, slot B at 6 PM, Melbourne time. Next up is slot A.")
    (root / UPLOADED_LOG).write_text(json.dumps({"publish_at": "2026-10-28T11:00+11:00", "channel": "revo",
                                                 "slot": "A"}) + "\n", encoding="utf-8")
    assert say(skill, "when does Revo post").endswith("Next up is slot B.")


def test_a_failed_save_keeps_the_old_slot(root, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(slots, "save", broken)
    assert say(ShortSlotsSkill(root), "move Nova to 1 pm") == "I couldn't save that. Nova stays at 11 AM."
    assert say(ShortSlotsSkill(root), "move Revo B to 1 pm") == "I couldn't save that. Revo's slot B stays at 6 PM."
    assert slots.load(root).slots == {}
