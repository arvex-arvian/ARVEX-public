"""How fast ARVEX replies today (#788), from fixture logs: no mic, speakers, API key or real log file."""

import logging
import time
from datetime import date, timedelta

import pytest

from arvex.console import LOG_FORMAT
from arvex.skills import SkillContext, discover
from arvex.skills.cards import CardsSkill
from arvex.skills.reply_speed import (
    SAID_CHART,
    SAID_NO_CHART,
    SAID_NONE,
    ReplySpeedSkill,
    Turn,
    parse_line,
    read_turns,
)

from .fakes import RecordingHub
from .timing import SLOWDOWN, took

TODAY = date(2026, 10, 27)  # a Tuesday


def line(day: date, text: float = 0.4, reply: float | None = 1.2, voice: float = 1.8, old: bool = False,
         typed: bool = False, at: str = "09:15:02,123") -> str:
    """One Turn timing line as the log file holds it."""
    where = "your typed message" if typed else "the end of your pause"
    second = "-" if reply is None else f"{reply:.1f} s"
    return (f"{day.isoformat()} {at} INFO  arvex.assistant: Turn timing (from {where}): "
            f"text {text:.1f} s, {'first words' if old else 'reply'} {second}, voice {voice:.1f} s\n")


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=n)


def week(voice: float = 1.8, days: int = 7, **kw) -> list[str]:
    """Two turns on each of the `days` days before today."""
    return [line(days_ago(n), voice=voice, **kw) for n in range(1, days + 1) for _ in range(2)]


def today(n: int = 3, **kw) -> list[str]:
    return [line(TODAY, **kw) for _ in range(n)]


def write(tmp_path, lines: list[str], name: str = "arvex.log"):
    path = tmp_path / "arvex.log"
    (tmp_path / name).write_text("".join(lines), encoding="utf-8")
    return path


def skill_for(path) -> ReplySpeedSkill:
    return ReplySpeedSkill(log_path=path, today=lambda: TODAY)


async def ask(tmp_path, lines: list[str], request: str = "ask", hub=None) -> str:
    path = write(tmp_path, lines)
    return await skill_for(path).run(SkillContext(hub=hub), request)


# --- phrases -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["How fast are you today?", "how quick are you today", "What's your reply speed?",
                                  "are you slow today", "How's your speed?", "Arvex, how fast are you today?",
                                  "hey arvex how’s your speed today", "how fast are your replies today"])
def test_speed_questions_match(text):
    assert ReplySpeedSkill().match(text) == "ask"


@pytest.mark.parametrize("text", ["show my speed chart", "Show the speed chart.", "show my reply speed",
                                  "can you show me my speed chart"])
def test_chart_phrases_match(text):
    assert ReplySpeedSkill().match(text) == "show"


@pytest.mark.parametrize("text", ["how's the office", "how's the office doing", "office status",
                                  "what got merged today", "anything waiting on me", "how fast is a cheetah",
                                  "how fast are you at maths",
                                  "what's the speed of light", "show my calendar", "are you slow", "speed up", ""])
def test_other_questions_are_left_alone(text):
    assert ReplySpeedSkill().match(text) is None


def test_found_by_discovery_and_no_other_skill_takes_the_phrases():
    assert ReplySpeedSkill in discover()
    for cls in discover():
        if cls is ReplySpeedSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ["how fast are you today", "what's your reply speed", "are you slow today", "how's your speed",
                     "show my speed chart"]:
            assert other.match(text) is None, (cls.__name__, text)


# --- reading the log ---------------------------------------------------------------------------------------------
def test_the_real_log_format_is_read_back():
    record = logging.LogRecord("arvex.assistant", logging.INFO, __file__, 1,
                               "Turn timing (from %s): text %s, reply %s, voice %.1f s",
                               ("the end of your pause", "0.4 s", "1.2 s", 1.8), None)
    formatted = logging.Formatter(LOG_FORMAT).format(record)
    turn = parse_line(formatted)
    assert turn is not None and (turn.text, turn.reply, turn.voice) == (0.4, 1.2, 1.8)
    assert turn.day == date.fromtimestamp(record.created)


