"""'Did you mean ...?' when speech to text isn't sure what it heard (#680). Fakes only."""

import logging
import types

import numpy as np
import pytest

from arvex.assistant import Assistant, Event
from arvex.heard import (
    ASK_AGAIN,
    CANCELLED,
    I_HEARD,
    LEFT_ALONE,
    NOT_CAUGHT,
    READBACK,
    SAY_AGAIN,
    CheckSetting,
    Verdict,
    judge,
    looks_like_question,
    read_answer,
)
from arvex.skills import Skill, SkillContext
from arvex.skills.heard_check import (
    SAID_ALREADY_OFF,
    SAID_ENV_OFF,
    SAID_LEAST,
    SAID_LESS,
    SAID_MORE,
    SAID_MORE_WHILE_OFF,
    SAID_MOST,
    SAID_OFF,
    SAID_ON,
    HeardCheckSkill,
    heard_check_command,
)
from arvex.stt import Transcript, WhisperTranscriber, _confidence
from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy

from .fakes import FakeBrain, FakeMic, FakeSynth, RecordingHub
from .test_assistant import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)
from .test_stt import install_fake_whisper
from .test_tool_policy import Risky, recorder, with_policy
from .test_tools import collect

# --- speech to text confidence -------------------------------------------------------------


def seg(logprob, quiet=0.0, start=0.0, end=1.0):
    return types.SimpleNamespace(text="x", avg_logprob=logprob, no_speech_prob=quiet, start=start, end=end)


def test_confidence_from_logprob_and_no_speech():
    assert _confidence([seg(0.0)]) == pytest.approx(1.0)
    assert _confidence([seg(-0.2)]) == pytest.approx(0.82, abs=0.01)
    assert _confidence([seg(-1.5)]) < 0.25
    assert _confidence([seg(-0.2, quiet=0.9)]) < 0.1  # probably not speech at all
    assert _confidence([]) == 0.0


def test_confidence_is_weighted_by_segment_length():
    long_sure, short_unsure = seg(0.0, start=0.0, end=9.0), seg(-3.0, start=9.0, end=10.0)
    assert _confidence([long_sure, short_unsure]) > 0.9


async def test_transcribe_scored_returns_text_and_confidence_and_transcribe_still_a_string(monkeypatch):
    install_fake_whisper(monkeypatch)
    stt = WhisperTranscriber("base.en", "auto", "int8")
    scored = await stt.transcribe_scored(np.zeros(16000, np.float32))
    assert scored == Transcript("Hello there.", 1.0)  # the shared fake's segments carry no scores
    assert await stt.transcribe(np.zeros(16000, np.float32)) == "Hello there."
    assert await stt.transcribe_scored(np.zeros(0, np.float32)) == Transcript("", 0.0)


# --- judging and reading answers -----------------------------------------------------------


def setting(**kw):
    return CheckSetting(None, **kw)


@pytest.mark.parametrize("text, confidence, expected", [
    ("Send a message to Mum", 0.95, Verdict.ACT),
    ("Send a message to Mum", 0.30, Verdict.ASK),
    ("Send a message to Mum", None, Verdict.ACT),  # typed, or a transcriber that doesn't score
    ("What's the weather in Colombo?", 0.30, Verdict.QUESTION),
    ("Can you send Mum a message?", 0.30, Verdict.ASK),  # a question that asks for an action
    ("Open Spotify", 0.35, Verdict.ACT),  # exactly at the threshold is sure enough
])
def test_judge(text, confidence, expected):
    assert judge(text, confidence, setting()) is expected


def test_judge_never_asks_when_off_or_unset():
    assert judge("send it", 0.1, None) is Verdict.ACT
    off = setting()
    off.set_on(False)
    assert judge("send it", 0.1, off) is Verdict.ACT
    assert judge("send it", 0.1, setting(env_off=True)) is Verdict.ACT


@pytest.mark.parametrize("text", ["what time is it", "Who wrote Dune?", "is it raining", "How do I get there"])
def test_plain_questions(text):
    assert looks_like_question(text)


@pytest.mark.parametrize("text", ["delete the file", "do send it", "what should I type", "", "tell me a joke"])
def test_not_plain_questions(text):
    assert not looks_like_question(text)


