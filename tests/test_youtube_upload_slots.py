"""Posting slots per channel (#1054): Nova 11:00, Byte 12:00, Revo A/B, Melbourne time, one per channel per day.
Fake HTTP, fake token, root. No network, token or channel."""

import asyncio
import hashlib
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from arvex.skills import SkillContext, run_skill
from arvex.skills.youtube_upload import SAID_ASK_CHANNEL, SAID_NO_TIME_ZONE, SAID_REVO_WAITS, YoutubeUploadSkill
from arvex.youtube import slots
from arvex.youtube.plan import ShortFolder
from arvex.youtube.review import Review
from arvex.youtube.upload import (
    LEAD_TIME,
    OK_REF,
    UPLOADED_LOG,
    UPLOADING,
    VIDEO,
    NoTimeZone,
    last_revo_slot,
    next_upload,
    taken_days,
    upload,
    upload_for,
)

from .fakes import mp4_bytes
from .test_youtube_review import make_short, voice_short
from .test_youtube_upload import TOKEN, FakeHttp

MEL = ZoneInfo("Australia/Melbourne")
NOW = datetime(2026, 10, 28, 9, 30, tzinfo=MEL)  # a Wednesday, AEDT (UTC+11)


@pytest.fixture
def root(tmp_path):
    """The Shorts folder; the settings file sits next to it, inside this test's own tmp_path."""
    path = tmp_path / "shorts"
    path.mkdir()
    return path


HOOKS = ["Copy ten things at once", "Your mouse hides a secret", "Stop typing passwords twice",
         "This button saves an hour"]


