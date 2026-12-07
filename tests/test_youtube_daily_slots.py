"""Daily Shorts post twice a day (#1850): the daily channel's A and B slots, same day, rolling over, Melbourne time.
Fake HTTP, fake token, tmp_path. No network, token or channel."""

import asyncio
import json
from datetime import date, datetime, time

import pytest

from arvex.autopilot import daily_state
from arvex.skills import SkillContext, run_skill
from arvex.skills.youtube_upload import SAID_ASK_CHANNEL, YoutubeUploadSkill
from arvex.youtube import slots
from arvex.youtube.daily_slots import daily_publish_at, taken_slots
from arvex.youtube.upload import UPLOADED_LOG, UPLOADING, upload_for

from .test_youtube_upload import FakeHttp
from .test_youtube_upload_slots import MEL, NOW, channel_short, records, upload_next


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv(slots.DAILY_SETTING, raising=False)
    path = tmp_path / "shorts"
    path.mkdir()
    return path


def daily_short(root, name, channel, n):
    folder = channel_short(root, name, channel, n)
    daily_state.mark(folder.path, channel, NOW.date())
    return folder


def test_two_daily_shorts_approved_in_the_morning_go_on_a_and_b_the_same_day(root):
    daily_short(root, "2026-10-28-a", "nova", 1)
    daily_short(root, "2026-10-28-b", "nova", 2)
    first, second = upload_next(root), upload_next(root)
    assert (first.publish_at, first.slot) == (datetime(2026, 10, 28, 12, 0, tzinfo=MEL), "A")
    assert (second.publish_at, second.slot) == (datetime(2026, 10, 28, 19, 0, tzinfo=MEL), "B")
    status = first.body()["status"]  # still private, with a publish time
    assert status["privacyStatus"] == "private" and status["publishAt"] == "2026-10-28T01:00:00Z"
    assert [(r["channel"], r["slot"]) for r in records(root)] == [("nova", "A"), ("nova", "B")]


def test_the_ask_names_the_daily_slot_not_revos(root):
    daily_short(root, "2026-10-28-a", "nova", 0)
    skill = YoutubeUploadSkill(root=root, http=FakeHttp(), clock=lambda: NOW)

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), skill.match("upload the Short"))]

    assert asyncio.run(go()) == [SAID_ASK_CHANNEL.format(title="topic 0", channel="Nova",
                                                         when="today at 12 PM", slot=", daily slot A")]


def test_approved_after_a_is_too_close_they_roll_over(root):
    late = datetime(2026, 10, 28, 11, 30, tzinfo=MEL)  # A (12:00) is under the hour's lead time
    daily_short(root, "2026-10-28-a", "nova", 1)
    daily_short(root, "2026-10-28-b", "nova", 2)
    first, second = upload_next(root, late), upload_next(root, late)
    assert (first.publish_at, first.slot) == (datetime(2026, 10, 28, 19, 0, tzinfo=MEL), "B")
    assert (second.publish_at, second.slot) == (datetime(2026, 10, 29, 12, 0, tzinfo=MEL), "A")


def test_an_old_record_with_no_letter_counts_as_a(root):
    (root / UPLOADED_LOG).write_text(json.dumps({"publish_at": "2026-10-28T11:00+11:00", "channel": "nova"}) + "\n",
                                     encoding="utf-8")
    folder = daily_short(root, "2026-10-28-a", "nova", 1)
    assert taken_slots(root, "nova", MEL) == {(date(2026, 10, 28), "A")}
    assert daily_publish_at(folder, root, NOW, MEL) == (datetime(2026, 10, 28, 19, 0, tzinfo=MEL), "B")


def test_a_started_upload_takes_its_slot(root):
    stopped = daily_short(root, "2026-10-28-a", "nova", 1)
    other = daily_short(root, "2026-10-28-b", "nova", 2)
    (stopped.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                      "publish_at": "2026-10-28T12:00+11:00", "slot": "A"}))
    assert upload_for(other, root, NOW).slot == "B"
    assert upload_for(stopped, root, NOW).publish_at == datetime(2026, 10, 28, 12, 0, tzinfo=MEL)  # resumed as is


def test_a_short_without_the_daily_mark_keeps_its_usual_slot(root):
    folder = channel_short(root, "2026-10-28-a", "nova", 1)
    assert daily_publish_at(folder, root, NOW, MEL) is None
    item = upload_for(folder, root, NOW)
    assert (item.publish_at, item.slot) == (datetime(2026, 10, 28, 11, 0, tzinfo=MEL), None)


def test_a_daily_mark_on_a_short_with_no_channel_is_ignored(root):
    folder = channel_short(root, "2026-10-28-a", None, 1)
    daily_state.mark(folder.path, "nova", NOW.date())
    assert daily_publish_at(folder, root, NOW, MEL) is None


def test_daily_revo_uses_revos_own_a_and_b(root):
    daily_short(root, "2026-10-28-a", "revo", 1)
    daily_short(root, "2026-10-28-b", "revo", 2)
    first, second = upload_next(root), upload_next(root)
    assert [(i.publish_at, i.slot) for i in (first, second)] == [
        (datetime(2026, 10, 28, 11, 0, tzinfo=MEL), "A"), (datetime(2026, 10, 28, 18, 0, tzinfo=MEL), "B")]


def test_a_moved_daily_slot_is_used_and_revo_and_the_single_slot_stay(root):
    slots.save(root, slots.ShortsSettings(slots={"nova:B": time(20, 0)}))
    settings = slots.load(root)
    assert settings.slot("nova:B") == time(20, 0) and settings.slot("nova:A") == time(12, 0)
    assert settings.slot("nova") == time(11, 0) and settings.slot("revo:B") == time(18, 0)
    folder = daily_short(root, "2026-10-28-a", "nova", 1)
    (root / UPLOADED_LOG).write_text(json.dumps({"publish_at": "2026-10-28T12:00+11:00", "channel": "nova",
                                                 "slot": "A"}) + "\n", encoding="utf-8")
    assert daily_publish_at(folder, root, NOW, MEL) == (datetime(2026, 10, 28, 20, 0, tzinfo=MEL), "B")


@pytest.mark.parametrize("raw, want", [
    ("13:00,20:30", (time(13, 0), time(20, 30))),
    (" 9:15 , 17:00 ", (time(9, 15), time(17, 0))),
    ("", slots.DAILY_DEFAULT),
    ("12:00", slots.DAILY_DEFAULT),
    ("12:00,12:00", slots.DAILY_DEFAULT),
    ("noon,25:00", slots.DAILY_DEFAULT),
])
def test_the_daily_default_times_come_from_the_setting(root, monkeypatch, raw, want):
    monkeypatch.setenv(slots.DAILY_SETTING, raw)
    assert slots.daily_defaults() == want
    assert (slots.load(root).slot("byte:A"), slots.load(root).slot("byte:B")) == want
