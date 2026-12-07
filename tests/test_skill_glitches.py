"""'Any glitches today?' (#921): read from a temporary glitch list, no Claude, no network."""

from datetime import datetime, timedelta, timezone

import pytest

from arvex import glitches
from arvex.glitches import Glitch, GlitchLog, Watcher
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.glitches import GlitchesSkill, answer, name

TZ = timezone(timedelta(hours=11))
NOW = datetime(2026, 11, 6, 16, 30, 0, tzinfo=TZ)


def g(hh_mm: str, kind: str, **detail) -> Glitch:
    return Glitch(f"2026-11-06T{hh_mm}:00+11:00", kind, detail)


@pytest.mark.parametrize("text", [
    "any glitches today", "Any glitches?", "ARVEX, were there any glitches today?", "have you had any glitches today",
    "how many glitches today", "what glitches did you have today", "glitch report", "any bugs today?",
    "did you have any bugs today", "did anything go wrong today?", "did anything break today", "any errors today",
])
def test_it_answers(text):
    assert GlitchesSkill().match(text) == "today"


@pytest.mark.parametrize("text", [
    "any new bugs today", "how many bugs are open", "any bug tickets", "what went wrong?", "why did that fail?",
    "did anything go wrong with the upload today", "what's a glitch", "fix the glitch", "play Glitch",
    "any glitches yesterday", "any bugs",
])
def test_it_leaves_other_questions_alone(text):
    assert GlitchesSkill().match(text) is None


def test_no_other_skill_takes_the_question_first():
    found = find_skill(load_skills(SkillContext()), "any bugs today?")
    assert found is not None and found[0].name == "glitches"


def test_none_today():
    assert answer([], NOW) == "No glitches today."


def test_one_and_two():
    assert answer([g("13:40", "slow_turn", slow="voice", voice_s=9.2, text_s=0.8)], NOW) == (
        "One today: a slow reply, 9 seconds to my first word, at 1:40.")
    assert answer([g("14:02", "no_reply", after="barge_in"), g("11:15", "phone_dropped")], NOW) == (
        "Two today: no reply after you cut in, at 2:02, and the phone dropped, at quarter past 11.")


def test_three_or_more():
    rows = [g("14:02", "no_reply", after="barge_in"), g("11:15", "phone_dropped"), g("09:00", "face_closed")]
    assert answer(rows, NOW) == ("Three today. The latest: no reply after you cut in, at 2:02, and before that the "
                                 "phone dropped, at quarter past 11. The rest are on the bugs page.")


def test_all_one_kind():
    rows = [g(t, "slow_turn", slow="voice", voice_s=9) for t in ("16:10", "15:00", "12:00", "10:00")]
    assert answer(rows, NOW) == "Four today, all slow replies. The latest at 4:10."
    many = [g(f"10:{m:02d}", "warning", logger="arvex.tts") for m in range(21)][::-1]
    assert answer(many, NOW).startswith("21 today, all warnings.")


def test_just_now_and_areas_never_the_log_text():
    recent = Glitch((NOW - timedelta(minutes=1)).isoformat(), "warning",
                    {"logger": "arvex.tts", "message": "Edge voice failed (%s)"})
    said = answer([recent], NOW)
    assert said == "One today: a warning in my voice, just now." and "Edge" not in said
    assert name(g("10:00", "error", logger="arvex.skills.message_me")) == "an error in the message me skill"
    assert name(g("10:00", "warning", logger="aiohttp.server")) == "a warning"
    assert name(g("10:00", "no_reply", after="thinking")) == "no reply to a question"
    assert name(g("10:00", "slow_turn", slow="text", text_s=3.4)) == "slow speech to text, 3 seconds"


def test_a_flood_and_a_failed_watcher_are_said():
    rows = [g("15:00", glitches.FLOOD, limit=300), g("14:59", "warning"), g("14:58", "phone_dropped")]
    assert answer(rows, NOW) == ("Over 300 today, so I stopped writing them down. The latest: a warning, at 2:59, "
                                 "and before that the phone dropped, at 2:58.")
    assert answer([], NOW, failed_at=NOW.replace(hour=12, minute=0)) == (
        "No glitches today. I stopped watching at noon, so the list may be short.")
    assert answer([], NOW, failed_at=NOW - timedelta(days=1)) == "No glitches today."


async def test_run_reads_the_file_and_says_when_off_or_unreadable(tmp_path, monkeypatch):
    skill = GlitchesSkill(clock=lambda: NOW)
    assert await skill.run(SkillContext(), "today") == "I'm not watching for glitches at the moment."
    watcher = Watcher(GlitchLog(tmp_path / "g.jsonl"))
    monkeypatch.setattr(glitches, "_current", watcher)
    assert await skill.run(SkillContext(), "today") == "No glitches today."
    watcher.log.append(g("16:29", "phone_dropped"))
    watcher.log.append(Glitch("2026-11-05T16:29:00+11:00", "warning", {}))  # yesterday: not said
    assert await skill.run(SkillContext(), "today") == "One today: the phone dropped, just now."
    (tmp_path / "dir").mkdir()
    watcher.log = GlitchLog(tmp_path / "dir")
    assert await skill.run(SkillContext(), "today") == "I couldn't read my glitch list."