def test_typed_turns_and_other_lines_are_ignored(tmp_path):
    lines = [
        line(TODAY, typed=True),
        f"{TODAY} 09:00:00,000 INFO  arvex.brain: Turn timing (from the end of your pause): "
        "text 9.0 s, reply 9.0 s, voice 9.0 s\n",
        f"{TODAY} 09:00:00,000 WARNING arvex.assistant: Text-to-speech failed again for a 40-character sentence\n",
        "Traceback (most recent call last):\n",
        "garbage Turn timing (from the end of your pause): text x s\n",
        line(TODAY, voice=2.0),
    ]
    turns = read_turns(write(tmp_path, lines))
    assert turns == [Turn(TODAY, 0.4, 1.2, 2.0)]


def test_old_lines_and_lines_without_a_reply_still_parse():
    assert parse_line(line(TODAY, old=True)) == Turn(TODAY, 0.4, 1.2, 1.8)
    assert parse_line(line(TODAY, reply=None)) == Turn(TODAY, 0.4, None, 1.8)


def test_the_rotated_files_are_read_too_and_missing_ones_are_fine(tmp_path):
    write(tmp_path, [line(days_ago(3))], "arvex.log.3")
    write(tmp_path, [line(days_ago(1))], "arvex.log.1")
    path = write(tmp_path, [line(TODAY)])
    assert [t.day for t in read_turns(path)] == [days_ago(3), days_ago(1), TODAY]
    assert read_turns(tmp_path / "nothing.log") == []


def test_an_unreadable_file_is_skipped_with_a_warning(tmp_path, caplog):
    (tmp_path / "arvex.log.1").mkdir()  # opening a folder raises an OSError
    path = write(tmp_path, [line(TODAY)])
    assert len(read_turns(path)) == 1
    assert "arvex.log.1" in caplog.text


def test_reading_a_4_mb_log_takes_under_200_ms(tmp_path):
    filler = f"{TODAY} 09:00:00,000 INFO  arvex.assistant: Listening for a follow-up for 6.0 s with the mic open\n"
    chunk = (filler * 9 + line(TODAY)) * 1100  # about 1 MB per file
    for name in ("arvex.log", "arvex.log.1", "arvex.log.2", "arvex.log.3"):
        (tmp_path / name).write_text(chunk, encoding="utf-8")
    assert sum(f.stat().st_size for f in tmp_path.iterdir()) >= 4_000_000
    started, cpu_started = time.perf_counter(), time.thread_time()
    turns = read_turns(tmp_path / "arvex.log")
    wall, cpu = time.perf_counter() - started, time.thread_time() - cpu_started
    # The 200 ms goal, on CPU time so a busy laptop doesn't fail it; the wall clock gets headroom (#2067)
    assert cpu < 0.2, took("Reading a 4 MB log, on CPU time,", cpu, 0.2)
    assert wall < 0.2 * SLOWDOWN, took("Reading a 4 MB log", wall, 0.2 * SLOWDOWN)
    assert len(turns) == 4400


# --- what ARVEX says ---------------------------------------------------------------------------------------------
async def test_a_normal_day(tmp_path):
    said = await ask(tmp_path, week(1.8) + today(voice=1.8))
    assert said == ("Today I'm averaging 1.8 seconds to my first word, about the same as the last week. "
                    "The brain is the slowest part.")


async def test_a_slow_day_says_so_and_names_what_holds_it_up(tmp_path):
    said = await ask(tmp_path, week(1.8) + today(voice=2.6))
    assert said == ("I'm slower than usual today: 2.6 seconds to my first word, against 1.8 over the last week. "
                    "The voice is what's holding me up.")


@pytest.mark.parametrize("recent, now", [(1.8, 2.2), (0.4, 0.6)])  # 22% slower; 50% but only 0.2 s slower
async def test_a_little_slower_is_about_the_same(tmp_path, recent, now):
    said = await ask(tmp_path, week(recent) + today(voice=now))
    assert "about the same as the last week" in said


async def test_a_quick_day(tmp_path):
    said = await ask(tmp_path, week(1.8) + today(voice=1.3, reply=0.9))
    assert said.startswith("Today I'm averaging 1.3 seconds to my first word, quicker than the last week.")


async def test_no_timing_lines_at_all(tmp_path):
    assert await ask(tmp_path, [line(TODAY, typed=True)]) == SAID_NONE
    assert await skill_for(tmp_path / "missing.log").run(SkillContext(), "ask") == SAID_NONE


async def test_fewer_than_three_turns_today(tmp_path):
    assert await ask(tmp_path, week(1.7, days=5) + today(2)) == (
        "Not enough replies today yet. Over the last 5 days I've averaged 1.7 seconds.")
    assert await ask(tmp_path, today(2)) == "Not enough replies today yet."
    assert await ask(tmp_path, week(1.7, days=1)) == "Not enough replies today yet. Yesterday I averaged 1.7 seconds."