def channel_short(root, name, channel, n=0):
    folder = make_short(root, name, hook=HOOKS[n], topic=f"topic {n}")  # different hooks, or review says repetitive
    data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    if channel is not None:
        data["channel"] = channel
    (folder.path / "script.json").write_text(json.dumps(data), encoding="utf-8")
    voice_short(folder)  # a pick needs a voiceover and video that say it (#1052)
    (folder.path / VIDEO).write_bytes(mp4_bytes())
    past = (folder.path / VIDEO).stat().st_mtime - 60
    os.utime(folder.path / "words.json", (past - 1, past - 1))
    os.utime(folder.path / VIDEO, (past, past))
    review = Review(folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()
    return folder


def upload_next(root, now=NOW):
    item = next_upload(root, now)
    assert item is not None
    asyncio.run(upload(item, TOKEN, FakeHttp(), root, now))
    return item


def records(root):
    return [json.loads(line) for line in (root / UPLOADED_LOG).read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------- the lanes


def test_nova_and_byte_approved_the_same_day_both_go_today(root):
    channel_short(root, "2026-10-28-a", "nova", 1)
    channel_short(root, "2026-10-28-b", "byte", 2)
    nova = upload_next(root)
    byte = upload_next(root)
    assert nova.publish_at == datetime(2026, 10, 28, 11, 0, tzinfo=MEL)
    assert byte.publish_at == datetime(2026, 10, 28, 12, 0, tzinfo=MEL)
    assert nova.body()["status"]["publishAt"] == "2026-10-28T00:00:00Z"  # 11 AM AEDT
    assert [(r["channel"], r["slot"]) for r in records(root)] == [("nova", None), ("byte", None)]


def test_two_nova_shorts_go_on_different_days(root):
    channel_short(root, "2026-10-28-a", "nova", 1)
    channel_short(root, "2026-10-28-b", "nova", 2)
    assert upload_next(root).publish_at.date() == date(2026, 10, 28)
    assert upload_next(root).publish_at.date() == date(2026, 10, 29)
    assert taken_days(root, "nova", MEL) == {date(2026, 10, 28), date(2026, 10, 29)}
    assert taken_days(root) == set()  # Shorts with no channel have their own lane


def test_a_short_with_no_channel_keeps_six_pm_local(root):
    channel_short(root, "2026-10-28-a", None)
    item = next_upload(root, NOW)
    assert item.publish_at == datetime.combine(NOW.date(), time(18, 0), tzinfo=NOW.tzinfo)
    assert item.channel is None and item.slot is None


def test_an_unknown_channel_counts_as_no_channel(root):
    channel_short(root, "2026-10-28-a", "zed")
    assert next_upload(root, NOW).publish_at.hour == 18


def test_a_slot_already_past_today_goes_tomorrow(root):
    channel_short(root, "2026-10-28-a", "nova")
    item = next_upload(root, NOW.replace(hour=10, minute=30))  # 11:00 is under LEAD_TIME away
    assert item.publish_at == datetime(2026, 10, 29, 11, 0, tzinfo=MEL)


def test_now_in_another_time_zone_is_read_as_melbourne_time(root):
    channel_short(root, "2026-10-28-a", "byte")
    utc_now = datetime(2026, 10, 27, 22, 30, tzinfo=timezone.utc)  # 9:30 AM on the 28th in Melbourne
    assert next_upload(root, utc_now).publish_at == datetime(2026, 10, 28, 12, 0, tzinfo=MEL)


def test_old_log_lines_without_a_channel_still_count_for_plain_shorts(root):
    (root / UPLOADED_LOG).write_text(json.dumps({"publish_at": "2026-10-28T18:00+11:00"}) + "\n" + "junk\n",
                                         encoding="utf-8")
    assert taken_days(root) == {datetime.fromisoformat("2026-10-28T18:00+11:00").astimezone().date()}
    assert taken_days(root, "nova", MEL) == set()


# ---------------------------------------------------------------- Revo A/B


def test_revo_alternates_a_and_b(root):
    for n in range(3):
        channel_short(root, f"2026-10-2{n}-revo", "revo", n)
    first, second, third = upload_next(root), upload_next(root), upload_next(root)
    assert [first.slot, second.slot, third.slot] == ["A", "B", "A"]
    assert first.publish_at == datetime(2026, 10, 28, 11, 0, tzinfo=MEL)
    assert second.publish_at == datetime(2026, 10, 29, 18, 0, tzinfo=MEL)  # one Revo per day
    assert [(r["channel"], r["slot"]) for r in records(root)] == [("revo", "A"), ("revo", "B"), ("revo", "A")]
    assert last_revo_slot(root) == "A"


def test_a_second_revo_waits_while_one_is_half_uploaded(root):
    older = channel_short(root, "2026-10-20-revo", "revo", 1)
    newer = channel_short(root, "2026-10-21-revo", "revo", 2)
    nova = channel_short(root, "2026-10-22-nova", "nova", 3)
    assert next_upload(root, NOW).folder.path == older.path
    (newer.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                    "publish_at": "2026-10-28T11:00+11:00", "slot": "A"}))
    # The older Revo waits; the half-done one is offered so it gets finished, never a second Revo beside it.
    assert next_upload(root, NOW).folder.path == newer.path
    (newer.path / "uploaded.json").write_text("{}")  # finished
    (newer.path / UPLOADING).unlink()
    assert next_upload(root, NOW).folder.path == older.path
    (older.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                    "publish_at": "2026-10-29T18:00+11:00", "slot": "B"}))
    (older.path / "uploaded.json").write_text("{}")
    assert next_upload(root, NOW).folder.path == nova.path  # both Revo Shorts are up; Nova is next


def test_the_final_ok_yes_waits_for_a_half_uploaded_revo(root):
    stopped = channel_short(root, "2026-10-20-revo", "revo", 1)
    other = channel_short(root, "2026-10-21-revo", "revo", 2)
    (stopped.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                      "publish_at": "2026-10-28T11:00+11:00", "slot": "A"}))
    http = FakeHttp()
    skill = YoutubeUploadSkill(root=root, http=http, clock=lambda: NOW)
    said, finished = asyncio.run(skill.ok_approved(SkillContext(), OK_REF + other.path.name))
    assert (said, finished) == (SAID_REVO_WAITS, False) and skill._job is None and http.calls == []


def test_a_half_uploaded_short_takes_its_day(root):
    # A Nova upload that stopped halfway isn't in uploaded.jsonl yet; its day is still taken.
    stopped = channel_short(root, "2026-10-20-nova", "nova", 1)
    channel_short(root, "2026-10-21-nova", "nova", 2)
    (stopped.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                      "publish_at": "2026-10-28T11:00+11:00"}))
    assert taken_days(root, "nova", MEL) == {date(2026, 10, 28)}
    assert taken_days(root, "byte", MEL) == set() and taken_days(root) == set()
    second = upload_for(ShortFolder(root / "2026-10-21-nova"), root, NOW)
    assert second.publish_at == datetime(2026, 10, 29, 11, 0, tzinfo=MEL)


