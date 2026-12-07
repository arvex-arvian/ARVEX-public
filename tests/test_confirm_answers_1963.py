"""One shared yes/no for every spoken confirm, and one re-ask (#1963).

Dilshan said "Yes start" to the daily-log question and heard "Very well, no log.": anything that wasn't an exact
yes counted as a no. Now clear yes and no phrases are read the same way everywhere, and an unclear answer to a
CONFIRM question gets one "Sorry, was that a yes?". STRONG and voice lock don't change. Fake voice and fake clock.
"""

from __future__ import annotations

import pytest

from arvex import daylog as dl
from arvex.confirm import (
    ANSWER_SECONDS,
    CANCELLED_NO,
    CANCELLED_STRONG,
    CANCELLED_UNCLEAR,
    CANCELLED_UNCLEAR_AGAIN,
    REASK,
    SAY_MORE,
    STILL_NOT_SURE,
    TYPED,
    Heard,
    SpokenConfirmer,
)
from arvex.memory_words import confirm_answer, is_wipe_confirm
from arvex.tools import Tier

from .test_confirm import FakeClock, FakeIO, Text, run, speech
from .test_skill_daily_log import memory, meta, office  # noqa: F401  (fixtures)

YES = ["yes", "yes start", "Yes, start.", "yes please", "yes do it", "yeah", "yep", "sure", "do it", "go ahead",
       "ok yes", "Okay, yes please."]
NO = ["no", "don't", "cancel", "stop", "not now", "No, not now.", "don't do it"]
UNCLEAR = ["hmm", "what", "maybe", "start", "yes no", "ok no", "no wait", "uh", "", "*cough*", "yes start the music",
           "yes but not that"]


@pytest.mark.parametrize("text", YES)
def test_the_yes_list(text):
    assert confirm_answer(text) == "yes"


@pytest.mark.parametrize("text", NO)
def test_the_no_list(text):
    assert confirm_answer(text) == "no"


@pytest.mark.parametrize("text", UNCLEAR)
def test_noise_a_lone_word_or_a_mix_is_never_a_yes(text):
    assert confirm_answer(text) == "unclear"


@pytest.mark.parametrize("text", YES)
async def test_each_yes_runs_a_confirm_question(text):
    ok, io = await run(Tier.CONFIRM, speech(text))
    assert ok and REASK not in io.lines


@pytest.mark.parametrize("text", NO)
async def test_each_no_cancels_with_no_re_ask(text):
    ok, io = await run(Tier.CONFIRM, speech(text), speech("yes"))
    assert not ok and io.lines[-1] in CANCELLED_NO and len(io.hears) == 1


async def test_an_unclear_answer_is_asked_once_more_and_a_yes_then_runs_it():
    clock = FakeClock()
    io = FakeIO(clock, answers=[speech("hmm"), speech("go ahead")])
    events: list[dict] = []
    ok = await SpokenConfirmer(io, clock, on_event=events.append)(Text(), {}, Tier.CONFIRM)
    assert ok and io.lines[1:] == [REASK]
    assert io.hears == [ANSWER_SECONDS, ANSWER_SECONDS]  # a fresh answer window after the re-ask
    first, again, done = events
    assert again == first and first["type"] == "confirm" and first["seconds"] == ANSWER_SECONDS  # same id: a refresh
    assert done == {"type": "confirm_done", "id": first["id"], "result": "approved"}


async def test_unclear_twice_cancels_and_says_so():
    ok, io = await run(Tier.CONFIRM, speech("maybe"), speech("what?"), speech("yes"))
    assert not ok and io.lines[1:] == [REASK, io.lines[-1]] and io.lines[-1] in CANCELLED_UNCLEAR_AGAIN
    assert len(io.hears) == 2


async def test_a_no_after_the_re_ask_cancels():
    ok, io = await run(Tier.CONFIRM, speech("uh"), speech("not now"))
    assert not ok and io.lines[-1] in CANCELLED_NO


async def test_strong_is_unchanged_no_re_ask_and_only_the_full_phrase():
    assert not is_wipe_confirm("yes start") and is_wipe_confirm("yes, do it")
    ok, io = await run(Tier.STRONG, speech("hmm"), speech("yes, do it"))
    assert not ok and io.lines[-1] in CANCELLED_UNCLEAR and len(io.hears) == 1
    ok, io = await run(Tier.STRONG, speech("yes start"))
    assert not ok and io.lines[-1] in CANCELLED_STRONG


async def test_typed_text_is_still_cancelled_at_once():
    ok, io = await run(Tier.CONFIRM, Heard(TYPED, "hmm"), speech("yes"))
    assert not ok and io.lines[-1] in CANCELLED_UNCLEAR and REASK not in io.lines


async def test_the_re_ask_and_the_voice_lock_request_each_happen_once():
    clock = FakeClock()
    io = FakeIO(clock, answers=[speech("hmm"), speech("yes"), speech("yes")])  # no voiceprint: each yes is unsure
    ok = await SpokenConfirmer(io, clock, lock_on=lambda: True)(Text(), {}, Tier.CONFIRM)
    assert not ok and io.lines[1:] == [REASK, SAY_MORE, STILL_NOT_SURE]  # the lock still fails closed


# --- the daily log's own consent question (the "Yes start" -> "Very well, no log." bug) ---

@pytest.mark.parametrize("answer", ["Yes start", "yep", "ok yes"])
async def test_yes_start_turns_the_daily_log_on(office, memory, answer):  # noqa: F811
    assistant, hub, brain, skill, say = office
    assert await say("Start keeping a daily logs") == dl.SAID_DAYLOG_ASK.format(days=90)
    assert await say(answer) == dl.SAID_DAYLOG_ON
    assert await meta(memory) == "1"


async def test_only_a_clear_no_says_no_log(office, memory):  # noqa: F811
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    assert await say("not now") == dl.SAID_DAYLOG_DECLINED
    assert await meta(memory) is None


async def test_an_unclear_consent_is_asked_once_more_then_a_yes_turns_it_on(office, memory):  # noqa: F811
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    assert await say("hmm") == REASK
    assert await meta(memory) is None
    assert await say("yes please") == dl.SAID_DAYLOG_ON
    assert await meta(memory) == "1"


async def test_unclear_consent_twice_leaves_the_log_off_and_says_so(office, memory):  # noqa: F811
    assistant, hub, brain, skill, say = office
    await say("keep a daily log")
    assert await say("uh") == REASK
    assert await say("hmm, wait") == dl.SAID_DAYLOG_UNCLEAR
    assert await say("yes") == "Certainly. Here you are."  # the question is closed: a late yes is a normal turn
    assert await meta(memory) is None
    await say("keep a daily log")  # a new question gets its own re-ask
    assert await say("what") == REASK
