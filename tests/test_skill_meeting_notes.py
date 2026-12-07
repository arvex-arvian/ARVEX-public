"""Saved meeting notes (#358): the Markdown file, the index row, the voice questions and the failure paths."""

import asyncio
import dataclasses
import logging
import shutil
import sqlite3
import subprocess
import threading
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import assistant as assistant_module
from arvex.assistant import Assistant, Event
from arvex.notes.messages import (
    COMMITMENTS_MORE,
    NO_NOTES_YET,
    OPEN_FAILED,
    ROUGH_NO_COMMITMENTS,
    SAVE_FAILED,
)
from arvex.notes.session import LINE_OFF, NotesSession
from arvex.notes.store import MeetingNotes, slugify
from arvex.notes.summarize import ActionItem, MeetingSummary
from arvex.notes.transcribe import TranscriptLine
from arvex.skills import SkillContext, find_skill
from arvex.skills.meeting_notes import MeetingNotesSkill, parse
from arvex.store import Store

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import wait_for
from .test_notes_wiring import FakeRunner

CANARY = "the purple walrus codeword"
LINES = [TranscriptLine(0, 30, f"Morning everyone. {CANARY} is the plan. I'll send the deck to Priya by Friday.")]
SUMMARY = MeetingSummary(
    "Standup. Ship on Friday.",
    decisions=("Ship on Friday",),
    action_items=(ActionItem("Book the room", "Marcus", "Thursday"), ActionItem("Check the numbers")),
    blockers=("Legal has not signed",),
    my_commitments=("Send the deck to Priya",),
)
WED = datetime(2026, 10, 28, 9, 30)  # a Wednesday
START = datetime(2026, 10, 27, 9, 30)  # the Tuesday before


def make_skill(tmp_path, now=WED, notes_enabled=True):
    skill = MeetingNotesSkill()
    skill.now = lambda: now
    ctx = SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db", notes_enabled=notes_enabled))
    assert skill.setup(ctx) is True  # off in the settings: still loaded, to say notes are off
    return skill, ctx


def session(topic="standup", seconds=1800.0):
    ticks = iter([0.0, seconds])
    return NotesSession(topic, 3600.0, clock=lambda: next(ticks))  # started at 0, "now" is `seconds` later


@pytest.fixture
def notes(tmp_path):
    with Store(tmp_path / "arvex.db") as store:
        yield MeetingNotes(store, tmp_path / "meetings")


def save(notes, topic="standup", start=START, summary=SUMMARY, lines=LINES, local_only=False):
    return notes.save(topic, start, start.replace(minute=59), local_only, summary, lines)


# --- the file and the index -------------------------------------------------

def test_saves_one_markdown_file_with_the_sections_in_order(notes):
    saved = save(notes)
    assert saved.file == "2026-10-27-0930-standup.md"
    text = (notes.folder / saved.file).read_text(encoding="utf-8")
    heads = [line for line in text.splitlines() if line.startswith("#")]
    assert heads == ["# standup", "## Summary", "## Decisions", "## Action items", "## Blockers",
                     "## Things I said I'd do", "## Transcript"]
    assert "Tuesday 27 October 2026" in text.splitlines()[2]
    assert "- Book the room (Marcus, due Thursday)" in text and "- Check the numbers" in text
    assert "due" not in text.split("- Check the numbers")[1].splitlines()[0]  # no date unless one was said
    assert "- Send the deck to Priya" in text and CANARY in text.split("## Transcript")[1]
    assert CANARY not in text.split("## Transcript")[0]  # the summary part never carries the transcript


def test_the_index_row_has_path_topic_times_local_only_and_the_item_count(notes):
    save(notes, local_only=True)
    row = notes.store.execute("SELECT * FROM meetings")[0]
    assert row["file"] == "2026-10-27-0930-standup.md" and row["topic"] == "standup"
    assert row["start_at"] == "2026-10-27T09:30:00" and row["end_at"] == "2026-10-27T09:59:00"
    assert row["local_only"] == 1 and row["action_items"] == 2
    assert CANARY not in row["summary_json"]  # the transcript never goes into the index


