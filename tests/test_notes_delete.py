"""Deleting meeting notes by voice and the start-up prune (#360): fake clock, temp folder, fake confirmer.
No mic, speakers or API key."""

import asyncio
import logging
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from arvex.commands import memory_command
from arvex.config import NOTES_KEEP_DAYS, notes_keep_days_from_env
from arvex.notes.messages import (
    CONFIRM_DELETE_ALL,
    CONFIRM_DELETE_OLD,
    CONFIRM_DELETE_ONE,
    DELETE_FAILED,
    DELETED_ALL,
    DELETED_OLD,
    DELETED_ONE,
    KEPT,
    NO_NOTES_DAY,
    NO_NOTES_NAME,
    NO_NOTES_YET,
    NO_OLD_NOTES,
)
from arvex.notes.session import LINE_OFF
from arvex.notes.store import MeetingNotes, _meeting
from arvex.skills import SkillContext, find_skill
from arvex.skills.meeting_notes import Ask, MeetingNotesSkill, parse
from arvex.store import Store
from arvex.tools import Tier

from .test_skill_meeting_notes import WED, save

TODAY = datetime(2026, 10, 28, 9, 0)  # the Wednesday of WED


class FakeConfirmer:
    """The assistant's confirmer as the skill sees it: `last_line` changes when it speaks a cancel line."""

    def __init__(self, answer, says_no_line=True):
        self.answer, self.says_no_line = answer, says_no_line
        self.last_line = None
        self.asked = []


class FakeAssistant:
    def __init__(self, answer=True, says_no_line=True):
        self.confirmer = FakeConfirmer(answer, says_no_line)
        self.actions = FakeActions()
        self.notes_enabled = True

    async def confirm_tool(self, tool, args, tier):
        self.confirmer.asked.append((tool.name, tool.describe(args), tier, tool.irreversible))
        if not self.confirmer.answer and self.confirmer.says_no_line:
            self.confirmer.last_line = "Right, leaving it alone."
        return self.confirmer.answer


class FakeActions:
    def __init__(self):
        self.entries = []

    async def record(self, **fields):
        self.entries.append(fields)


def skill_with(tmp_path, answer=True, says_no_line=True, now=WED, keep_days=0):
    skill = MeetingNotesSkill()
    skill.now = lambda: now
    assistant = FakeAssistant(answer, says_no_line)
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db", notes_enabled=True,
                                                notes_keep_days=keep_days), assistant=assistant)
    assert skill.setup(ctx) is True
    skill._worker.submit(lambda: None).result()  # the start-up prune has finished
    return skill, ctx, assistant


async def say(skill, ctx, text):
    found = find_skill([skill], text)
    assert found is not None, text
    return await skill.run(ctx, found[1])


def add(skill, topic="standup", start=TODAY):
    saved = save(skill.notes, topic=topic, start=start)
    skill._slugs = skill.notes.slugs()
    return saved


# --- the phrases ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("delete my standup notes", Ask("delete", name="standup")),
    ("delete the budget review notes", Ask("delete", name="budget review")),
    ("delete today's notes", Ask("delete", day="today")),
    ("Delete Tuesday's notes.", Ask("delete", day="tuesday")),
    ("delete notes from yesterday", Ask("delete", day="yesterday")),
    ("delete notes from the standup", Ask("delete", name="the standup")),
    ("delete the last meeting notes", Ask("delete")),
    ("delete my meeting notes", Ask("delete")),
    ("delete today's standup notes", Ask("delete", day="today", name="standup")),
    ("delete all meeting notes", Ask("delete_all")),
    ("delete all my meeting notes", Ask("delete_all")),
    ("delete old meeting notes", Ask("delete_old")),
    ("delete my older meeting notes", Ask("delete_old")),
])
def test_delete_phrases(text, want):
    assert parse(text, set()) == want


@pytest.mark.parametrize("text", ["delete my notes", "delete the notes", "delete all my notes"])
def test_bare_delete_my_notes_stays_with_the_memory_wipe(text):
    assert parse(text, set()) is None
    assert memory_command(text) is not None


@pytest.mark.parametrize("text", ["delete my standup notes", "delete all meeting notes", "delete today's notes"])
def test_meeting_phrases_are_not_the_memory_wipe(text):
    assert memory_command(text) is None


