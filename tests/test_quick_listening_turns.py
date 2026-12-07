"""Quick listening (#1980) through the real listen feed: a noisy room ends on stable words within 1.2 s, a pause to
think never cuts the user off, noise-only partials never end a turn, and only normal listen turns run partials."""

import asyncio
import logging
import random

import pytest

from arvex.assistant_parts import partials as partials_module
from arvex.stt import Transcript

from .quick_listening_fakes import ScriptedPartials, Turn, make_assistant, noise_frame, quiet_frame, speech_frame

SENTENCE = "what is on my calendar tomorrow morning please".split()


async def test_in_a_noisy_room_the_turn_ends_once_the_words_stop():
    transcriber = ScriptedPartials()
    assistant = make_assistant(transcriber)
    turn = Turn(assistant)
    await turn.frames(lambda k: quiet_frame(), 0.3)
    last_word = await turn.say(transcriber, SENTENCE)
    await turn.frames(lambda k: noise_frame(), 5.0)  # the fan never lets the pause rule end it

    assert turn.future.done() and turn.ended_at is not None
    assert 0.0 < turn.ended_at - last_word <= 1.2 + 1e-6
    assert assistant._listen_segmenter.last_end == "stable"
    assert turn.future.result().size >= len(SENTENCE) * 0.3 * 16000  # the whole sentence is in the segment


async def test_without_quick_listening_the_same_room_waits_for_the_cap():
    transcriber = ScriptedPartials()
    assistant = make_assistant(transcriber)
    assistant.quick_listening.switch(False)
    turn = Turn(assistant)
    await turn.frames(lambda k: quiet_frame(), 0.3)
    await turn.say(transcriber, SENTENCE)
    await turn.frames(lambda k: noise_frame(), 5.0)
    assert not turn.future.done() and transcriber.partial_calls == 0


@pytest.mark.parametrize("n", range(20))
async def test_twenty_sentences_with_a_pause_to_think_are_never_cut_off(n):
    rng = random.Random(n)
    words = [rng.choice(["remind", "me", "to", "call", "the", "bank", "at", "four", "and", "then", "email", "sam"])
             for _ in range(rng.randint(5, 9))]
    pause_after = rng.randint(1, len(words) - 2)
    transcriber = ScriptedPartials()
    assistant = make_assistant(transcriber)
    turn = Turn(assistant)
    await turn.frames(lambda k: quiet_frame(), rng.choice([0.03, 0.12, 0.21, 0.3]))  # a different partial phase
    last_word = await turn.say(transcriber, words, word_seconds=rng.choice([0.24, 0.3, 0.36]),
                               pause_after=pause_after, pause_seconds=0.3 + 0.3 * n / 19)  # 0.3 s to 0.6 s
    assert not turn.future.done(), "cut off mid-sentence"
    await turn.frames(lambda k: noise_frame(), 3.0)
    assert turn.ended_at is not None and 0.0 < turn.ended_at - last_word <= 1.2 + 1e-6


@pytest.mark.parametrize("partial", [Transcript("", 0.0), Transcript("Thank you.", 0.2),
                                     Transcript("", None)], ids=["empty or prompt only", "unsure", "unscored empty"])
async def test_noise_only_partials_never_end_the_turn(partial):
    transcriber = ScriptedPartials()

    async def same(audio):
        transcriber.partial_calls += 1
        return partial

    transcriber.transcribe_partial = same
    assistant = make_assistant(transcriber)
    turn = Turn(assistant)
    await turn.frames(lambda k: quiet_frame(), 0.3)
    await turn.frames(speech_frame, 1.0)
    await turn.frames(lambda k: noise_frame(), 5.0)
    assert transcriber.partial_calls >= 10 and not turn.future.done()


@pytest.mark.parametrize("words", [["open", "my", "mail"], SENTENCE])
async def test_a_quiet_room_still_ends_on_the_pause_exactly_as_without_it(words):
    ends = []
    for quick in (True, False):
        transcriber = ScriptedPartials()
        assistant = make_assistant(transcriber)
        assistant.quick_listening.switch(quick)
        turn = Turn(assistant)
        await turn.frames(lambda k: quiet_frame(), 0.3)
        last_word = await turn.say(transcriber, words)
        await turn.frames(lambda k: quiet_frame(), 1.5)
        assert assistant._listen_segmenter.last_end == "pause"
        ends.append((turn.ended_at - last_word, turn.future.result().size))
        if quick:  # partials ran while talking, but none once the room had been quiet for 0.3 s
            assert transcriber.partial_calls >= 1
            assert all(at <= turn.ended_at - 0.3 + 1e-6 for at in transcriber.times)
    assert ends[0] == ends[1]


async def test_confirmations_and_capture_never_run_partials():
    transcriber = ScriptedPartials()
    assistant = make_assistant(transcriber)
    turn = Turn(assistant, quick=False)  # a yes/no confirmation or capture: `_hear` didn't start this listen
    await turn.frames(speech_frame, 0.6)
    await turn.frames(lambda k: noise_frame(), 3.0)
    assert transcriber.partial_calls == 0 and not turn.future.done()


async def test_a_late_partial_from_an_earlier_pass_never_ends_the_next_one():
    transcriber = ScriptedPartials()
    release = asyncio.Event()
    calls = []

    async def held(audio):  # the first partial settles the words, the second waits until the loop moved on
        calls.append(1)
        if len(calls) >= 3:
            await release.wait()
        return Transcript("open my mail", 0.9)

    transcriber.transcribe_partial = held
    assistant = make_assistant(transcriber)
    first = Turn(assistant)
    for k in range(80):
        await assistant._feed_listen(noise_frame() if k else speech_frame(0))
        if len(calls) >= 3:
            break
        task = assistant._partial_task
        if task is not None:
            await asyncio.wait({task})
    stale = assistant._partial_task
    first.future.cancel()  # own voice: _hear drops this pass and listens again
    second = Turn(assistant)
    await second.frames(speech_frame, 0.6)
    release.set()
    await asyncio.wait({stale})
    assert not second.future.done() and assistant._listen_segmenter.in_speech


async def test_slow_partials_stop_for_the_rest_of_the_turn(monkeypatch, caplog):
    monkeypatch.setattr(partials_module, "SLOW_PARTIAL_SECONDS", 0.01)
    caplog.set_level(logging.INFO, logger="arvex")
    transcriber = ScriptedPartials()

    async def slow(audio):
        transcriber.partial_calls += 1
        await asyncio.sleep(0.02)
        return Transcript(f"word {transcriber.partial_calls}", 0.9)

    transcriber.transcribe_partial = slow
    assistant = make_assistant(transcriber)
    turn = Turn(assistant)
    await turn.frames(speech_frame, 6.0)
    assert transcriber.partial_calls == 2 and assistant._quick.stopped
    assert "slow" in caplog.text and "word" not in caplog.text


async def test_a_failing_partial_stops_partials_and_leaves_the_turn_to_the_pause_rule(caplog):
    transcriber = ScriptedPartials()

    async def broken(audio):
        transcriber.partial_calls += 1
        raise RuntimeError("cuBLAS failed")

    transcriber.transcribe_partial = broken
    assistant = make_assistant(transcriber)
    turn = Turn(assistant)
    await turn.frames(speech_frame, 2.0)
    await turn.frames(lambda k: quiet_frame(), 1.0)
    assert transcriber.partial_calls == 1 and assistant._listen_segmenter.last_end == "pause"
    assert "partial failed (RuntimeError)" in caplog.text