def test_a_local_only_meeting_is_saved_and_labelled_rough(notes):
    rough = MeetingSummary("", action_items=(ActionItem("I'll send the deck"),), rough=True)
    saved = save(notes, summary=rough, local_only=True)
    text = (notes.folder / saved.file).read_text(encoding="utf-8")
    assert "## Summary\n\nrough, not summarized" in text


def test_a_meeting_with_no_words_is_not_saved(notes):
    assert save(notes, lines=[]) is None
    assert save(notes, lines=[TranscriptLine(0, 60, "[gap]", gap=True)]) is None
    assert not notes.folder.exists() or list(notes.folder.iterdir()) == []
    assert notes.store.execute("SELECT * FROM meetings") == []


def test_no_audio_files_are_written(notes):
    save(notes)
    assert {p.suffix for p in notes.folder.iterdir()} == {".md"}


@pytest.mark.parametrize("topic, slug", [
    ("../../x", "x"), ("..\\..\\Windows\\evil", "windows-evil"), ("Budget Review!", "budget-review"),
    ("", "meeting"), ("   ", "meeting"), ("%$#", "meeting"), ("é日本", "meeting"),
    ("a" * 100, "a" * 40), ("-".join(["ab"] * 30), ("-".join(["ab"] * 30))[:40].strip("-")),
])
def test_slugs_are_safe(topic, slug):
    assert slugify(topic) == slug
    assert len(slug) <= 40


def test_an_unsafe_topic_still_saves_inside_the_meetings_folder(notes):
    saved = save(notes, topic="../../x")
    path = notes.path_of(saved)
    assert path.parent == notes.folder.resolve() and path.is_file()
    assert saved.file == "2026-10-27-0930-x.md"
    assert not (notes.folder.parent / "x.md").exists()


def test_a_tampered_index_row_cannot_point_outside_the_folder(notes):
    saved = save(notes)
    notes.store.execute("UPDATE meetings SET file = '../arvex.db'")
    with pytest.raises(ValueError):
        notes.path_of(dataclasses.replace(saved, file="../arvex.db"))
    assert notes.latest() is None and notes.named("standup") is None  # never listed either


def test_the_same_name_in_the_same_minute_gets_a_new_file(notes):
    first = save(notes, lines=[TranscriptLine(0, 5, "first meeting words")])
    second = save(notes, lines=[TranscriptLine(0, 5, "second meeting words")])
    third = save(notes)
    assert (first.file, second.file, third.file) == (
        "2026-10-27-0930-standup.md", "2026-10-27-0930-standup-2.md", "2026-10-27-0930-standup-3.md")
    assert "first meeting words" in (notes.folder / first.file).read_text(encoding="utf-8")


def test_a_failed_index_write_leaves_no_file_behind(notes):
    notes.store.execute("DROP TABLE meetings")
    with pytest.raises(sqlite3.Error):
        save(notes)
    assert list(notes.folder.iterdir()) == []


def test_an_unwritable_folder_raises(tmp_path):
    (tmp_path / "meetings").write_text("a file where the folder should be")
    with Store(tmp_path / "arvex.db") as store, pytest.raises(OSError):
        save(MeetingNotes(store, tmp_path / "meetings"))


def test_meetings_are_not_committed():
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run(["git", "check-ignore", "data/meetings/2026-10-27-0930-standup.md"], cwd=root,
                         capture_output=True, text=True)
    assert out.returncode == 0, "data/meetings/ must stay git-ignored"


# --- lookups ------------------------------------------------------------------

def test_lookup_by_day_by_name_and_latest(notes):
    save(notes, "standup", START)
    save(notes, "retro", START.replace(day=25))
    save(notes, "standup", START.replace(hour=15))
    assert [m.start.hour for m in notes.on_day(date(2026, 10, 27))] == [9, 15]
    assert [m.start.hour for m in notes.on_day(date(2026, 10, 27), before_noon=True)] == [9]
    assert notes.on_day(date(2026, 10, 26)) == []
    assert notes.named("stand up").start.hour == 15  # the newest wins
    assert notes.named("retro").topic == "retro" and notes.named("sprint") is None
    assert notes.latest().start.hour == 15
    assert notes.slugs() == {"standup", "retro"}