def test_a_resumed_revo_upload_keeps_its_slot(root):
    folder = channel_short(root, "2026-10-20-revo", "revo", 1)
    publish_at = datetime(2026, 10, 29, 18, 0, tzinfo=MEL)
    digest = hashlib.sha256((folder.path / VIDEO).read_bytes()).hexdigest()
    (folder.path / UPLOADING).write_text(json.dumps({"location": "https://www.googleapis.com/x",
                                                     "publish_at": publish_at.isoformat(), "slot": "B",
                                                     "video_sha256": digest}))
    item = next_upload(root, NOW)
    assert (item.publish_at, item.slot) == (publish_at, "B")

    class Resume(FakeHttp):
        async def __call__(self, method, url, headers, body):
            self.calls.append((method, url))
            return 200, {}, {"id": "vid9"}

    asyncio.run(upload(item, TOKEN, Resume(), root, NOW))
    assert records(root)[0]["slot"] == "B"


# ---------------------------------------------------------------- settings and daylight saving


def test_a_moved_slot_is_used(root):
    slots.save(root, slots.ShortsSettings(slots={"nova": time(13, 30)}))
    channel_short(root, "2026-10-28-a", "nova")
    assert next_upload(root, NOW).publish_at == datetime(2026, 10, 28, 13, 30, tzinfo=MEL)


@pytest.mark.parametrize("day, offset", [
    (date(2026, 4, 4), 11),  # the last day of daylight saving
    (date(2026, 4, 5), 10),  # ends at 3 AM that Sunday
    (date(2026, 10, 3), 10),
    (date(2026, 10, 4), 11),  # starts at 2 AM that Sunday
])
def test_slots_stay_at_eleven_across_daylight_saving(root, day, offset):
    channel_short(root, "2026-10-28-a", "nova")
    now = datetime.combine(day, time(0, 30), tzinfo=MEL)
    publish = next_upload(root, now).publish_at
    assert publish.astimezone(MEL).time() == time(11, 0) and publish.utcoffset() == timedelta(hours=offset)
    assert publish.date() == day


def test_a_slot_never_lands_inside_the_lead_time_across_a_clock_change(root):
    # 3:30 AM on the day daylight saving starts is only 45 minutes after 1:45 AM, though it looks like 1 h 45.
    slots.save(root, slots.ShortsSettings(slots={"nova": time(3, 30)}))
    channel_short(root, "2026-10-28-a", "nova")
    now = datetime(2026, 10, 4, 1, 45, tzinfo=MEL)
    publish = next_upload(root, now).publish_at
    assert publish.astimezone(timezone.utc) - now.astimezone(timezone.utc) >= LEAD_TIME
    assert publish.date() == date(2026, 10, 5)


def test_no_time_zone_data_uploads_nothing(root, monkeypatch):
    def broken():
        raise slots.SlotError("no time zone data")

    monkeypatch.setattr(slots, "zone", broken)
    channel_short(root, "2026-10-28-a", "nova")
    with pytest.raises(NoTimeZone):
        next_upload(root, NOW)
    http = FakeHttp()
    skill = YoutubeUploadSkill(root=root, http=http, clock=lambda: NOW)

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), skill.match("upload the Short"))]

    assert asyncio.run(go()) == [SAID_NO_TIME_ZONE]
    assert http.calls == [] and skill.take_question() is None

    async def queue():
        return [p async for p in run_skill(skill, SkillContext(), skill.match("what's ready to upload"))]

    assert asyncio.run(queue()) == [SAID_NO_TIME_ZONE]
    # The final-OK queue's yes keeps the item waiting and starts nothing.
    said, finished = asyncio.run(skill.ok_approved(SkillContext(), OK_REF + "2026-10-28-a"))
    assert (said, finished) == (SAID_NO_TIME_ZONE, False) and skill._job is None and http.calls == []
    # A plain Short still goes up at the old time: no Melbourne slot is needed for it.
    plain = root / "plain"
    plain.mkdir()
    channel_short(plain, "2026-10-28-p", None)
    assert next_upload(plain, NOW).publish_at.hour == 18


def test_the_ask_names_the_channel_and_revo_slot(root):
    channel_short(root, "2026-10-28-a", "revo")
    skill = YoutubeUploadSkill(root=root, http=FakeHttp(), clock=lambda: NOW)

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), skill.match("upload the Short"))]

    assert asyncio.run(go()) == [SAID_ASK_CHANNEL.format(title="topic 0", channel="Revo",
                                                         when="today at 11 AM", slot=", Revo's slot A")]
