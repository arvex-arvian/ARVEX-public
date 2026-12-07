"""Reminders (#90): a fake clock, a fake notifier and a temp database. No microphone, speakers or API key."""

import asyncio
import os
import sqlite3
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.reminders import (
    SAID_NOT_FOUND,
    SAID_NOTHING_TO_SNOOZE,
    SAID_PAST,
    ReminderBook,
    ReminderError,
    ReminderSkill,
    next_due,
    snooze_minutes,
    spoken_when,
)
from arvex.store import MIGRATIONS, Store, StoreVersionError
from arvex.tools import Tier, ToolContext

MON = datetime(2026, 10, 26, 11, 0, 0)  # a Monday


class Clock:
    def __init__(self, now=MON):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


class FakeNotifier:
    def __init__(self, error=None, hang=False):
        self.sent = []
        self.error = error
        self.hang = hang

    async def notify(self, text, urgency=None):
        if self.hang:
            await asyncio.sleep(3600)
        if self.error:
            raise self.error
        self.sent.append(text)


async def build(tmp_path, clock=None, notifier=None, **kwargs):
    clock = clock or Clock()
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db"),
                       notifier=FakeNotifier() if notifier is None else notifier)
    skill = ReminderSkill(clock=clock, run_checker=False, **kwargs)
    assert skill.setup(ctx)
    return skill, clock, ctx


def tool(skill, name):
    return next(t for t in skill.tools() if t.name == name)


async def call(skill, name, **args):
    return await tool(skill, name).run(args, ToolContext())


# ---------------------------------------------------------------- pure functions


def test_next_due_slots():
    due = datetime(2026, 10, 19, 9, 0)  # a Monday
    assert next_due(due, "none", MON) is None
    assert next_due(due, "daily", MON) == datetime(2026, 10, 27, 9, 0)
    assert next_due(due, "weekly", MON) == datetime(2026, 11, 2, 9, 0)  # a week off gives one slot
    assert next_due(due, "weekly", datetime(2026, 12, 25, 12, 0)) == datetime(2026, 12, 28, 9, 0)
    friday = datetime(2026, 10, 23, 9, 0)
    assert next_due(friday, "weekdays", datetime(2026, 10, 23, 9, 0, 1)) == datetime(2026, 10, 26, 9, 0)
    assert next_due(friday, "weekdays", datetime(2026, 10, 24, 12, 0)) == datetime(2026, 10, 26, 9, 0)
    assert next_due(datetime(2026, 10, 30, 9), "daily", MON) == datetime(2026, 10, 30, 9)  # already ahead


@pytest.mark.parametrize("due,repeat,said", [
    (MON + timedelta(minutes=40), "none", "In 40 minutes, at 11:40 a.m."),
    (MON + timedelta(seconds=30), "none", "In 1 minute, at 11 a.m."),
    (datetime(2026, 10, 26, 15, 0), "none", "Today at 3 p.m."),
    (datetime(2026, 10, 27, 10, 0), "none", "Tomorrow, Tuesday, at 10 a.m."),
    (datetime(2026, 10, 29, 9, 30), "none", "On Thursday at 9:30 a.m."),
    (datetime(2026, 11, 6, 9, 0), "none", "On Friday the 6th of November at 9 a.m."),
    (datetime(2026, 11, 22, 12, 0), "none", "On Sunday the 22nd of November at noon"),
    (datetime(2026, 10, 27, 0, 0), "none", "Tomorrow, Tuesday, at midnight"),
    (datetime(2026, 10, 27, 8, 0), "daily", "Every day at 8 a.m."),
    (datetime(2026, 11, 2, 9, 0), "weekly", "Every Monday at 9 a.m."),
    (datetime(2026, 10, 27, 7, 30), "weekdays", "Every weekday at 7:30 a.m."),
])
def test_spoken_when(due, repeat, said):
    assert spoken_when(due, MON, repeat).removesuffix(".") == said.removesuffix(".")


