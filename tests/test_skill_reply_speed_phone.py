""""How fast are you on the phone?" (#1970): the phone's voice_latency lines, from fixture logs only."""

import logging
import time

import pytest

from arvex.console import LOG_FORMAT
from arvex.phone_events import PhoneEvent, line
from arvex.skills import SkillContext, discover
from arvex.skills.reply_speed import ReplySpeedSkill
from arvex.skills.reply_speed_phone import SAID_NONE, ReplySpeedPhoneSkill, parse_total

AT_MS = int(time.mktime((2026, 12, 1, 9, 15, 2, 0, 0, -1)) * 1000)


def logged(message: str, name: str = "arvex.phone", level: int = logging.INFO) -> str:
    """One log file line, through the formatter the file handler uses."""
    record = logging.LogRecord(name, level, __file__, 1, message, None, None)
    return logging.Formatter(LOG_FORMAT).format(record) + "\n"


def latency(total_ms: int | None, reply_ms: int | None = 900, age_ms: int = 0) -> str:
    ev = PhoneEvent("voice_latency", at_ms=AT_MS, age_ms=age_ms, total_ms=total_ms, reply_ms=reply_ms)
    return logged(line(ev))


async def ask(tmp_path, lines, rotated=()):
    path = tmp_path / "arvex.log"
    path.write_text("".join(lines), encoding="utf-8")
    if rotated:
        (tmp_path / "arvex.log.1").write_text("".join(rotated), encoding="utf-8")
    return await ReplySpeedPhoneSkill(log_path=path).run(SkillContext(hub=None), "phone")


@pytest.mark.parametrize("text", ["How fast are you on the phone?", "Arvex, how fast are you on my phone",
                                  "how quick are you on the phone", "What's your phone reply time?"])
def test_the_phone_phrases_match(text):
    assert ReplySpeedPhoneSkill().match(text) == "phone"


@pytest.mark.parametrize("text", ["how fast are you", "how fast are you today", "what's your reply time",
                                  "how fast is my phone", "how fast are you on the phone with mum"])
def test_other_questions_are_left_alone(text):
    assert ReplySpeedPhoneSkill().match(text) is None


def test_plain_how_fast_still_goes_to_the_pc_turns():
    assert ReplySpeedSkill().match("how fast are you") == "recent"
    assert ReplySpeedSkill().match("how fast are you on the phone") is None


def test_no_other_skill_takes_the_phone_question():
    for cls in discover("arvex.skills"):
        if cls is ReplySpeedPhoneSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ["how fast are you on the phone", "whats your phone reply time"]:
            assert other.match(text) is None, (cls.__name__, text)


async def test_no_lines_says_so_without_guessing(tmp_path):
    turn = logged("Turn timing (from the end of your pause): text 0.4 s, reply 1.2 s, voice 1.8 s", "arvex.assistant")
    assert await ask(tmp_path, [turn, logged("[phone] page hidden (phone 09.15.02.000)")]) == SAID_NONE


async def test_missing_log_files_dont_raise(tmp_path):
    assert await ReplySpeedPhoneSkill(log_path=tmp_path / "nope.log").run(SkillContext(hub=None), "") == SAID_NONE


async def test_one_turn(tmp_path):
    assert await ask(tmp_path, [latency(2140)]) == ("On your last phone turn I started speaking in 2.1 seconds, "
                                                    "under the 2.5 second target.")


async def test_one_slow_turn_says_over(tmp_path):
    said = await ask(tmp_path, [latency(3020)])
    assert said == "On your last phone turn I started speaking in 3.0 seconds, over the 2.5 second target."


async def test_only_the_newest_ten_of_twelve_count(tmp_path):
    old = [latency(9900), latency(9800)]  # in the rotated file, older than the last ten: never counted
    recent = [latency(ms) for ms in (1000, 1200, 1400, 1600, 1800, 2000, 2200, 2400, 2600, 4100)]
    said = await ask(tmp_path, recent[2:], rotated=old + recent[:2])
    assert said == ("Over your last ten phone turns I started speaking in a median of 1.9 seconds, worst 4.1. "
                    "8 of 10 were under 2.5 seconds.")


async def test_exactly_the_target_is_not_under_it(tmp_path):
    said = await ask(tmp_path, [latency(2500), latency(2499)])
    assert said.endswith("1 of 2 was under 2.5 seconds.")
    assert said.startswith("Over your last two phone turns")


async def test_lines_with_no_total_are_skipped(tmp_path):
    said = await ask(tmp_path, [latency(None), latency(None, reply_ms=None), latency(1800, age_ms=4200)])
    assert said == "On your last phone turn I started speaking in 1.8 seconds, under the 2.5 second target."


def test_only_the_whole_line_counts():
    assert parse_total(latency(1800)) == 1.8
    # a reason (free text from the phone) can't slip a fake time in front of the real one
    ev = PhoneEvent("voice_latency", reason="total 1 ms", at_ms=AT_MS, total_ms=5000)
    assert parse_total(logged(line(ev))) is None
    assert parse_total(logged("[phone] voice latency total 900 ms (phone 09.15.02.000)", "arvex.assistant")) is None
    assert parse_total(logged("[phone] voice latency total 900 ms (phone 09.15.02.000)", level=logging.WARNING)) \
        is None