@pytest.mark.parametrize("text", ["yes", "Yeah.", "correct", "Do it!", "Yes please", "that's right", "Arvex, yes"])
def test_yes(text):
    assert read_answer(text) == ("yes", "")


@pytest.mark.parametrize("text", ["no", "No.", "cancel", "never mind", "Nope", "no, don't", "no thanks"])
def test_no(text):
    assert read_answer(text) == ("no", "")


@pytest.mark.parametrize("text, rest", [
    ("No, I said open Spotify", "open Spotify"),
    ("I said open Spotify.", "open Spotify."),
    ("I meant Mum", "Mum"),
    ("no, send it to Dad", "send it to Dad"),
    ("What time is it?", "What time is it?"),
    ("yes, and email Mum too", "yes, and email Mum too"),  # more than a yes: a new request, not a yes
])
def test_new_request(text, rest):
    assert read_answer(text) == ("new", rest)


def test_setting_steps_clamps_and_survives_a_restart(tmp_path):
    path = tmp_path / "heard_check.json"
    s = CheckSetting(path)
    assert s.min_confidence == 0.35
    assert s.more() == 0.4 and s.less() == 0.35
    for _ in range(10):
        s.more()
    assert s.min_confidence == 0.8 and s.more() is None
    for _ in range(20):
        s.less()
    assert s.min_confidence == 0.2 and s.less() is None
    s.set_on(False)
    again = CheckSetting(path)
    assert (again.min_confidence, again.on) == (0.2, False)


def test_a_broken_saved_file_falls_back(tmp_path):
    path = tmp_path / "heard_check.json"
    path.write_text("{nope", encoding="utf-8")
    assert CheckSetting(path).min_confidence == 0.35
    path.write_text('{"min_confidence": 7, "on": "x"}', encoding="utf-8")
    again = CheckSetting(path)
    assert again.min_confidence == 0.8 and again.on  # clamped; a wrong type is ignored


# --- the turn loop -------------------------------------------------------------------------


class SendSkill(Skill):
    """Stands in for message_me, keyboard, files and the other local commands that change something."""

    name = "send_stub"

    def __init__(self):
        self.runs = []

    def match(self, text):
        return text if text.lower().startswith(("send", "open", "what", "movie time")) else None  # a routine

    async def run(self, ctx, request):
        self.runs.append(request)
        return "Done."


class SafeOnlyBrain(FakeBrain):
    async def reply(self, text, safe_only=False):
        self.safe_only = safe_only
        async for piece in super().reply(text):
            yield piece


def build(running, answers=(), brain=None):  # noqa: F811
    """An assistant whose later listens (the answers to "Did you mean?") are scripted: (text, confidence)."""
    hub = RecordingHub()
    check = HeardCheckSkill()
    ctx = SkillContext(hub=hub)
    check.setup(ctx)
    send = SendSkill()
    brain = brain or SafeOnlyBrain("It is half past nine.")
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0.1, skills=[check, send],
                                  skill_context=ctx))
    script = list(answers)
    asked = []

    async def listen(timeout, follow_up=False, barge_in=False):
        asked.append(timeout)
        text, confidence = script.pop(0) if script else ("", None)
        assistant._heard_confidence = confidence
        return text

    assistant._listen = listen
    return hub, assistant, send, brain, asked, check