# --- what is heard ---------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "read me my standup notes", "Read my standup notes", "read me the notes from yesterday",
    "read me yesterday's notes", "read me my notes from Tuesday", "read me the last meeting notes",
    "what did I say I'd do yesterday?", "what did I promise today", "what did I take on",
    "what did I say I would do on Tuesday",
    "open today's notes", "open the last meeting notes", "open my meeting notes", "open my standup notes",
    "open the notes from yesterday", "ARVEX, open yesterday's notes please",
])
def test_the_phrases_are_taken(text):
    assert parse(text, {"standup"}) is not None


@pytest.mark.parametrize("text", [
    "take notes for the standup", "what did we decide", "read me the script", "read me my email",
    "read me my notes", "what did I say?", "what did I say I'd do about dinner",
    "what did I promise my mother yesterday",
    "open my notes", "show my notes", "open the notes", "open my retro notes", "open my standup notes and close it",
    "read me my standup notes and then call Priya", "open Spotify",
])
def test_near_misses_are_left_alone(text):
    assert parse(text, {"standup"}) is None


def test_the_three_asks_mean_what_they_say():
    slugs = {"standup"}
    assert (parse("read me my standup notes", slugs).kind, parse("read me my standup notes", slugs).name) == (
        "read", "standup")
    assert parse("read me tuesday's notes", slugs).day == "tuesday"
    latest = parse("read me the last meeting notes", slugs)
    assert latest.name == "" and latest.day == ""
    assert parse("what did I promise yesterday", slugs).kind == "commitments"
    assert parse("open this morning's notes", slugs) is None  # not in the table: "this morning" is for the questions


def test_this_skill_asks_before_the_web_and_apps_skills():
    assert MeetingNotesSkill.order < 90 and MeetingNotesSkill.guest_ok is False


# --- the skill ----------------------------------------------------------------------

async def stop(skill, ctx, topic="standup", summary=SUMMARY, lines=LINES, local_only=False, seconds=1800.0):
    return await skill.save_meeting(session(topic, seconds), lines, summary, local_only)


async def ask(skill, ctx, text):
    found = find_skill([skill], text)
    assert found is not None, text
    return await skill.run(ctx, found[1])


async def test_save_uses_the_time_the_meeting_ran(tmp_path):
    skill, ctx = make_skill(tmp_path)
    assert await stop(skill, ctx) is True
    row = skill.notes.store.execute("SELECT start_at, end_at FROM meetings")[0]
    assert row["end_at"] == "2026-10-28T09:30:00" and row["start_at"] == "2026-10-28T09:00:00"
    await skill.close()


async def test_nobody_spoke_means_nothing_saved(tmp_path):
    skill, ctx = make_skill(tmp_path)
    assert await stop(skill, ctx, lines=[]) is False
    assert await ask(skill, ctx, "read me my notes from today") == NO_NOTES_YET
    await skill.close()


async def test_read_by_name_reads_the_summary_never_the_transcript(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START.replace(day=28))
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    skill._slugs.add("standup")
    line = await ask(skill, ctx, "read me my standup notes")
    assert line.startswith("Your standup notes from yesterday. Three things from the meeting.")
    assert "You said you'd Send the deck to Priya." in line and CANARY not in line
    await skill.close()


async def test_read_by_day_and_the_no_match_lines(tmp_path):
    skill, ctx = make_skill(tmp_path)  # Wednesday
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    assert (await ask(skill, ctx, "read me the notes from tuesday")).startswith("Your standup notes from Tuesday.")
    assert await ask(skill, ctx, "read me the notes from monday") == "No notes from Monday."
    assert (await ask(skill, ctx, "read me the notes from yesterday")).startswith("Your standup notes from yesterday.")
    assert await ask(skill, ctx, "read me the notes from today") == "No notes from today."
    assert await ask(skill, ctx, "read me my retro notes") == "I have no retro notes."
    await skill.close()