@pytest.mark.parametrize("text,minutes", [
    ("snooze", 10), ("Snooze it.", 10), ("ARVEX, snooze that", 10), ("snooze for 30 minutes", 30),
    ("snooze it for 5 mins", 5), ("snooze for an hour", 60), ("snooze for half an hour", 30),
    ("snooze for 2 hours", 120), ("ARVEX snooze for a minute please", 1), ("snooze for twenty minutes", 20)])
def test_snooze_phrases(text, minutes):
    assert snooze_minutes(text) == minutes


@pytest.mark.parametrize("text", [
    "what does snooze mean?", "don't snooze", "snooze my phone alarm", "I need a snooze", "snooze for 0 minutes",
    "snooze for half a minute", "snoozed", "turn off snooze", ""])
def test_snooze_is_strict(text):
    assert snooze_minutes(text) is None


# ---------------------------------------------------------------- store


def test_migration_fresh_and_upgraded(tmp_path):
    with Store(tmp_path / "fresh.db") as store:
        assert store.version == len(MIGRATIONS) == 8
        store.execute("SELECT * FROM reminders")
    old = tmp_path / "v5.db"
    with Store(old, MIGRATIONS[:5]) as store:
        store.execute("INSERT INTO memory (text, source, created_at, last_used_at) VALUES ('a', 'x', 't', 't')")
        assert store.version == 5
    with Store(old) as store:
        assert store.version == 8
        assert store.execute("SELECT text FROM memory")[0]["text"] == "a"  # old data kept
        store.execute("INSERT INTO reminders (text, due_at, repeat, created_at) VALUES ('a', 'b', 'none', 'c')")
        with pytest.raises(sqlite3.IntegrityError):
            store.execute("INSERT INTO reminders (text, due_at, repeat, created_at) VALUES ('a', 'b', 'monthly', 'c')")
    # an older build refuses the new file instead of damaging it
    with pytest.raises(StoreVersionError):
        Store(old, MIGRATIONS[:5])


# ---------------------------------------------------------------- the skill


def test_found_with_the_other_skills():
    assert ReminderSkill in discover()
    assert {t.tier for t in ReminderSkill().tools()} == {Tier.SAFE}