async def test_under_a_week_of_history_never_claims_a_week(tmp_path):
    said = await ask(tmp_path, week(1.8, days=3) + today())
    assert "about the same as the last 3 days" in said and "week" not in said
    slow = await ask(tmp_path, week(1.0, days=1) + today(voice=2.0))
    assert "against 1.0 yesterday" in slow


async def test_days_older_than_a_week_are_left_out(tmp_path):
    said = await ask(tmp_path, [line(days_ago(9), voice=9.0), line(days_ago(2), voice=1.8)] + today())
    assert "about the same as the last 2 days" in said


@pytest.mark.parametrize("times, step", [
    (dict(text=1.5, reply=1.8, voice=2.1), "Speech to text is the slowest part."),
    (dict(text=0.3, reply=1.5, voice=1.8), "The brain is the slowest part."),
    (dict(text=0.3, reply=0.6, voice=1.8), "The voice is the slowest part."),
    (dict(text=0.3, reply=None, voice=1.8), "The brain and voice together are the slowest part."),
])
async def test_the_slowest_step(tmp_path, times, step):
    assert (await ask(tmp_path, today(**times))).endswith(step)


async def test_old_lines_split_the_brain_from_the_voice(tmp_path):
    said = await ask(tmp_path, today(old=True, text=0.3, reply=0.6, voice=1.8))
    assert said.endswith("The voice is the slowest part.")


# --- the card ------------------------------------------------------------------------------------------------------
async def test_the_answer_shows_the_week_card(tmp_path):
    hub = RecordingHub()
    lines = [line(days_ago(n), voice=1.8) for n in (1, 2, 4, 8)] + today(voice=2.6)
    await ask(tmp_path, lines, hub=hub)
    (msg,) = hub.of_type("list")
    assert msg["kind"] == "bars" and msg["label"] == "Reply speed · first word" and msg["name"] == "Today 2.6 s"
    assert [(i["text"], i["value"], i["today"]) for i in msg["items"]] == [
        ("Fri", 1.8, False), ("Sun", 1.8, False), ("Mon", 1.8, False), ("Today", 2.6, True)]
    assert msg["ref"] == 1.8 and msg["slow"] is True
    assert msg["note"] == "Last 4 days 1.8 s · slowest: the voice"
    assert hub.list_view  # so "hide that" and "hide the chart" can take it away


async def test_the_card_with_too_few_turns_today_has_no_today_row(tmp_path):
    hub = RecordingHub()
    await ask(tmp_path, week(1.7, days=2) + today(2), hub=hub)
    (msg,) = hub.of_type("list")
    assert msg["name"] == "Today —" and [i["text"] for i in msg["items"]] == ["Sun", "Mon"]
    assert msg["slow"] is False and msg["note"] == "Last 2 days 1.7 s · slowest: the brain"


async def test_show_my_speed_chart(tmp_path):
    hub = RecordingHub()
    assert await ask(tmp_path, week(1.8) + today(), "show", hub) == SAID_CHART
    assert len(hub.of_type("list")[-1]["items"]) == 7  # six days before today, and today


async def test_show_my_speed_chart_with_nothing_to_chart_shows_no_card(tmp_path):
    hub = RecordingHub()
    assert await ask(tmp_path, today(2), "show", hub) == SAID_NO_CHART
    assert await ask(tmp_path, [], "show", hub) == SAID_NO_CHART
    assert hub.of_type("list") == []


async def test_a_face_failure_still_gives_the_spoken_answer(tmp_path):
    class BrokenHub:
        async def send_list(self, *args, **kwargs):
            raise ConnectionResetError("face gone")

    said = await ask(tmp_path, week(1.8) + today(), hub=BrokenHub())
    assert said.startswith("Today I'm averaging 1.8 seconds")


@pytest.mark.parametrize("text", ["hide the chart", "close the chart", "Arvex, hide the chart please"])
def test_the_chart_closes_like_the_other_cards(text):
    assert CardsSkill().match(text) == "hide"


async def test_a_plain_list_message_is_unchanged():
    hub = RecordingHub()
    await hub.send_list("shopping", [{"text": "milk", "done": False}])
    assert hub.of_type("list") == [{"type": "list", "name": "shopping", "items": [{"text": "milk", "done": False}],
                                    "changed": None}]