def test_deletes_are_strong_and_reads_stay_safe(tmp_path):
    skill, _, _ = skill_with(tmp_path)
    assert skill.tier_for(Ask("delete", name="standup")) is Tier.STRONG
    assert skill.tier_for(Ask("delete_all")) is Tier.STRONG
    assert skill.tier_for(Ask("read", name="standup")) is Tier.SAFE
    assert skill.run_timeout == 45.0
    assert "delete_meeting_notes" not in [t.name for t in skill.tools()]  # Claude can never call it


# --- by voice ---------------------------------------------------------------------------------------------------

async def test_delete_one_names_it_asks_strong_then_removes_file_row_and_slug(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    saved = add(skill)
    assert await say(skill, ctx, "delete today's standup notes") == DELETED_ONE.format(name="standup")
    assert assistant.confirmer.asked == [("delete_meeting_notes", CONFIRM_DELETE_ONE.format(name="standup",
                                                                                             day="today"),
                                          Tier.STRONG, True)]
    assert not (skill.notes.folder / saved.file).exists()
    assert list(skill.notes.store.execute("SELECT * FROM meetings")) == []
    assert "standup" not in skill._slugs
    assert parse("open my standup notes", skill._slugs) is None  # no longer ours
    assert await say(skill, ctx, "read me my standup notes") == NO_NOTES_YET
    [entry] = assistant.actions.entries
    assert entry["tool"] == "delete_meeting_notes" and entry["args"] == {"count": 1}
    assert entry["confirmed"] is True and entry["tier"] == "strong"
    assert "standup" not in repr(entry)


async def test_delete_by_day_takes_the_newest_of_the_day(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    early = add(skill, "standup", TODAY)
    late = add(skill, "budget", TODAY.replace(hour=15))
    assert await say(skill, ctx, "delete today's notes") == DELETED_ONE.format(name="budget")
    assert (skill.notes.folder / early.file).exists() and not (skill.notes.folder / late.file).exists()


async def test_delete_all_says_the_count_and_wipes_them(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    a, b = add(skill, "standup"), add(skill, "budget", TODAY.replace(hour=11))
    assert await say(skill, ctx, "delete all meeting notes") == DELETED_ALL.format(n=2)
    assert assistant.confirmer.asked[0][1] == CONFIRM_DELETE_ALL.format(n=2)
    assert not (skill.notes.folder / a.file).exists() and not (skill.notes.folder / b.file).exists()
    assert skill.notes.count() == 0 and skill._slugs == set()
    assert assistant.actions.entries[0]["args"] == {"count": 2}


@pytest.mark.parametrize("says_no_line, want", [(True, ""), (False, KEPT)])
async def test_a_no_keeps_them_and_speaks_once(tmp_path, says_no_line, want):
    # A bare yes, a no or silence: the confirmer has already said its line, so the skill adds nothing.
    # Escape: the confirmer said nothing, so the skill says "Kept them."
    skill, ctx, assistant = skill_with(tmp_path, answer=False, says_no_line=says_no_line)
    saved = add(skill)
    assert await say(skill, ctx, "delete my standup notes") == want
    assert (skill.notes.folder / saved.file).exists() and skill.notes.count() == 1
    assert assistant.actions.entries[0]["confirmed"] is False and assistant.actions.entries[0]["ok"] is False


async def test_no_match_asks_nothing(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    assert await say(skill, ctx, "delete all meeting notes") == NO_NOTES_YET
    add(skill)
    assert await say(skill, ctx, "delete my budget notes") == NO_NOTES_NAME.format(name="budget")
    assert await say(skill, ctx, "delete Monday's notes") == NO_NOTES_DAY.format(day="Monday")
    assert await say(skill, ctx, "delete today's budget notes") == NO_NOTES_NAME.format(name="budget")
    assert assistant.confirmer.asked == []
    assert skill.notes.count() == 1


async def test_without_an_assistant_nothing_is_deleted(tmp_path):
    skill, ctx, _ = skill_with(tmp_path)
    add(skill)
    bare = SkillContext(settings=ctx.settings, assistant=None)
    assert await skill.run(bare, Ask("delete", name="standup")) == KEPT
    assert skill.notes.count() == 1


async def test_notes_off_deletes_nothing(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    add(skill)
    assistant.notes_enabled = False
    assert await say(skill, ctx, "delete all meeting notes") == LINE_OFF
    assert skill.notes.count() == 1 and assistant.confirmer.asked == []


def test_guests_cannot_delete():
    assert MeetingNotesSkill.guest_ok is False


async def test_a_file_open_elsewhere_keeps_the_row_and_says_so(tmp_path, monkeypatch, caplog):
    skill, ctx, _ = skill_with(tmp_path)
    saved = add(skill)

    def locked(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(type(skill.notes.folder), "unlink", locked)
    with caplog.at_level(logging.INFO):
        assert await say(skill, ctx, "delete my standup notes") == DELETE_FAILED
    monkeypatch.undo()
    assert (skill.notes.folder / saved.file).exists()
    assert len(list(skill.notes.store.execute("SELECT * FROM meetings"))) == 1
    assert "standup" not in caplog.text


# --- the store -------------------------------------------------------------------------------------------------

@pytest.fixture
def notes(tmp_path):
    with Store(tmp_path / "arvex.db") as store:
        yield MeetingNotes(store, tmp_path / "meetings")


def test_a_row_pointing_outside_the_folder_is_never_deleted(notes, tmp_path):
    outside = tmp_path / "x.md"
    outside.write_text("keep me", encoding="utf-8")
    save(notes)
    notes.store.execute("UPDATE meetings SET file = '../x.md'")
    assert notes.latest() is None  # hidden from voice already
    row = next(iter(notes.store.execute("SELECT * FROM meetings")))
    assert notes.delete(_meeting(row)) is False
    assert notes.delete_all() == 0
    assert notes.prune(TODAY + timedelta(days=90), 30) == (0, 0)
    assert outside.read_text(encoding="utf-8") == "keep me"
    assert len(list(notes.store.execute("SELECT * FROM meetings"))) == 1  # the row stays


def audio_folder(notes, name, files=("chunk-0001.wav",), age_hours=0.0, extra=()):
    folder = notes.folder / name
    folder.mkdir(parents=True, exist_ok=True)
    when = datetime.now().timestamp() - age_hours * 3600
    for f in (*files, *extra):
        (folder / f).write_bytes(b"RIFF")
        os.utime(folder / f, (when, when))
    return folder


def test_delete_removes_the_meetings_audio_folder_by_its_minute_or_the_one_before(notes):
    saved = save(notes, start=TODAY.replace(minute=30))
    same = audio_folder(notes, "20261028-0930-standup")
    before = audio_folder(notes, "20261028-0929-standup")
    other = audio_folder(notes, "20261028-0930-budget")
    assert notes.delete(saved) is True
    assert not same.exists() and not before.exists()
    assert (other / "chunk-0001.wav").exists()


def test_only_wav_files_go_and_a_folder_with_other_files_stays(notes):
    saved = save(notes, start=TODAY.replace(minute=30))
    folder = audio_folder(notes, "20261028-0930-standup", extra=("readme.txt",))
    notes.delete(saved)
    assert folder.is_dir() and (folder / "readme.txt").exists() and not (folder / "chunk-0001.wav").exists()


def test_symlinked_audio_folders_are_skipped(notes, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.wav").write_bytes(b"RIFF")
    notes.folder.mkdir(parents=True, exist_ok=True)
    try:
        (notes.folder / "20261028-0930-standup").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("no symlinks here")
    save(notes, start=TODAY.replace(minute=30))
    notes.delete_all()
    notes.prune(TODAY + timedelta(days=90), 30, audio_hours=0)
    assert (elsewhere / "keep.wav").exists()


def test_prune_keeps_29_day_old_notes_and_removes_31_day_old_ones(notes):
    now = datetime(2026, 11, 30, 8, 0)
    young = save(notes, "young", start=now - timedelta(days=29))
    old = save(notes, "old", start=now - timedelta(days=31))
    assert notes.prune(now, 30) == (1, 0)
    assert (notes.folder / young.file).exists() and not (notes.folder / old.file).exists()
    assert notes.slugs() == {"young"}


def test_prune_drops_rows_whose_file_is_gone(notes):
    saved = save(notes)
    (notes.folder / saved.file).unlink()
    assert notes.prune(TODAY, 30) == (0, 0)
    assert list(notes.store.execute("SELECT * FROM meetings")) == []


def test_prune_removes_audio_older_than_a_day_only(notes):
    fresh = audio_folder(notes, "20261028-0930-standup", files=("a.wav",), age_hours=23)
    stale = audio_folder(notes, "20261027-0930-standup", files=("b.wav",), age_hours=25)
    assert notes.prune(datetime.now(), 30) == (0, 1)  # file times are real, so the clock is too
    assert (fresh / "a.wav").exists() and not stale.exists()


def test_delete_all_clears_all_audio(notes):
    save(notes)
    audio_folder(notes, "20200101-0000-anything", age_hours=0)
    assert notes.delete_all() == 1
    assert [p for p in notes.folder.iterdir()] == []


# --- start-up ---------------------------------------------------------------------------------------------------

async def test_startup_prune_runs_on_the_worker_and_logs_a_count(tmp_path, caplog):
    with Store(tmp_path / "arvex.db") as store:
        seed = MeetingNotes(store, tmp_path / "meetings")
        save(seed, "ancient", start=WED - timedelta(days=40))
        save(seed, "recent", start=WED - timedelta(days=2))
    with caplog.at_level(logging.INFO):
        skill, ctx, assistant = skill_with(tmp_path, keep_days=30)
        for _ in range(20):
            await asyncio.sleep(0)
            if assistant.actions.entries:
                break
    assert skill.notes.slugs() == {"recent"}
    [entry] = assistant.actions.entries
    assert entry["tool"] == "prune_meeting_notes" and entry["args"] == {"count": 1}
    assert "ancient" not in caplog.text and "ancient" not in repr(entry)


async def test_by_default_startup_keeps_every_note_however_old(tmp_path):
    with Store(tmp_path / "arvex.db") as store:
        seed = MeetingNotes(store, tmp_path / "meetings")
        save(seed, "ancient", start=WED - timedelta(days=400))
    skill, ctx, assistant = skill_with(tmp_path)  # ARVEX_NOTES_KEEP_DAYS unset
    await asyncio.sleep(0)
    assert skill.notes.slugs() == {"ancient"} and assistant.actions.entries == []


def test_prune_with_no_keep_days_keeps_notes_but_drops_missing_rows(notes):
    kept = save(notes, "kept", start=TODAY - timedelta(days=400))
    gone = save(notes, "gone")
    (notes.folder / gone.file).unlink()
    assert notes.prune(TODAY, 0) == (0, 0)
    assert notes.slugs() == {"kept"} and (notes.folder / kept.file).exists()


async def test_delete_old_notes_asks_with_the_count_and_deletes_after_yes(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    add(skill, "ancient", start=WED - timedelta(days=40))
    add(skill, "recent", start=WED - timedelta(days=2))
    assert await say(skill, ctx, "delete old meeting notes") == DELETED_OLD.format(n=1)
    [(tool, line, tier, irreversible)] = assistant.confirmer.asked
    assert line == CONFIRM_DELETE_OLD.format(n=1, days=30) and tier is Tier.STRONG and irreversible
    assert skill.notes.slugs() == {"recent"}
    assert assistant.actions.entries[-1]["args"] == {"count": 1}


async def test_delete_old_notes_uses_the_keep_days_setting_and_a_no_keeps_them(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path, answer=False, keep_days=7)
    add(skill, "lastweek", start=WED - timedelta(days=8))
    assert await say(skill, ctx, "delete old meeting notes") == ""  # the confirmer said its own line
    assert assistant.confirmer.asked[0][1] == CONFIRM_DELETE_OLD.format(n=1, days=7)
    assert skill.notes.slugs() == {"lastweek"}


async def test_delete_old_notes_with_none_that_old_asks_nothing(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    add(skill, "recent", start=WED - timedelta(days=2))
    assert await say(skill, ctx, "delete old meeting notes") == NO_OLD_NOTES.format(days=30)
    assert assistant.confirmer.asked == []


async def test_startup_with_nothing_to_prune_logs_nothing(tmp_path):
    skill, ctx, assistant = skill_with(tmp_path)
    await asyncio.sleep(0)
    assert assistant.actions.entries == []


@pytest.mark.parametrize("raw, want", [("", NOTES_KEEP_DAYS), ("7", 7), ("1", 1), ("0", NOTES_KEEP_DAYS),
                                       ("-3", NOTES_KEEP_DAYS), ("a month", NOTES_KEEP_DAYS)])
def test_keep_days_setting(monkeypatch, caplog, raw, want):
    monkeypatch.setenv("ARVEX_NOTES_KEEP_DAYS", raw)
    with caplog.at_level(logging.WARNING):
        assert notes_keep_days_from_env() == want
    assert ("ARVEX_NOTES_KEEP_DAYS" in caplog.text) == (raw not in ("", "7", "1"))