async def test_one_off_fires_once_and_never_again(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    result = await call(skill, "add_reminder", text="call the bank", due_at="2026-10-27T10:00:00")
    assert result.ok and result.text == "Done. Tomorrow, Tuesday, at 10 a.m.: call the bank."
    assert await skill.tick() and ctx.notifier.sent == []
    clock.now = datetime(2026, 10, 27, 10, 0, 5)
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: call the bank."]
    clock.advance(hours=48)
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: call the bank."]
    assert await skill.list_text() == "You have no reminders."


async def test_fires_within_one_check_of_the_due_time(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await call(skill, "add_reminder", text="stretch", due_at="2026-10-26T11:10:00")
    clock.now = datetime(2026, 10, 26, 11, 9, 59)
    await skill.tick()
    assert ctx.notifier.sent == []
    clock.now = datetime(2026, 10, 26, 11, 10, 0)
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: stretch."]


@pytest.mark.parametrize("repeat,first,second", [
    ("daily", datetime(2026, 10, 27, 8, 0), datetime(2026, 10, 28, 8, 0)),
    ("weekly", datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 9, 9, 0)),
    ("weekdays", datetime(2026, 10, 30, 8, 0), datetime(2026, 11, 2, 8, 0))])
async def test_recurring_schedules_the_next_slot(tmp_path, repeat, first, second):
    skill, clock, ctx = await build(tmp_path)
    await call(skill, "add_reminder", text="back up", due_at=first.isoformat(), repeat=repeat)
    clock.now = first + timedelta(seconds=3)
    await skill.tick()
    await skill.tick()  # a second pass must not repeat it
    assert ctx.notifier.sent == ["Reminder: back up."]
    assert skill.book.pending()[0].due == second
    clock.now = second
    await skill.tick()
    assert len(ctx.notifier.sent) == 2


async def test_recurring_confirmation_says_the_repeat_and_first_slot(tmp_path):
    skill, _, _ = await build(tmp_path)
    result = await call(skill, "add_reminder", text="back up", due_at="2026-11-02T09:00:00", repeat="weekly")
    assert result.text == "Done. Every Monday at 9 a.m.: back up. The first one is next Monday."
    today = await call(skill, "add_reminder", text="x", due_at="2026-10-26T18:00:00", repeat="daily")
    assert today.text == "Done. Every day at 6 p.m.: x."


async def test_weekdays_added_on_a_weekend_starts_on_monday(tmp_path):
    skill, _, _ = await build(tmp_path)
    await call(skill, "add_reminder", text="x", due_at="2026-10-31T09:00:00", repeat="weekdays")  # a Saturday
    assert skill.book.pending()[0].due == datetime(2026, 11, 2, 9, 0)


async def test_past_time_and_bad_input_are_refused_and_nothing_is_saved(tmp_path):
    skill, _, _ = await build(tmp_path)
    past = await call(skill, "add_reminder", text="stretch", due_at="2026-10-26T09:00:00")
    assert not past.ok and past.text == SAID_PAST
    for args in [{"text": "x", "due_at": "tomorrow at ten"}, {"text": "x", "due_at": None},
                 {"text": "  ", "due_at": "2026-10-27T10:00:00"}, {"text": "x" * 201, "due_at": "2026-10-27T10:00:00"},
                 {"text": "x", "due_at": "2026-10-27T10:00:00", "repeat": "monthly"}]:
        assert not (await call(skill, "add_reminder", **args)).ok
    assert skill.book.pending() == []


async def test_aware_times_are_converted_to_local(tmp_path):
    skill, _, _ = await build(tmp_path)
    due = datetime(2026, 10, 27, 10, 0).astimezone()
    result = await call(skill, "add_reminder", text="x", due_at=due.isoformat())
    assert result.ok and skill.book.pending()[0].due == datetime(2026, 10, 27, 10, 0)


async def test_pending_cap_counts_only_live_reminders(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.skills.reminders.MAX_PENDING", 2)
    skill, _, _ = await build(tmp_path)
    ids = []
    for n in range(2):
        await call(skill, "add_reminder", text=f"r{n}", due_at="2026-10-27T10:00:00")
        ids.append(skill.book.pending()[-1].id)
    full = await call(skill, "add_reminder", text="r3", due_at="2026-10-27T10:00:00")
    assert not full.ok and "too many" in full.text
    await call(skill, "cancel_reminder", id=ids[0])
    assert (await call(skill, "add_reminder", text="r3", due_at="2026-10-27T10:00:00")).ok


async def test_list_and_cancel(tmp_path):
    skill, _, _ = await build(tmp_path)
    assert (await call(skill, "list_reminders")).text == "You have no reminders."
    await call(skill, "add_reminder", text="call the bank", due_at="2026-10-27T10:00:00")
    await call(skill, "add_reminder", text="back up", due_at="2026-11-02T09:00:00", repeat="weekly")
    text = (await call(skill, "list_reminders")).text
    assert text.startswith("You have 2:")
    assert "call the bank, tomorrow, Tuesday, at 10 a.m." in text and "back up, every Monday at 9 a.m." in text
    bank, backup = skill.book.pending()
    assert (await call(skill, "cancel_reminder", id=bank.id)).text == "Cancelled: call the bank."
    gone = await call(skill, "cancel_reminder", id=backup.id)
    assert gone.text == "Cancelled. No more Monday reminders to back up."
    again = await call(skill, "cancel_reminder", id=bank.id)
    assert not again.ok and again.text == SAID_NOT_FOUND
    assert not (await call(skill, "cancel_reminder")).ok and not (await call(skill, "cancel_reminder", id="x")).ok
    assert skill.book.pending() == []


async def test_a_cancelled_reminder_never_fires(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await call(skill, "add_reminder", text="x", due_at="2026-10-27T10:00:00")
    await call(skill, "cancel_reminder", id=skill.book.pending()[0].id)
    clock.now = datetime(2026, 10, 27, 10, 1)
    await skill.tick()
    assert ctx.notifier.sent == []


async def test_a_cancelled_turn_changes_nothing(tmp_path):
    skill, _, _ = await build(tmp_path)
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await tool(skill, "add_reminder").run({"text": "x", "due_at": "2026-10-27T10:00:00"}, ctx)
    assert not result.ok and skill.book.pending() == []


async def test_save_failure_is_spoken_and_not_logged_with_the_text(tmp_path, caplog):
    skill, _, _ = await build(tmp_path)
    skill.book.store.execute("DROP TABLE reminders")
    result = await call(skill, "add_reminder", text="secret plan", due_at="2026-10-27T10:00:00")
    assert not result.ok and result.text == "I couldn't save that reminder."
    assert "secret plan" not in caplog.text


# ---------------------------------------------------------------- snooze


async def deliver_bank(skill, clock, repeat="none"):
    await call(skill, "add_reminder", text="call the bank", due_at="2026-10-26T12:00:00", repeat=repeat)
    clock.now = datetime(2026, 10, 26, 12, 0, 2)
    await skill.tick()


async def test_snooze_reschedules_the_last_delivered_reminder(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await deliver_bank(skill, clock)
    found = find_skill([skill], "ARVEX, snooze for half an hour")
    assert found and found[1] == 30
    said = await skill.run(ctx, found[1])
    assert said == "Snoozed. I'll remind you again at 12:30 p.m."
    clock.now = datetime(2026, 10, 26, 12, 30, 5)
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: call the bank.", "Reminder: call the bank."]


async def test_snooze_default_is_ten_minutes_and_can_be_repeated(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await deliver_bank(skill, clock)
    assert (await skill.run(ctx, 10)) == "Snoozed. I'll remind you again at 12:10 p.m."
    clock.now = datetime(2026, 10, 26, 12, 10, 1)
    await skill.tick()
    assert (await skill.run(ctx, 10)) == "Snoozed. I'll remind you again at 12:20 p.m."


async def test_snooze_window_expires_and_nothing_to_snooze(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    assert await skill.run(ctx, 10) == SAID_NOTHING_TO_SNOOZE
    await deliver_bank(skill, clock)
    clock.advance(minutes=12)
    assert await skill.run(ctx, 10) == SAID_NOTHING_TO_SNOOZE
    assert skill.book.pending() == []


async def test_snoozing_a_recurring_reminder_leaves_the_series_alone(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await deliver_bank(skill, clock, repeat="weekly")
    await skill.run(ctx, 15)
    snoozed, series = skill.book.pending()
    assert series.repeat == "weekly" and series.due == datetime(2026, 11, 2, 12, 0)
    assert snoozed.repeat == "none" and snoozed.due == datetime(2026, 10, 26, 12, 15, 2)


async def test_snooze_a_group_together(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await call(skill, "add_reminder", text="a", due_at="2026-10-26T12:00:00")
    await call(skill, "add_reminder", text="b", due_at="2026-10-26T12:00:01")
    clock.now = datetime(2026, 10, 26, 12, 0, 2)
    await skill.tick()
    said = await skill.run(ctx, 10)
    assert said == "Snoozed all 2. I'll remind you again at 12:10 p.m."
    assert [i.text for i in skill.book.pending()] == ["a", "b"]


async def test_snooze_tool_by_id_ignores_the_window(tmp_path):
    skill, clock, _ = await build(tmp_path)
    await deliver_bank(skill, clock)
    old = skill.book.store.execute("SELECT id FROM reminders")[0]["id"]
    clock.advance(hours=3)
    result = await call(skill, "snooze_reminder", id=old, minutes=60)
    assert result.ok and result.text == "Snoozed. I'll remind you again at 4 p.m."
    missing = await call(skill, "snooze_reminder", id=999)
    assert not missing.ok and missing.text == SAID_NOT_FOUND
    assert not (await call(skill, "snooze_reminder", id=old, minutes=10**6)).ok


async def test_match_is_off_without_a_book():
    assert ReminderSkill().match("snooze") is None


# ---------------------------------------------------------------- restart and missed


async def test_reminders_survive_a_restart(tmp_path):
    first, clock, _ = await build(tmp_path)
    await call(first, "add_reminder", text="call the bank", due_at="2026-10-27T10:00:00")
    first.book.store.close()
    second, clock2, ctx2 = await build(tmp_path, clock=Clock(datetime(2026, 10, 27, 10, 0, 3)))
    await second.tick()
    assert ctx2.notifier.sent == ["Reminder: call the bank."]


async def test_missed_reminders_come_as_one_grouped_line(tmp_path):
    first, _, _ = await build(tmp_path)
    await call(first, "add_reminder", text="call the bank", due_at="2026-10-26T12:00:00")
    await call(first, "add_reminder", text="back up", due_at="2026-10-26T13:00:00")
    await call(first, "add_reminder", text="later", due_at="2026-10-26T20:00:00")
    first.book.store.close()
    second, _, ctx = await build(tmp_path, clock=Clock(datetime(2026, 10, 26, 14, 0)))
    await second.tick()
    assert ctx.notifier.sent == ["You missed 2 reminders while I was off: call the bank; back up."]
    await second.tick()
    assert len(ctx.notifier.sent) == 1 and [i.text for i in second.book.pending()] == ["later"]


async def test_a_single_missed_reminder_says_when(tmp_path):
    first, _, _ = await build(tmp_path)
    await call(first, "add_reminder", text="call the bank", due_at="2026-10-26T12:00:00")
    first.book.store.close()
    second, _, ctx = await build(tmp_path, clock=Clock(datetime(2026, 10, 26, 14, 0)))
    await second.tick()
    assert ctx.notifier.sent == ["While I was off, you missed a reminder: call the bank, due today at noon."]


async def test_missed_digest_is_capped(tmp_path):
    first, _, _ = await build(tmp_path)
    for n in range(8):
        await call(first, "add_reminder", text=f"r{n}", due_at=f"2026-10-26T12:0{n}:00")
    first.book.store.close()
    second, _, ctx = await build(tmp_path, clock=Clock(datetime(2026, 10, 26, 14, 0)))
    await second.tick()
    assert ctx.notifier.sent == ["You missed 8 reminders while I was off: r0; r1; r2; r3; r4; and 3 more."]


async def test_a_missed_recurring_reminder_fires_once_then_moves_to_its_next_future_slot(tmp_path):
    first, _, _ = await build(tmp_path)
    await call(first, "add_reminder", text="back up", due_at="2026-10-26T12:00:00", repeat="daily")
    first.book.store.close()
    second, clock, ctx = await build(tmp_path, clock=Clock(datetime(2026, 11, 2, 15, 0)))  # a week off
    await second.tick()
    await second.tick()
    assert ctx.notifier.sent == [
        "While I was off, you missed a reminder: back up, due on Monday the 26th of October at noon."]
    assert second.book.pending()[0].due == datetime(2026, 11, 3, 12, 0)


async def test_late_but_within_five_minutes_is_on_time_and_mixed_ticks_split(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    await call(skill, "add_reminder", text="old", due_at="2026-10-26T11:10:00")
    await call(skill, "add_reminder", text="fresh", due_at="2026-10-26T12:56:00")
    clock.now = datetime(2026, 10, 26, 13, 0)
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: fresh.",
                                 "While I was off, you missed a reminder: old, due today at 11:10 a.m."]


# ---------------------------------------------------------------- the checker itself


async def test_waits_for_the_notifier_then_delivers(tmp_path):
    skill, clock, ctx = await build(tmp_path)
    ctx.notifier = None
    await call(skill, "add_reminder", text="x", due_at="2026-10-26T11:30:00")
    clock.now = datetime(2026, 10, 26, 11, 30, 1)
    assert not await skill.tick()
    assert len(skill.book.pending()) == 1  # nothing was taken while there was nobody to tell
    ctx.notifier = FakeNotifier()
    assert await skill.tick() and ctx.notifier.sent == ["Reminder: x."]


@pytest.mark.parametrize("notifier", [FakeNotifier(error=RuntimeError("boom")), FakeNotifier(hang=True)])
async def test_a_failing_or_hanging_notifier_never_repeats_the_reminder(tmp_path, monkeypatch, notifier):
    monkeypatch.setattr("arvex.skills.reminders.NOTIFY_TIMEOUT", 0.05)
    skill, clock, ctx = await build(tmp_path, notifier=notifier)
    await call(skill, "add_reminder", text="x", due_at="2026-10-26T11:30:00")
    clock.now = datetime(2026, 10, 26, 11, 30, 1)
    await skill.tick()
    ctx.notifier = FakeNotifier()
    await skill.tick()
    assert ctx.notifier.sent == [] and skill.book.pending() == []


async def test_the_background_checker_delivers_and_survives_a_bad_pass(tmp_path):
    clock = Clock()
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "a.db"), notifier=FakeNotifier())
    skill = ReminderSkill(clock=clock, interval=0.01)
    assert skill.setup(ctx)
    try:
        await call(skill, "add_reminder", text="x", due_at="2026-10-26T11:00:30")
        real_take = skill.book.take_due
        calls = {"n": 0}

        def flaky(now=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise sqlite3.OperationalError("locked")
            return real_take(now)

        skill.book.take_due = flaky
        clock.advance(minutes=1)
        for _ in range(100):
            if ctx.notifier.sent:
                break
            await asyncio.sleep(0.02)
        assert ctx.notifier.sent == ["Reminder: x."] and calls["n"] >= 2
    finally:
        skill._task.cancel()


def test_off_by_setting_and_without_a_loop_or_database(tmp_path, monkeypatch):
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "a.db"))
    monkeypatch.setenv("ARVEX_REMINDERS", "0")
    assert not ReminderSkill().setup(ctx)
    monkeypatch.delenv("ARVEX_REMINDERS")
    assert not ReminderSkill().setup(ctx)  # no running loop


async def test_a_database_that_will_not_open_leaves_the_skill_off(tmp_path):
    bad = tmp_path / "newer.db"
    with Store(bad) as store:
        store.execute("PRAGMA user_version = 99")
    assert not ReminderSkill().setup(SkillContext(settings=SimpleNamespace(db_path=bad)))


# ---------------------------------------------------------------- clock changes


@pytest.fixture
def london():
    if not hasattr(time, "tzset"):
        pytest.skip("needs time.tzset")
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/London"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ")
    else:
        os.environ["TZ"] = old
    time.tzset()


async def test_spring_gap_reminder_fires_at_the_new_hour_and_is_not_called_missed(tmp_path, london):
    clock = Clock(datetime(2026, 3, 29, 0, 30))
    skill, _, ctx = await build(tmp_path, clock=clock)
    await call(skill, "add_reminder", text="x", due_at="2026-03-29T01:30:00")  # does not exist that day
    clock.now = datetime(2026, 3, 29, 2, 0)  # the clocks just went forward
    await skill.tick()
    assert ctx.notifier.sent == ["Reminder: x."]


async def test_autumn_repeat_fires_once(tmp_path, london):
    clock = Clock(datetime(2026, 10, 24, 12, 0))
    skill, _, ctx = await build(tmp_path, clock=clock)
    await call(skill, "add_reminder", text="x", due_at="2026-10-25T01:30:00", repeat="daily")
    clock.now = datetime(2026, 10, 25, 1, 30, 1)  # the first 01:30
    await skill.tick()
    clock.now = datetime(2026, 10, 25, 1, 30, 1) + timedelta(minutes=0)
    await skill.tick()  # the repeated hour looks like the same wall-clock time
    assert ctx.notifier.sent == ["Reminder: x."]
    assert skill.book.pending()[0].due == datetime(2026, 10, 26, 1, 30)


def test_reminder_error_message_is_the_spoken_line(tmp_path):
    book = ReminderBook(Store(tmp_path / "a.db"), Clock())
    with pytest.raises(ReminderError, match="already passed"):
        book.add("x", MON - timedelta(minutes=1))
