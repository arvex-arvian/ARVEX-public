""""How fast are you?" (#1962): the median and worst voice start of the last ten spoken turns, from fixture logs."""

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.reply_speed import SAID_NONE, ReplySpeedSkill

from .test_skill_reply_speed import TODAY, days_ago, line, write


async def ask(tmp_path, lines):
    skill = ReplySpeedSkill(log_path=write(tmp_path, lines), today=lambda: TODAY)
    return await skill.run(SkillContext(hub=None), "recent")


@pytest.mark.parametrize("text", ["How fast are you?", "Arvex, how fast are you", "how quick are you lately",
                                  "how fast have you been recently", "how fast are your replies",
                                  "what's your reply time"])
def test_no_day_named_asks_for_the_last_ten(text):
    assert ReplySpeedSkill().match(text) == "recent"


@pytest.mark.parametrize("text", ["how fast are you today", "how fast are your replies today", "how's your speed"])
def test_naming_today_keeps_the_daily_report(text):
    assert ReplySpeedSkill().match(text) == "ask"


@pytest.mark.parametrize("text", ["how fast is a cheetah", "how fast are you at maths", "how fast can you type"])
def test_other_speed_questions_are_left_alone(text):
    assert ReplySpeedSkill().match(text) is None


def test_no_other_skill_takes_the_question():
    for cls in discover("arvex.skills"):
        if cls is ReplySpeedSkill:
            continue
        try:
            other = cls()
        except TypeError:
            continue
        for text in ["how fast are you", "how quick are you lately", "how fast have you been",
                     "what's your reply time"]:
            assert other.match(text) is None, (cls.__name__, text)


async def test_the_median_and_worst_of_only_the_newest_ten(tmp_path):
    old = [line(days_ago(2), voice=9.9) for _ in range(5)]  # older than the last ten: never counted
    recent = [line(TODAY, voice=v) for v in (1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.6, 4.1)]
    said = await ask(tmp_path, old + recent)
    assert said == "Over your last ten turns I started speaking in a median of 1.9 seconds, worst 4.1."


async def test_typed_turns_are_left_out_and_a_short_log_says_how_many(tmp_path):
    lines = [line(TODAY, voice=1.5), line(TODAY, voice=8.0, typed=True), line(TODAY, voice=2.5)]
    assert await ask(tmp_path, lines) == ("Over your last two turns I started speaking in a median of 2.0 seconds, "
                                          "worst 2.5.")


async def test_one_turn_and_none(tmp_path):
    assert await ask(tmp_path, [line(TODAY, voice=1.3)]) == "On your last turn I started speaking in 1.3 seconds."
    assert await ask(tmp_path, []) == SAID_NONE


async def test_new_lines_with_claude_calls_are_read(tmp_path):
    new = line(TODAY, voice=2.0).replace(" s\n", " s, claude 0.9/1.4 s, calls 2\n")
    assert await ask(tmp_path, [new]) == "On your last turn I started speaking in 2.0 seconds."


def tagged(kind: str, text: float, reply: float, voice: float) -> str:
    """A full #1962 line: router time, turn kind and the Claude calls after the voice time."""
    calls = "0.6 s, calls 1" if kind == "chat" else "0.9/1.4 s, calls 2"
    return line(TODAY, text=text, reply=reply, voice=voice).replace(
        " s\n", f" s, router 2 ms, kind {kind}, claude {calls}\n")


async def test_chat_and_tool_turns_get_their_own_thinking_time(tmp_path):
    lines = [tagged("chat", 0.4, 1.2, 1.8), tagged("chat", 0.5, 1.5, 2.0), tagged("chat", 0.4, 2.4, 3.0),
             tagged("tools", 0.4, 2.4, 2.9), tagged("tools", 0.5, 3.5, 4.0)]
    assert await ask(tmp_path, lines) == (
        "Over your last five turns I started speaking in a median of 2.9 seconds, worst 4.0. "
        "Thinking took a median of 1.0 seconds on chat turns, worst 2.0, and 2.5 on tool turns, worst 3.0.")


async def test_only_one_kind_says_only_that_kind(tmp_path):
    said = await ask(tmp_path, [tagged("chat", 0.4, 1.2, 1.8)])
    assert said == ("On your last turn I started speaking in 1.8 seconds. "
                    "Thinking took a median of 0.8 seconds on chat turns, worst 0.8.")


async def test_old_lines_with_no_kind_count_in_the_total_only(tmp_path):
    old = [line(TODAY, text=0.4, reply=5.0, voice=6.0)] * 3  # slow, but no kind: never counted as chat
    said = await ask(tmp_path, old + [tagged("tools", 0.4, 1.4, 2.0)])
    assert said == ("Over your last four turns I started speaking in a median of 6.0 seconds, worst 6.0. "
                    "Thinking took a median of 1.0 seconds on tool turns, worst 1.0.")
    assert await ask(tmp_path, old) == ("Over your last three turns I started speaking in a median of 6.0 seconds, "
                                        "worst 6.0.")


async def test_thinking_time_is_from_the_last_ten_only_and_a_turn_with_no_reply_time_is_left_out(tmp_path):
    older = [tagged("tools", 0.4, 9.4, 9.9)]  # the eleventh newest: not in the thinking time either
    no_reply = line(TODAY, reply=None, voice=2.0).replace(" s\n", " s, kind chat, claude - s, calls 1\n")
    said = await ask(tmp_path, older + [no_reply] + [tagged("chat", 0.4, 1.4, 1.9)] * 9)
    assert said.endswith("Thinking took a median of 1.0 seconds on chat turns, worst 1.0.")