async def test_two_meetings_on_one_day_read_the_newest_and_say_so(tmp_path):
    skill, ctx = make_skill(tmp_path)
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    skill.notes.save("retro", START.replace(hour=15), START, False, MeetingSummary("x", decisions=("Done",)), LINES)
    line = await ask(skill, ctx, "read me the notes from tuesday")
    assert line.startswith("Your retro notes from Tuesday.") and "another meeting from that day" in line
    await skill.close()


async def test_commitments_for_a_day(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START.replace(day=28))
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    skill.notes.save("retro", START.replace(hour=15), START, False,
                     MeetingSummary("x", my_commitments=("Send the deck to Priya", "Book the review room")), LINES)
    line = await ask(skill, ctx, "what did I say I'd do yesterday?")
    assert line == "Yesterday you said you'd Send the deck to Priya and Book the review room."  # no repeat
    assert await ask(skill, ctx, "what did I promise") == line  # no day: the newest meeting's day
    await skill.close()


async def test_commitments_cap_at_three_and_count_the_rest(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    many = MeetingSummary("x", my_commitments=tuple(f"do thing {i}" for i in range(5)))
    skill.notes.save("standup", START, START, False, many, LINES)
    line = await ask(skill, ctx, "what did I take on today")
    assert line == "Today you said you'd do thing 0, do thing 1 and do thing 2." + COMMITMENTS_MORE.format(n=2)
    await skill.close()


async def test_no_commitments_and_rough_meetings(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    skill.notes.save("standup", START, START, False, MeetingSummary("x", decisions=("Done",)), LINES)
    assert await ask(skill, ctx, "what did I take on today") == "You didn't take anything on today."
    assert await ask(skill, ctx, "what did I say I'd do on monday") == "No notes from Monday."
    skill.notes.save("rough", START.replace(hour=11), START, True, MeetingSummary("", rough=True), LINES)
    assert await ask(skill, ctx, "what did I take on today") == ROUGH_NO_COMMITMENTS
    await skill.close()


async def test_first_ever_question_says_nothing_is_saved(tmp_path):
    skill, ctx = make_skill(tmp_path)
    for text in ("read me my standup notes", "what did I promise yesterday", "read me the last meeting notes"):
        assert await ask(skill, ctx, text) == NO_NOTES_YET
    await skill.close()


async def test_open_uses_the_default_editor_and_says_one_line(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    opened = []
    skill.startfile = opened.append
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    assert await ask(skill, ctx, "open today's notes") == "Opening your standup notes."
    assert opened == [str(skill.notes.folder.resolve() / "2026-10-27-0930-standup.md")]
    assert await ask(skill, ctx, "open the last meeting notes") == "Opening your standup notes."
    assert await ask(skill, ctx, "open yesterday's notes") == "No notes from yesterday."
    await skill.close()


async def test_open_failures_are_one_short_line(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)

    def boom(path):
        raise OSError("no editor")

    skill.startfile = boom
    assert await ask(skill, ctx, "open today's notes") == OPEN_FAILED
    skill.startfile = None  # not Windows
    assert await ask(skill, ctx, "open today's notes") == OPEN_FAILED
    opened = []
    skill.startfile = opened.append
    shutil.copy(skill.notes.folder / "2026-10-27-0930-standup.md", skill.notes.folder / "run-me.exe")
    skill.notes.store.execute("UPDATE meetings SET file = 'run-me.exe'")  # a tampered row names a program
    assert await ask(skill, ctx, "open today's notes") == OPEN_FAILED and opened == []
    await skill.close()


async def test_deleting_the_file_forgets_the_meeting_by_voice(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    skill.startfile = lambda path: None
    skill.notes.save("standup", START, START, False, SUMMARY, LINES)
    (skill.notes.folder / "2026-10-27-0930-standup.md").unlink()  # the file was deleted by hand
    for text in ("open today's notes", "read me my standup notes", "what did I promise today"):
        assert await ask(skill, ctx, text) == NO_NOTES_YET, text  # the summary in the index is not read out
    await skill.close()


async def test_notes_switched_off_say_so(tmp_path):
    skill, ctx = make_skill(tmp_path, now=START)
    ctx.assistant = SimpleNamespace(notes_enabled=False)
    assert await ask(skill, ctx, "what did I promise today") == LINE_OFF
    await skill.close()


async def test_notes_off_in_the_settings_still_answer_instead_of_claude(tmp_path):
    skill, ctx = make_skill(tmp_path, notes_enabled=False)
    assert skill.notes is None and not (tmp_path / "arvex.db").exists()  # nothing opened
    for text in ("what did I promise today", "read me my standup notes", "open today's notes"):
        assert await ask(skill, ctx, text) == LINE_OFF, text
    await skill.close()


def test_the_skill_is_off_without_a_usable_database(tmp_path):
    bad = tmp_path / "blocker"
    bad.write_text("x")
    ctx = SkillContext(settings=SimpleNamespace(db_path=bad / "arvex.db", notes_enabled=True))
    assert MeetingNotesSkill().setup(ctx) is False
    assert MeetingNotesSkill().setup(SkillContext()) is False


# --- wired into the assistant -----------------------------------------------------------

@pytest.fixture(autouse=True)
def fast_poll(monkeypatch):
    monkeypatch.setattr(assistant_module, "NOTES_POLL_SECONDS", 0.01)


@pytest.fixture
async def office(tmp_path):
    tasks, skills = [], []

    def start(lines=LINES, skill_ok=True):
        hub, synth = RecordingHub(), FakeSynth()
        runner = FakeRunner(synth)
        runner.lines = list(lines)
        skill, ctx = make_skill(tmp_path, now=WED)
        skills.append(skill)

        def factory(session, mic_feed, source, on_notice, on_crash):
            runner.crash = on_crash
            return runner

        assistant = Assistant(hub, FakeBrain(), synth, follow_up_seconds=0, notes_runner_factory=factory,
                              skills=[skill], skill_context=ctx)
        assistant.skill_context.hub = hub
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant, hub, synth, skill

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for skill in skills:
        await skill.close()


def wake(assistant, text):
    assistant.events.put_nowait(Event("wake", text))


async def run_meeting(assistant, hub, topic="standup"):
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, f"take notes on {topic}")
    await wait_for(lambda: hub.state == "notes")
    wake(assistant, "stop notes")
    await wait_for(lambda: assistant.notes is None and hub.state == "idle" and assistant._last_meeting is not None)


async def test_stopping_a_meeting_saves_it_silently(office, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    assistant, hub, synth, skill = office()
    await run_meeting(assistant, hub)
    files = list((tmp_path / "meetings").glob("*.md"))
    assert len(files) == 1 and files[0].name.endswith("-standup.md")
    assert CANARY in files[0].read_text(encoding="utf-8")
    assert skill.notes.store.execute("SELECT COUNT(*) AS n FROM meetings")[0]["n"] == 1
    assert "aved" not in " ".join(synth.texts) and "couldn't" not in " ".join(synth.texts)  # nothing extra said
    assert CANARY not in caplog.text and "walrus" not in caplog.text  # logs never carry the transcript


async def test_an_empty_meeting_is_not_saved_and_nothing_extra_is_said(office, tmp_path):
    assistant, hub, synth, skill = office(lines=[])
    await run_meeting(assistant, hub)
    assert not (tmp_path / "meetings").exists() or not list((tmp_path / "meetings").iterdir())
    assert SAVE_FAILED not in " ".join(synth.texts)


async def test_a_failed_save_is_logged_without_the_transcript_and_said_once(office, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    (tmp_path / "meetings").write_text("blocked")  # the folder cannot be made
    assistant, hub, synth, skill = office()
    await run_meeting(assistant, hub)
    await wait_for(lambda: SAVE_FAILED in " ".join(synth.texts))
    said = " ".join(synth.texts)  # spoken a sentence at a time
    assert said.count(SAVE_FAILED) == 1 and said.endswith(SAVE_FAILED)
    assert CANARY not in caplog.text
    assert [r for r in caplog.records if "save the meeting notes" in r.getMessage()][0].levelno == logging.WARNING
    assert assistant._last_meeting is not None  # "what did we decide?" still works


async def test_a_failed_save_after_the_summary_was_cut_in_on_is_silent(office, tmp_path):
    (tmp_path / "meetings").write_text("blocked")
    assistant, hub, synth, skill = office()
    await wait_for(lambda: hub.state == "idle")
    assert await assistant._meeting_done(session(), "stopped", LINES, SUMMARY) is True  # reported, not raised
    assert await assistant._on_notes_ended(session(), "stopped", LINES, speak=False) is None
    assert SAVE_FAILED not in " ".join(synth.texts)  # the summary was cut in on: the log line is enough


async def test_a_failed_save_after_stop_over_the_summary_is_silent(office, tmp_path):
    (tmp_path / "meetings").write_text("blocked")
    assistant, hub, synth, skill = office()
    await wait_for(lambda: hub.state == "idle")
    said = []

    async def stopped(prefix, text):  # "stop" or Esc while the summary is read
        said.append(text)
        return Event("stop")

    assistant._respond = stopped
    assert await assistant._on_notes_ended(session(), "stopped", LINES) is None  # a stop is not passed on
    assert len(said) == 1 and SAVE_FAILED not in said[0]


async def test_the_meeting_is_on_disk_before_the_summary_is_read(office, tmp_path):
    assistant, hub, synth, skill = office()
    await wait_for(lambda: hub.state == "idle")
    seen = []

    async def reading(prefix, text):
        await wait_for(lambda: list((tmp_path / "meetings").glob("*.md")))  # closing ARVEX now loses nothing
        seen.append(text)

    assistant._respond = reading
    assert await assistant._on_notes_ended(session(), "stopped", LINES) is None
    assert len(seen) == 1


async def test_a_slow_save_says_nothing_and_finishes_in_the_background(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr("arvex.skills.meeting_notes.SAVE_TIMEOUT", 0.05)
    skill, ctx = make_skill(tmp_path)
    release = threading.Event()
    real_save = skill.notes.save

    def slow_save(*args):
        release.wait(5)
        return real_save(*args)

    skill.notes.save = slow_save
    assert await stop(skill, ctx) is True  # not reported as a failure: it may still be saved
    assert "slow" in caplog.text and not skill.match("open my standup notes")
    release.set()
    await wait_for(lambda: skill.match("open my standup notes") is not None)  # found without a restart
    assert "Meeting notes saved" in caplog.text
    await skill.close()


async def test_a_slow_save_that_then_fails_is_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("arvex.skills.meeting_notes.SAVE_TIMEOUT", 0.05)
    skill, ctx = make_skill(tmp_path)
    release = threading.Event()

    def slow_fail(*args):
        release.wait(5)
        raise OSError("disk full")

    skill.notes.save = slow_fail
    assert await stop(skill, ctx) is True
    release.set()
    await wait_for(lambda: "Couldn't save the meeting notes (OSError)" in caplog.text)
    await skill.close()


async def test_saving_then_asking_by_voice(office, tmp_path):
    assistant, hub, synth, skill = office()
    await run_meeting(assistant, hub)
    before = len(synth.texts)
    wake(assistant, "read me my standup notes")
    await wait_for(lambda: any("Your standup notes from today." in t for t in synth.texts[before:]))
    assert not any(CANARY in t for t in synth.texts)


async def test_open_my_notes_still_opens_the_memory_page(office):
    assistant, hub, synth, skill = office()
    await wait_for(lambda: hub.state == "idle")
    wake(assistant, "open my notes")
    await wait_for(lambda: any("memory" in t for t in synth.texts))  # the memory page's answer (memory is off here)
    assert not any("Opening" in t or "No notes" in t for t in synth.texts)