def said(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


async def say_low(hub, assistant, text, confidence):
    await wait_for(lambda: hub.states()[:1] == ["idle"])
    assistant.events.put_nowait(Event("wake", text, confidence))


async def settled(hub, replies):
    await wait_for(lambda: len(said(hub)) >= replies and hub.states()[-1] == "idle")


async def test_high_confidence_runs_with_no_readback(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    await say_low(hub, assistant, "send a message to Mum", 0.95)
    await settled(hub, 1)
    assert send.runs == ["send a message to Mum"] and said(hub) == ["Done."] and asked == []


async def test_low_confidence_asks_and_a_yes_runs_it_exactly_once(running):  # noqa: F811
    hub, assistant, send, *_ = build(running, [("Yeah.", 0.9)])
    await say_low(hub, assistant, "send a message to Mum", 0.31)
    await settled(hub, 2)
    assert said(hub) == [READBACK.format(text="send a message to Mum"), "Done."]
    assert send.runs == ["send a message to Mum"]


async def test_no_and_silence_run_nothing(running):  # noqa: F811
    for answers, line in ((([("No.", 0.9)]), CANCELLED), ([], LEFT_ALONE)):
        hub, assistant, send, brain, *_ = build(running, answers)
        await say_low(hub, assistant, "send a message to Mum", 0.31)
        await settled(hub, 2)
        assert said(hub)[1] == line
        assert send.runs == [] and brain.prompts == []


async def test_a_correction_runs_instead_of_the_original(running):  # noqa: F811
    hub, assistant, send, *_ = build(running, [("No, I said open Spotify", 0.9)])
    await say_low(hub, assistant, "open spot a fly", 0.28)
    await settled(hub, 2)
    assert send.runs == ["open Spotify"]


async def test_a_correction_goes_through_the_check_again(running):  # noqa: F811
    hub, assistant, send, _, _, _ = build(running, [("I said open Spotify", 0.2), ("yes", 0.9)])
    await say_low(hub, assistant, "open spot a fly", 0.28)
    await settled(hub, 3)
    assert said(hub)[:2] == [READBACK.format(text="open spot a fly"), READBACK.format(text="open Spotify")]
    assert send.runs == ["open Spotify"]


async def test_an_unclear_answer_is_asked_once_more_then_counts_as_no(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running, [("yes", 0.1), ("yes", 0.1), ("yes", 0.9)])
    await say_low(hub, assistant, "send a message to Mum", 0.31)
    await settled(hub, 3)
    assert said(hub) == [READBACK.format(text="send a message to Mum"), ASK_AGAIN, LEFT_ALONE]
    assert send.runs == [] and len(asked) == 2  # no third question, and the late "yes" is never heard


async def test_an_unclear_answer_then_a_clear_yes_runs_it(running):  # noqa: F811
    hub, assistant, send, *_ = build(running, [("yes", 0.1), ("yes", 0.9)])
    await say_low(hub, assistant, "send a message to Mum", 0.31)
    await settled(hub, 3)
    assert send.runs == ["send a message to Mum"]


async def test_a_low_confidence_question_is_answered_with_what_was_heard(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    await say_low(hub, assistant, "What time is it?", 0.30)
    await settled(hub, 1)
    assert said(hub)[0].startswith(I_HEARD.format(text="What time is it"))
    assert brain.prompts == ["What time is it?"] and brain.safe_only is True
    assert asked == [] and send.runs == []


async def test_a_sure_question_does_not_limit_tools(running):  # noqa: F811
    hub, assistant, send, brain, *_ = build(running)
    await say_low(hub, assistant, "Tell me about Rome", 0.9)
    await settled(hub, 1)
    assert brain.safe_only is False and not said(hub)[0].startswith("I heard")


async def test_a_low_confidence_question_skips_local_commands(running):  # noqa: F811
    hub, assistant, send, brain, *_ = build(running)
    await say_low(hub, assistant, "What is the time", 0.3)  # the stub skill would take this as a command
    await settled(hub, 1)
    assert send.runs == [] and brain.prompts == ["What is the time"]


async def test_stop_is_never_checked(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    await say_low(hub, assistant, "stop", 0.1)
    await settled(hub, 1)
    assert asked == [] and READBACK.format(text="stop") not in said(hub)


async def test_typed_text_and_unscored_speech_are_never_checked(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    await wait_for(lambda: hub.states()[:1] == ["idle"])
    assistant.ask("send a message to Mum")
    await settled(hub, 1)
    assert send.runs == ["send a message to Mum"] and asked == []


async def test_hotkey_speech_with_a_scored_transcriber_is_checked(running, monkeypatch):  # noqa: F811
    import arvex.assistant as module

    monkeypatch.setattr(module, "UNMUTE_GUARD_SECONDS", 0.0)  # the fake mic's frames all arrive at once
    class Scored:
        def __init__(self, results):
            self.results = list(results)

        async def transcribe_scored(self, audio, hint=""):
            return Transcript(*self.results.pop(0))

    hub, mic = RecordingHub(), FakeMic()
    check = HeardCheckSkill()
    ctx = SkillContext(hub=hub)
    check.setup(ctx)
    send = SendSkill()
    stt = Scored([("send a message to Mum", 0.3), ("no", 0.9)])
    assistant = running(Assistant(hub, SafeOnlyBrain(), FakeSynth(), stt, mic, segmenter_config=FAST_VAD,
                                  follow_up_seconds=2, skills=[check, send], skill_context=ctx))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.trigger()
    await wait_for(lambda: hub.state == "listening")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: said(hub) == [READBACK.format(text="send a message to Mum")])
    await wait_for(lambda: hub.state == "listening" and hub.sent[-1].get("detail") == "follow-up")
    mic.say(0.6, silence_after=0.6)
    await wait_for(lambda: said(hub)[-1:] == [CANCELLED])
    assert send.runs == []


async def test_the_log_has_the_confidence_and_decision_but_never_the_words(running, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    hub, assistant, send, *_ = build(running, [("Yeah.", 0.9)])
    await say_low(hub, assistant, "send the secret plan to Mum", 0.31)
    await settled(hub, 2)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Heard check")]
    assert lines == ["Heard check: confidence 0.31, asked", "Heard check: yes"]
    assert "secret" not in caplog.text


# --- limiting tools to SAFE ----------------------------------------------------------------


@pytest.mark.parametrize("tier", [Tier.CONFIRM, Tier.STRONG])
async def test_safe_only_refuses_a_confirm_tool_without_asking(tier):
    tool = Risky(tier)
    asked, confirm = recorder(True)  # even a "yes" from the confirmer must not matter
    _, brain = with_policy(tool, confirm=confirm)
    client = brain.client
    parts = [p async for p in brain.reply("Hi", safe_only=True)]
    assert tool.calls == [] and asked == [] and parts
    assert "not allowed" in client.requests[1]["messages"][-1]["content"][0]["content"]


async def test_safe_only_still_runs_safe_tools_and_the_normal_path_is_unchanged():
    safe = Risky(Tier.SAFE)
    _, brain = with_policy(safe)
    await collect(brain)
    assert safe.calls == [{"word": "x"}]
    confirm_tool = Risky(Tier.CONFIRM)
    asked, confirm = recorder(True)
    await collect(with_policy(confirm_tool, confirm=confirm)[1])
    assert confirm_tool.calls == [{"word": "x"}] and asked  # without the flag: today's behaviour
    again = Risky(Tier.SAFE)
    _, brain = with_policy(again)
    _ = [p async for p in brain.reply("Hi", safe_only=True)]
    assert again.calls == [{"word": "x"}]


async def test_safe_only_denies_a_safe_tool_that_outside_text_made_confirm():
    policy = ToolPolicy()
    tool = Risky(Tier.SAFE)
    asked, confirm = recorder(True)
    verdict = await policy.check(tool, {}, confirm, tainted=True, safe_only=True)
    assert not verdict.allowed and asked == []


# --- voice commands ------------------------------------------------------------------------


@pytest.mark.parametrize("text, request_", [
    ("check with me more often", "more"), ("Arvex, ask me more often.", "more"),
    ("double check with me more often", "more"), ("be more careful with what I say", "more"),
    ("check with me less often", "less"), ("don't check with me so much", "less"),
    ("stop asking so often", "less"),
    ("stop checking what I said", "off"), ("Stop checking what I say.", "off"),
    ("turn off the did you mean check", "off"),
    ("start checking again", "on"), ("start checking what I say again", "on"),
    ("turn the did you mean check back on", "on"),
])
def test_check_phrases(text, request_):
    assert heard_check_command(text) == request_


@pytest.mark.parametrize("text", [
    "how often do you check with me?", "are you checking what I say?", "check my email", "check the weather",
    "check with Mum if she's free", "did you check that?", "stop", "ask me later",
    "can you check what I said earlier?", "",
])
def test_not_check_phrases(text):
    assert heard_check_command(text) is None


async def test_the_voice_commands_change_and_save_the_setting(tmp_path):
    skill = HeardCheckSkill()
    skill.setup(SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "arvex.db")))
    ctx = SkillContext()
    assert await skill.run(ctx, "more") == SAID_MORE and skill.setting.min_confidence == 0.4
    assert await skill.run(ctx, "less") == SAID_LESS and skill.setting.min_confidence == 0.35
    assert await skill.run(ctx, "off") == SAID_OFF
    assert await skill.run(ctx, "off") == SAID_ALREADY_OFF
    assert await skill.run(ctx, "more") == SAID_MORE_WHILE_OFF and skill.setting.min_confidence == 0.35
    assert CheckSetting(tmp_path / "heard_check.json").on is False
    assert await skill.run(ctx, "on") == SAID_ON
    skill.setting.min_confidence = 0.8
    assert await skill.run(ctx, "more") == SAID_MOST
    skill.setting.min_confidence = 0.2
    assert await skill.run(ctx, "less") == SAID_LEAST


async def test_env_zero_is_a_hard_off_that_the_saved_file_cannot_undo(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_STT_MIN_CONFIDENCE", "0")
    skill = HeardCheckSkill()
    skill.setup(SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert not skill.setting.active and judge("send it", 0.01, skill.setting) is Verdict.ACT
    assert await skill.run(SkillContext(), "on") == SAID_ENV_OFF
    assert not skill.setting.active


async def test_the_env_threshold_is_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_STT_MIN_CONFIDENCE", "0.6")
    skill = HeardCheckSkill()
    skill.setup(SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.setting.min_confidence == 0.6


async def test_the_assistant_finds_the_setting_from_the_skill(running):  # noqa: F811
    _, assistant, *_, check = build(running)
    assert assistant.heard_check is check.setting
    assert Assistant(RecordingHub(), FakeBrain(), FakeSynth()).heard_check is None


@pytest.mark.parametrize("text", ["no" + " " * 50_000 + "!", "i said" + " " * 50_000], ids=["no", "i-said"])
def test_corrections_on_long_punctuation_runs_are_fast(text):
    import time

    from arvex.heard import _NO_THEN, _SAID

    began = time.perf_counter()
    assert _SAID.match(text) is None and _NO_THEN.match(text) is None  # nothing after the run: no correction
    read_answer(text)
    assert time.perf_counter() - began < 1  # CodeQL polynomial-redos #24 #25: used to backtrack quadratically


# ---------------------------------------------------------------- #919 / #916: fewer read-backs, no junk


@pytest.mark.parametrize("text", ["aye, aye, aye", "Thank you.", "you", "um uh", "...", "the the the",
                                  "Thanks for watching!"])
def test_noise_is_junk(text):
    from arvex.heard import is_junk

    assert is_junk(text)
    assert judge(text, 0.2, setting()) is Verdict.UNCLEAR


@pytest.mark.parametrize("text", ["guest mode off", "send a message to Mum", "tell me a joke", "yes yes I did"])
def test_real_requests_are_not_junk(text):
    from arvex.heard import is_junk

    assert not is_junk(text)


def test_plain_chat_is_answered_not_read_back():
    assert judge("tell me a joke about cats", 0.25, setting()) is Verdict.QUESTION
    assert judge("pair my phone", 0.25, setting()) is Verdict.ASK
    assert judge("turn guest mode off", 0.25, setting()) is Verdict.ASK


def test_a_yes_needs_only_the_lowest_bar():
    from arvex.heard import clear_yes

    assert clear_yes(0.2, setting()) and not clear_yes(0.15, setting())
    assert clear_yes(None, setting()) and clear_yes(0.0, None)
    stricter = setting()
    stricter.more()  # "check with me more often" raises the yes bar too
    assert not clear_yes(0.2, stricter) and clear_yes(0.25, stricter)


async def test_noise_says_it_wasnt_caught_and_runs_nothing(running):  # noqa: F811
    from arvex.heard import NOT_CAUGHT

    hub, assistant, send, brain, asked, _ = build(running)
    await say_low(hub, assistant, "aye, aye, aye", 0.2)
    await settled(hub, 1)
    assert said(hub) == [NOT_CAUGHT] and send.runs == [] and asked == []


async def test_low_confidence_words_a_skill_would_run_are_still_read_back(running):  # noqa: F811
    hub, assistant, send, *_ = build(running, [("yes", 0.25)])
    await say_low(hub, assistant, "send a message to Mum", 0.25)
    await settled(hub, 2)
    assert said(hub) == [READBACK.format(text="send a message to Mum"), "Done."]  # a 0.25 yes counts now


async def test_plain_words_a_skill_would_run_are_read_back(running):  # noqa: F811
    hub, assistant, send, *_ = build(running, [("yes", 0.9)])
    await say_low(hub, assistant, "movie time", 0.25)  # no action word, but a routine would run
    await settled(hub, 2)
    assert said(hub) == [READBACK.format(text="movie time"), "Done."] and send.runs == ["movie time"]


async def test_misheard_take_notes_is_read_back_before_the_mic_starts(running):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running, [("no", 0.9)])
    started = []

    async def notes(*request):
        started.append(request)

    assistant._notes_request = notes
    await say_low(hub, assistant, "take notes", 0.25)
    await settled(hub, 2)
    assert said(hub)[0] == READBACK.format(text="take notes") and started == []


# --- "say it again?" after noise (#916) ------------------------------------------------------

@pytest.fixture
def mic_on(monkeypatch):
    """Someone is at the PC's mic, so ARVEX may listen once more after noise."""
    monkeypatch.setattr(Assistant, "can_listen", property(lambda self: True))


async def test_noise_then_a_clear_request_runs_it_without_the_wake_word(running, mic_on):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running, [("send a message to Mum", 0.9)])
    await say_low(hub, assistant, "aye, aye, aye", 0.29)
    await settled(hub, 2)
    assert said(hub)[:2] == [SAY_AGAIN, "Done."] and send.runs == ["send a message to Mum"]
    assert asked[0] == assistant.follow_up_seconds


async def test_noise_twice_asks_once_then_goes_idle(running, mic_on):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running, [("um", 0.2), ("send a message to Mum", 0.9)])
    await say_low(hub, assistant, "aye, aye, aye", 0.29)
    await settled(hub, 2)
    assert said(hub) == [SAY_AGAIN, NOT_CAUGHT] and send.runs == [] and brain.prompts == []
    assert len(asked) == 1  # no third listen: it never loops


async def test_noise_then_silence_or_stop_goes_idle_with_no_extra_line(running, mic_on):  # noqa: F811
    for answers in ([], [("stop", 0.9)]):
        hub, assistant, send, brain, asked, _ = build(running, answers)
        await say_low(hub, assistant, "aye, aye, aye", 0.29)
        await settled(hub, 1)
        assert said(hub) == [SAY_AGAIN] and send.runs == [] and brain.prompts == [] and len(asked) == 1


async def test_noise_then_an_unsure_action_counts_toward_the_prompt_limit(running, mic_on):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(
        running, [("send a message to Mum", 0.25), ("yes", 0.1), ("yes", 0.9)])
    await say_low(hub, assistant, "aye, aye, aye", 0.29)
    await settled(hub, 3)
    # One "say it again?" and one read-back use up MAX_PROMPTS, so the unclear yes counts as no.
    assert said(hub) == [SAY_AGAIN, READBACK.format(text="send a message to Mum"), LEFT_ALONE]
    assert send.runs == []


async def test_noise_is_not_asked_again_when_the_check_is_off(running, mic_on):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    assistant.heard_check.set_on(False)
    await say_low(hub, assistant, "aye, aye, aye", 0.29)
    await settled(hub, 1)
    assert brain.prompts == ["aye, aye, aye"] and SAY_AGAIN not in said(hub)


async def test_an_api_ask_turn_is_never_asked_again(running, mic_on):  # noqa: F811
    hub, assistant, send, brain, asked, _ = build(running)
    await wait_for(lambda: hub.states()[:1] == ["idle"])
    assistant.events.put_nowait(Event("ask", "aye, aye, aye", 0.29, turn="t1"))
    await settled(hub, 1)
    assert said(hub) == [NOT_CAUGHT] and asked == []
