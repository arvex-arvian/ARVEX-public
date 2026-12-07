"""Daily Shorts by voice, part 2 (#1850): "move Nova B to 8 PM", "when does Nova post?" and the status name the
daily slots, and the plain autopilot Short steps aside while daily Shorts are on.

tmp_path files, fake skills, no Claude. No network, mic, ffmpeg or API key."""

import asyncio
from datetime import datetime, time
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext
from arvex.skills import short_slots as ss
from arvex.skills.daily_shorts import DailyShortsSkill
from arvex.skills.short_slots import ShortSlotsSkill
from arvex.youtube import slots

from .test_autopilot_jobs import Office, short_folders

NOW = datetime(2026, 12, 4, 7, 30)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv(slots.DAILY_SETTING, raising=False)
    monkeypatch.setenv("ARVEX_DAILY_SHORTS", "1")
    path = tmp_path / "shorts"
    path.mkdir()
    return path


def office(root, daily_on: str | None):
    """The two skills as ARVEX holds them; `daily_on` is the daily channel, or None for off."""
    daily = DailyShortsSkill(path=root.parent / "autopilot" / "daily-shorts.json", clock=lambda: NOW)
    shorts_slots = ShortSlotsSkill(root)
    ctx = SkillContext(assistant=SimpleNamespace(skills=[SimpleNamespace(name="shorts", shorts_root=root),
                                                         daily, shorts_slots]))
    daily.setup(ctx)
    if daily_on:
        asyncio.run(daily.run(ctx, ("on", daily_on)))
    return daily, shorts_slots, ctx


def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return asyncio.run(skill.run(ctx, request))


@pytest.mark.parametrize("text, want", [
    ("move Nova B to 8 pm", ("move", "nova", "B", "8 pm")),
    ("move nover a to one pm", ("move", "nova", "A", "one pm")),
    ("move Nova hey to 1 pm", ("move", "nova", "A", "1 pm")),
    ("move bite bee to seven pm", ("move", "byte", "B", "seven pm")),
    ("move Nova to 1 pm", ("move", "nova", None, "1 pm")),  # the single slot, as before
])
def test_a_slot_letter_is_heard_for_any_channel(text, want):
    assert ShortSlotsSkill().match(text) == want


def test_moving_nova_b_keeps_a_and_the_single_slot(root):
    _daily, skill, ctx = office(root, None)
    assert say(skill, ctx, "move Nova B to 8 pm") == (
        "Done. Nova's daily slot B is now 8 PM, Melbourne time. Slot A stays at 12 PM.")
    settings = slots.load(root)
    assert (settings.slot("nova:A"), settings.slot("nova:B"), settings.slot("nova")) == (
        time(12, 0), time(20, 0), time(11, 0))
    assert say(skill, ctx, "move Nova B to 8 pm") == "Nova's daily slot B is already 8 PM, Melbourne time."


def test_moving_revo_still_says_revos_slot(root):
    _daily, skill, ctx = office(root, None)
    assert say(skill, ctx, "move Revo B to 7 pm") == (
        "Done. Revo's slot B is now 7 PM, Melbourne time. Slot A stays at 11 AM.")


def test_a_failed_save_names_the_daily_slot(root, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(slots, "save", broken)
    _daily, skill, ctx = office(root, None)
    assert say(skill, ctx, "move Byte A to 1 pm") == "I couldn't save that. Byte's daily slot A stays at 12 PM."


def test_when_does_nova_post_names_both_daily_times_only_while_on_for_nova(root):
    daily, skill, ctx = office(root, "nova")
    slots.save(root, slots.ShortsSettings(slots={"nova:B": time(20, 0)}))
    assert say(skill, ctx, "when does Nova post") == ss.SAID_POSTS_DAILY.format(name="Nova", a="12 PM", b="8 PM")
    assert say(skill, ctx, "when does Byte post") == "Byte posts at 12 PM, Melbourne time."
    say(daily, ctx, "stop the daily Shorts")  # off: the single slot, as before
    assert say(skill, ctx, "when does Nova post") == "Nova posts at 11 AM, Melbourne time."


def test_the_status_says_the_next_posting_times(root, monkeypatch):
    monkeypatch.setenv(slots.DAILY_SETTING, "13:00,20:30")
    daily, _skill, ctx = office(root, "byte")
    assert say(daily, ctx, "how are the daily Shorts going").endswith(
        "0 waiting for your OK, next posts 1 PM and 8:30 PM, Melbourne time.")


def test_switched_off_in_settings_means_no_daily_channel(root, monkeypatch):
    daily, _skill, ctx = office(root, "nova")
    monkeypatch.setenv("ARVEX_DAILY_SHORTS", "0")
    daily.setup(ctx)
    assert asyncio.run(daily.current()) is None


# ---------------------------------------------------------------- the plain Short steps aside


async def test_the_plain_short_makes_nothing_while_daily_shorts_are_on(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_DAILY_SHORTS", "1")
    o = Office(tmp_path)
    daily = DailyShortsSkill(path=tmp_path / "autopilot" / "daily-shorts.json", clock=lambda: NOW)
    o.ctx.assistant.skills.append(daily)
    daily.setup(o.ctx)
    await daily.run(o.ctx, ("on", "byte"))
    assert await o.jobs.short() == "daily Shorts are on for Byte, so no extra Short"
    assert short_folders(tmp_path) == []
    await daily.run(o.ctx, ("off", ""))
    assert await o.jobs.short() == "Short script and voiceover saved, 97 words, 19 s"  # off: as before
