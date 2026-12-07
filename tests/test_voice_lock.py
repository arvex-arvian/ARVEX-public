"""Voice lock (#130): scoring, the policy gate, the brain, voice commands and the assistant's wiring.

No microphone, model download or API key: a fake SpeakerVerifier returns fixed embeddings.
"""

import asyncio
import json
import os
import time

import numpy as np
import pytest

from arvex.actionlog import ActionLog
from arvex.assistant import Assistant, Event
from arvex.brain import (
    VOICE_LOCK_CANT_CHECK,
    VOICE_LOCK_CANT_CHECK_AGAIN,
    VOICE_LOCK_NO_AUDIO,
    VOICE_LOCK_NO_MATCH,
    VOICE_LOCK_NO_PRINT,
    VOICE_LOCK_RESULT,
    VOICE_LOCK_TOO_SHORT,
)
from arvex.config import parse_voice_lock
from arvex.skills import SkillContext, find_skill
from arvex.skills.voice_lock import VoiceLockSkill
from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy
from arvex.voiceid import SpeakerCheck, SpeakerResult, VoiceIdError, VoiceLockVerifier

from .fakes import FakeBrain, FakeSynth, RecordingHub, tool_round, tool_use
from .test_tools import Echo, make, results_in
from .test_voiceid import FakeVerifier, make_wav

DILSHAN = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
GUEST = np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)


def speech(seconds=2.0):
    t = np.arange(int(seconds * 16000)) / 16000
    return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


class Embedder:
    """Returns whatever voice it is told to; can crash or take its time."""

    def __init__(self, vector=DILSHAN, error=None, delay=0.0):
        self.vector, self.error, self.delay, self.calls = vector, error, delay, 0

    def embed(self, audio, sr=16000):
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return self.vector


def enrolled(tmp_path, embedder=None, **kw):
    folder = tmp_path / "dilshan"
    folder.mkdir(parents=True, exist_ok=True)
    np.save(folder / "embedding.npy", DILSHAN)
    return VoiceLockVerifier(tmp_path, embedder or Embedder(), **kw)


def result(verdict="match", trigger="wake", reason="ok", score=0.9):
    return SpeakerResult(verdict, trigger, score if verdict != "unknown" else None, reason)


# --- scoring ------------------------------------------------------------------------------------------------
async def test_dilshan_matches_and_a_guest_does_not(tmp_path):
    me = await enrolled(tmp_path, Embedder(DILSHAN)).start(speech(), "wake").result()
    guest = await enrolled(tmp_path, Embedder(GUEST)).start(speech(), "wake").result()
    assert (me.verdict, me.reason, me.score) == ("match", "ok", pytest.approx(1.0))
    assert (guest.verdict, guest.reason, guest.score) == ("no_match", "ok", pytest.approx(0.0))


async def test_threshold_decides_the_edge(tmp_path):
    close = np.array([1.0, 1.0, 0.0, 0.0], dtype=np.float32)  # cosine 0.707
    loose = await enrolled(tmp_path, Embedder(close), threshold=0.7).start(speech(), "wake").result()
    strict = await enrolled(tmp_path, Embedder(close), threshold=0.8).start(speech(), "wake").result()
    assert (loose.verdict, strict.verdict) == ("match", "no_match")


@pytest.mark.parametrize("audio, reason", [
    (np.zeros(32000, dtype=np.float32), "too_short"),  # silence
    (speech(0.5), "too_short"),  # under a second of speech
    (None, "no_audio"),
    (np.zeros(0, dtype=np.float32), "no_audio"),
])
async def test_thin_or_missing_audio_is_unknown(tmp_path, audio, reason):
    embedder = Embedder()
    got = await enrolled(tmp_path, embedder).start(audio, "wake").result()
    assert (got.verdict, got.reason, got.score) == ("unknown", reason, None)
    assert embedder.calls == 0


async def test_no_voiceprint_is_unknown(tmp_path):
    got = await VoiceLockVerifier(tmp_path, Embedder()).start(speech(), "wake").result()
    assert (got.verdict, got.reason) == ("unknown", "no_voiceprint")


async def test_a_crashing_or_missing_model_is_unknown(tmp_path):
    crashed = await enrolled(tmp_path, Embedder(error=RuntimeError("boom"))).start(speech(), "wake").result()
    missing = await enrolled(tmp_path, Embedder(error=VoiceIdError("no model"))).start(speech(), "wake").result()
    assert (crashed.verdict, crashed.reason) == ("unknown", "error")
    assert (missing.verdict, missing.reason) == ("unknown", "not_installed")


async def test_bad_embeddings_and_voiceprints_are_unknown(tmp_path):
    for vector in (np.zeros(4, np.float32), np.full(4, np.nan, np.float32), np.ones(7, np.float32)):
        got = await enrolled(tmp_path, Embedder(vector)).start(speech(), "wake").result()
        assert got.verdict == "unknown"
    np.save(tmp_path / "dilshan" / "embedding.npy", np.zeros(4, np.float32))
    got = await VoiceLockVerifier(tmp_path, Embedder()).start(speech(), "wake").result()
    assert (got.verdict, got.reason) == ("unknown", "error")


async def test_a_slow_check_times_out_as_unknown(tmp_path):
    check = enrolled(tmp_path, Embedder(delay=0.3)).start(speech(), "wake")
    got = await check.result(timeout=0.05)
    assert (got.verdict, got.reason) == ("unknown", "timeout")


async def test_a_re_enrolled_voiceprint_is_picked_up(tmp_path):
    lock = enrolled(tmp_path, Embedder(DILSHAN))
    assert (await lock.start(speech(), "wake").result()).verdict == "match"
    path = tmp_path / "dilshan" / "embedding.npy"
    before = path.stat().st_mtime_ns
    np.save(path, GUEST)
    os.utime(path, ns=(before + 10**9, before + 10**9))  # Windows can give both saves the same time (#851)
    assert (await lock.start(speech(), "wake").result()).verdict == "no_match"


async def test_warm_up_never_raises_and_loads_the_model(tmp_path):
    embedder = Embedder()
    await enrolled(tmp_path, embedder).warm_up()
    assert embedder.calls == 1
    await enrolled(tmp_path / "x", Embedder(error=RuntimeError("boom"))).warm_up()  # no voiceprint: nothing to do
    await enrolled(tmp_path, Embedder(error=RuntimeError("boom"))).warm_up()


async def test_scoring_runs_one_at_a_time(tmp_path):
    busy, overlap = 0, 0

    class Probe(Embedder):
        def embed(self, audio, sr=16000):
            nonlocal busy, overlap
            busy += 1
            overlap = max(overlap, busy)
            time.sleep(0.02)
            busy -= 1
            return DILSHAN

    lock = enrolled(tmp_path, Probe())
    checks = [lock.start(speech(), "wake") for _ in range(4)]
    assert [(await c.result(5.0)).verdict for c in checks] == ["match"] * 4
    assert overlap == 1


async def test_result_can_be_asked_twice():
    check = SpeakerCheck.done(result())
    assert await check.result() is await check.result()


def test_the_result_holds_no_audio_or_embedding():
    # speaker and role (#254) are an enrolled name and its level, never audio or an embedding
    assert set(SpeakerResult.__dataclass_fields__) == {"verdict", "trigger", "score", "reason", "speaker", "role"}


def test_config_parsing_fails_closed_on_a_typo():
    assert [parse_voice_lock(v) for v in ("", "off", " OFF ", "false", "actions", "all", "ALL", "on", "action")] == [
        "off", "off", "off", "off", "actions", "all", "all", "actions", "actions"]


# --- the gate: mode x verdict x tier ---------------------------------------------------------------------------
@pytest.mark.parametrize("tier", list(Tier))
@pytest.mark.parametrize("verdict, reason", [("match", "ok"), ("no_match", "ok"), ("unknown", "no_voiceprint")])
def test_every_mode_verdict_and_tier(tier, verdict, reason):
    spoken = result(verdict, "wake", reason)
    assert ToolPolicy(voice_lock="off").speaker_allows(tier, spoken)
    assert ToolPolicy(voice_lock="off").speaker_allows(tier, None)
    actions = ToolPolicy(voice_lock="actions").speaker_allows(tier, spoken)
    everything = ToolPolicy(voice_lock="all").speaker_allows(tier, spoken)
    assert actions is (verdict == "match" or tier is Tier.SAFE)
    assert everything is (verdict == "match")


def test_no_result_counts_as_unknown():
    assert ToolPolicy(voice_lock="actions").speaker_allows(Tier.SAFE, None)
    assert not ToolPolicy(voice_lock="actions").speaker_allows(Tier.CONFIRM, None)
    assert not ToolPolicy(voice_lock="all").speaker_allows(Tier.SAFE, None)


def test_keyboard_turns_are_trusted_only_for_actions():
    for trigger in ("hotkey", "typed"):
        guest = result("unknown", trigger, "no_audio")
        assert ToolPolicy(voice_lock="actions").speaker_allows(Tier.STRONG, guest)
        assert not ToolPolicy(voice_lock="all").speaker_allows(Tier.SAFE, guest)
    assert not ToolPolicy(voice_lock="actions").speaker_allows(Tier.CONFIRM, result("unknown", "remote", "no_audio"))
    assert ToolPolicy(voice_lock="all").speaker_allows(Tier.STRONG, result("unknown", "internal", "no_audio"))


async def test_a_hotkey_turn_still_gets_scored_and_can_match_in_all():
    assert ToolPolicy(voice_lock="all").speaker_allows(Tier.CONFIRM, result("match", "hotkey"))


# --- the gate: check() ------------------------------------------------------------------------------------------
class Risky(Echo):
    def __init__(self, tier):
        super().__init__()
        self.tier = tier


async def test_a_guest_is_refused_before_any_confirm_question(tmp_path):
    asked = []

    async def confirm(tool, args, tier):
        asked.append(tool.name)
        return True

    log = ActionLog(tmp_path / "actions.jsonl")
    policy = ToolPolicy(actions=log, voice_lock="actions")
    verdict = await policy.check(Risky(Tier.CONFIRM), {"word": "x"}, confirm, speaker=result("no_match", score=0.2))
    assert not verdict.allowed and verdict.voice_locked and asked == []
    entry = log.read()[0]
    assert (entry["decision"], entry["speaker"], entry["speaker_score"]) == ("blocked", "no_match", 0.2)


async def test_dilshan_still_gets_the_confirm_question():
    asked = []

    async def confirm(tool, args, tier):
        asked.append(tier)
        return True

    policy = ToolPolicy(voice_lock="actions")
    verdict = await policy.check(Risky(Tier.CONFIRM), {}, confirm, speaker=result("match"))
    assert verdict.allowed and asked == [Tier.CONFIRM] and verdict.speaker == "match"


async def test_blocked_and_switched_off_tools_stay_refused_for_dilshan():
    policy = ToolPolicy(voice_lock="actions")
    assert not (await policy.check(Risky(Tier.BLOCKED), {}, speaker=result("match"))).allowed
    off = ToolPolicy(enabled=frozenset(), voice_lock="actions")
    verdict = await off.check(Risky(Tier.SAFE), {}, speaker=result("match"))
    assert not verdict.allowed and not verdict.voice_locked


async def test_the_taint_bump_makes_a_safe_tool_locked():
    policy = ToolPolicy(voice_lock="actions")
    assert (await policy.check(Echo(), {}, tainted=False, speaker=result("no_match"))).allowed
    assert (await policy.check(Echo(), {}, tainted=True, speaker=result("no_match"))).voice_locked


async def test_with_the_lock_off_nothing_changes_and_nothing_extra_is_logged(tmp_path):
    log = ActionLog(tmp_path / "actions.jsonl")
    policy = ToolPolicy(actions=log)
    verdict = await policy.check(Echo(), {}, speaker=result("no_match"))
    await policy.finish(Echo(), {}, verdict, True, "ok")
    assert verdict.allowed and verdict.speaker == "n/a"
    assert "speaker" not in log.read()[0]


async def test_the_action_log_never_holds_an_embedding(tmp_path):
    log = ActionLog(tmp_path / "actions.jsonl")
    policy = ToolPolicy(actions=log, voice_lock="all")
    verdict = await policy.check(Echo(), {}, speaker=result("match", score=0.87654))
    await policy.finish(Echo(), {}, verdict, True, "done")
    line = (tmp_path / "actions.jsonl").read_text()
    entry = json.loads(line)
    assert (entry["speaker"], entry["speaker_score"]) == ("match", 0.88)
    assert "embedding" not in line and "audio" not in line


# --- the brain -------------------------------------------------------------------------------------------------
def guest_brain(mode, tool, rounds=None):
    client, brain = make(rounds or [tool_round(tool_use("t1", "echo", word="x")), ["Done."]], tool)
    brain.policy.voice_lock = mode
    return client, brain


async def run_turn(brain, check):
    return "".join([part async for part in brain.reply("Hi", now=None, speaker=check)])


async def test_a_guest_cannot_run_a_locked_tool_and_hears_one_line():
    tool = Risky(Tier.CONFIRM)
    client, brain = guest_brain("actions", tool)
    said = await run_turn(brain, SpeakerCheck.done(result("no_match")))
    assert tool.calls == []
    assert results_in(client.requests[1])[0]["content"] == f"Error: {VOICE_LOCK_RESULT}"
    assert said.count(VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")) == 1


async def test_words_before_a_locked_tool_are_said_before_the_refusal_line():
    rounds = [tool_round(tool_use("t1", "echo", word="x"), text=["Right aw", "ay"]), ["Done."]]
    _, brain = guest_brain("actions", Risky(Tier.CONFIRM), rounds)
    said = await run_turn(brain, SpeakerCheck.done(result("no_match")))
    line = VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")
    assert said == f"Right away{line} Done."  # the held-back word comes out before the line, not after


async def test_a_guest_can_still_use_safe_tools_in_actions_but_not_in_all():
    tool = Echo()
    _, brain = guest_brain("actions", tool)
    await run_turn(brain, SpeakerCheck.done(result("no_match")))
    assert tool.calls == [{"word": "x"}]
    tool = Echo()
    _, brain = guest_brain("all", tool)
    said = await run_turn(brain, SpeakerCheck.done(result("no_match")))
    assert tool.calls == [] and VOICE_LOCK_NO_MATCH["all"].format(user_name="Dilshan") in said


async def test_dilshans_voice_runs_the_tool_with_no_refusal():
    tool = Echo()
    _, brain = guest_brain("all", tool)
    said = await run_turn(brain, SpeakerCheck.done(result("match")))
    assert tool.calls == [{"word": "x"}] and said == "Done."


async def test_the_check_is_only_awaited_when_a_tool_call_comes():
    class Spy(SpeakerCheck):
        asked = 0

        async def result(self, timeout=1.0):
            Spy.asked += 1
            return result("match")

    _, brain = make([["Just chat."]], Echo())
    brain.policy.voice_lock = "all"
    assert await run_turn(brain, Spy("wake")) == "Just chat."
    assert Spy.asked == 0


async def test_no_check_at_all_with_the_lock_on_counts_as_unknown():
    tool = Risky(Tier.CONFIRM)
    _, brain = guest_brain("actions", tool)
    said = await run_turn(brain, None)
    assert tool.calls == [] and VOICE_LOCK_NO_AUDIO not in said and "hotkey" in said


async def test_a_voice_lock_refusal_does_not_leak_into_the_prompt_or_history():
    client, brain = guest_brain("actions", Risky(Tier.CONFIRM))
    await run_turn(brain, SpeakerCheck.done(result("no_match", score=0.1234)))
    sent = json.dumps(client.requests, default=str)
    assert "0.1234" not in sent and "no_match" not in sent
    assert "voiceprint" not in json.dumps([r["messages"] for r in client.requests], default=str)


async def test_the_next_turn_does_not_reuse_the_last_verdict():
    tool = Risky(Tier.CONFIRM)
    client, brain = guest_brain("actions", tool, [tool_round(tool_use("a", "echo", word="1")), ["Ok."],
                                                  tool_round(tool_use("b", "echo", word="2")), ["Ok."]])

    async def yes(tool, args, tier):
        return True

    brain.confirm = yes
    await run_turn(brain, SpeakerCheck.done(result("match")))
    assert tool.calls == [{"word": "1"}]
    await run_turn(brain, SpeakerCheck.done(result("no_match")))
    assert tool.calls == [{"word": "1"}]


async def test_cant_check_voices_is_said_once_per_run():
    tool = Risky(Tier.CONFIRM)
    rounds = [tool_round(tool_use("a", "echo", word="1")), ["Ok."]] * 2
    _, brain = guest_brain("actions", tool, rounds)
    unknown = SpeakerCheck.done(result("unknown", "wake", "no_voiceprint"))
    first = await run_turn(brain, unknown)
    second = await run_turn(brain, unknown)
    assert VOICE_LOCK_NO_PRINT in first and VOICE_LOCK_NO_MATCH["actions"] not in first
    assert VOICE_LOCK_CANT_CHECK_AGAIN in second and VOICE_LOCK_NO_PRINT not in second
    assert "Dilshan" not in VOICE_LOCK_CANT_CHECK


@pytest.mark.parametrize("reason, mode, expect", [
    ("too_short", "actions", VOICE_LOCK_TOO_SHORT + " Or press the hotkey."),
    ("too_short", "all", VOICE_LOCK_TOO_SHORT),
    ("error", "all", VOICE_LOCK_CANT_CHECK),
    ("timeout", "actions", VOICE_LOCK_CANT_CHECK),
    ("no_audio", "all", VOICE_LOCK_NO_AUDIO.format(user_name="Dilshan")),
])
async def test_unknown_reasons_get_their_own_line(reason, mode, expect):
    tool = Risky(Tier.CONFIRM)
    _, brain = guest_brain(mode, tool)
    said = await run_turn(brain, SpeakerCheck.done(result("unknown", "wake", reason)))
    assert tool.calls == [] and expect in said


# --- voice commands ------------------------------------------------------------------------------------------
class Wired:
    def __init__(self, mode="actions", tmp_path=None):
        self.brain = FakeBrain()
        self.brain.policy = ToolPolicy(voice_lock=mode)
        self.brain.user_name = "Dilshan"
        self.voice_lock = None


async def say(skill, assistant, text, speaker=None):
    found = find_skill([skill], text)
    assert found is not None, text
    ctx = SkillContext(assistant=assistant, speaker=speaker)
    return await skill.run(ctx, found[1])


@pytest.mark.parametrize("text", [
    "voice lock status", "Is the voice lock on?", "what's the voice lock on", "turn voice lock on",
    "ARVEX, voice lock for everything", "Hey Arvex, turn off voice lock", "voice lock just for actions",
    "disable voice lock", "full voice lock",
])
def test_voice_lock_phrases_match(text):
    assert VoiceLockSkill().match(text) is not None


@pytest.mark.parametrize("text", [
    "what is voice lock?", "how does voice lock work?", "should I turn voice lock on?", "did you lock my voice?",
    "lock the screen", "lock the PC", "voice off", "turn the voice off", "change your voice", "learn my voice",
])
def test_questions_and_other_commands_go_to_claude(text):
    assert VoiceLockSkill().match(text) is None


async def test_status_is_open_to_anyone_and_mentions_a_missing_voiceprint(tmp_path):
    wired = Wired("actions")
    skill = VoiceLockSkill()
    wired.voice_lock = VoiceLockVerifier(tmp_path, Embedder())
    said = await say(skill, wired, "voice lock status", result("no_match"))
    assert said.startswith("Voice lock is on for actions.") and "no voiceprint" in said
    assert "off" in await say(skill, Wired("off"), "voice lock status")


async def test_anyone_can_raise_the_lock_and_it_stays_in_memory_only():
    wired, skill = Wired("off"), VoiceLockSkill()
    said = await say(skill, wired, "voice lock on", result("no_match"))
    assert said == "Voice lock is on for actions until I restart."
    assert wired.brain.policy.voice_lock == "actions"
    assert "everything" in await say(skill, wired, "voice lock for everything", result("unknown", "typed", "no_audio"))
    assert wired.brain.policy.voice_lock == "all"
    assert await say(skill, wired, "full voice lock") == "Voice lock is already on for everything."


@pytest.mark.parametrize("verdict, trigger, reason", [
    ("no_match", "wake", "ok"), ("unknown", "wake", "no_voiceprint"), ("unknown", "hotkey", "no_audio"),
    ("unknown", "typed", "no_audio"), ("unknown", "remote", "no_audio"), ("unknown", "internal", "no_audio"),
])
async def test_a_guest_cannot_turn_the_lock_down_or_off(verdict, trigger, reason):
    for mode, text in (("actions", "turn voice lock off"), ("all", "voice lock just for actions"),
                       ("all", "turn voice lock off")):
        wired, skill = Wired(mode), VoiceLockSkill()
        said = await say(skill, wired, text, result(verdict, trigger, reason))
        assert wired.brain.policy.voice_lock == mode
        assert "until I restart" not in said
        if reason == "ok":
            assert said == "I'll need Dilshan's voice to lower the lock."


async def test_a_missing_speaker_cannot_lower_the_lock():
    wired = Wired("actions")
    await say(VoiceLockSkill(), wired, "turn voice lock off", None)
    assert wired.brain.policy.voice_lock == "actions"


async def test_dilshans_voice_can_lower_and_turn_it_off():
    wired, skill = Wired("all"), VoiceLockSkill()
    assert await say(skill, wired, "voice lock for actions only", result("match")) == (
        "Voice lock is back to actions only, until I restart.")
    assert await say(skill, wired, "turn voice lock off", result("match")) == "Voice lock is off until I restart."
    assert wired.brain.policy.voice_lock == "off"
    assert await say(skill, wired, "disable voice lock", result("match")) == "Voice lock is already off."


# --- the assistant ---------------------------------------------------------------------------------------------
class LockedBrain(FakeBrain):
    def __init__(self, mode):
        super().__init__("Chat reply.")
        self.policy = ToolPolicy(voice_lock=mode)
        self.user_name = "Dilshan"
        self.checks = []

    async def reply(self, text, speaker=None):
        self.checks.append(speaker)
        async for part in super().reply(text):
            yield part


class PairSkill(VoiceLockSkill):
    name = "pair"

    def match(self, text):
        return "pair" if text.strip(" .!?,").lower() == "pair my phone" else None

    def tier_for(self, request):
        return Tier.CONFIRM

    async def run(self, ctx, request):
        return "Your code is A B C D."


def assistant_with(mode, **kw):
    brain = LockedBrain(mode)
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), follow_up_seconds=0, skills=[PairSkill()], **kw)
    return assistant, brain


async def reply(assistant, text, check=None):
    return "".join([part async for part in assistant._reply(text, None, speaker=check)])


async def test_a_locked_command_is_held_for_a_guest_and_runs_for_dilshan():
    assistant, _ = assistant_with("actions")
    held = await reply(assistant, "pair my phone", SpeakerCheck.done(result("no_match")))
    assert held == VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")
    assert await reply(assistant, "pair my phone", SpeakerCheck.done(result("match"))) == "Your code is A B C D."
    assert await reply(assistant, "pair my phone", SpeakerCheck.done(result("unknown", "hotkey", "no_audio"))) == (
        "Your code is A B C D.")  # the hotkey is the way forward in actions


async def test_unknown_voices_are_held_in_every_mode_but_chat_goes_on():
    assistant, brain = assistant_with("all")
    unknown = SpeakerCheck.done(result("unknown", "wake", "no_voiceprint"))
    assert await reply(assistant, "pair my phone", unknown) == VOICE_LOCK_NO_PRINT
    assert await reply(assistant, "pair my phone", None) != "Your code is A B C D."
    assert "Chat reply." in await reply(assistant, "tell me a joke", unknown)
    assert brain.checks[-1] is unknown


async def test_with_the_lock_off_nothing_is_checked_and_the_brain_is_called_as_before():
    assistant, brain = assistant_with("off")
    assert await reply(assistant, "pair my phone") == "Your code is A B C D."
    await reply(assistant, "hello")
    assert brain.checks == [None]
    assert assistant._start_check(speech(), "wake") is None
    assert assistant._event_check(Event("ask", "hi", trigger="typed")) is None


async def test_the_stop_commands_are_never_locked():
    assistant, _ = assistant_with("all")
    guest = SpeakerCheck.done(result("no_match"))
    said = await reply(assistant, "emergency stop", guest)
    assert said and VOICE_LOCK_NO_MATCH["all"].format(user_name="Dilshan") not in said


async def test_resume_tools_needs_dilshan():
    assistant, _ = assistant_with("all")
    said = await reply(assistant, "resume tools", SpeakerCheck.done(result("no_match")))
    assert said == VOICE_LOCK_NO_MATCH["all"].format(user_name="Dilshan")
    assert await reply(assistant, "resume tools", SpeakerCheck.done(result("unknown", "internal", "no_audio")))


def test_typed_and_remote_text_get_their_own_triggers():
    assistant, _ = assistant_with("actions")
    assert assistant._event_check(Event("ask", "hi", trigger="typed")).trigger == "typed"
    assert assistant._event_check(Event("ask", "hi", trigger="remote")).trigger == "remote"
    assert assistant._event_check(Event("ask", "hi")).trigger == "typed"
    assert assistant._event_check(Event("wake", "hi")).trigger == "wake"


async def test_ui_messages_tag_phone_text_as_remote():
    assistant, _ = assistant_with("actions")
    await assistant._on_ui_message({"type": "ask", "text": "from the PC"})
    await assistant._on_ui_message({"type": "ask", "text": "from the phone", "remote": True})
    assert [(e.text, e.trigger) for e in [assistant.events.get_nowait(), assistant.events.get_nowait()]] == [
        ("from the PC", "typed"), ("from the phone", "remote")]
    assistant.resume_tools()
    assert assistant.events.get_nowait().trigger == "internal"


async def test_a_voice_turn_is_scored_on_the_same_audio_as_the_transcript(tmp_path):
    from .fakes import FakeMic, FakeTranscriber
    from .test_assistant import FAST_VAD

    embedder = Embedder(GUEST)
    brain = LockedBrain("actions")
    mic = FakeMic()
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), FakeTranscriber(["pair my phone"]), mic,
                          segmenter_config=FAST_VAD, follow_up_seconds=0, voice_lock=enrolled(tmp_path, embedder))
    router = asyncio.create_task(assistant._mic_router())
    listening = asyncio.create_task(assistant._listen(2.0, trigger="wake"))
    await asyncio.sleep(0.05)  # listening; the mic is only read in this mode
    mic.say(seconds=1.6)
    try:
        text = await asyncio.wait_for(listening, 5.0)
    finally:
        router.cancel()
    check = assistant._take_check()
    assert text == "pair my phone" and check is not None
    assert (await check.result()).verdict == "no_match" and embedder.calls == 1
    assert assistant._take_check() is None  # taken once; a later turn can't reuse it


async def test_typed_text_that_cuts_in_replaces_the_voice_check(tmp_path):
    from .fakes import FakeMic, FakeTranscriber
    from .test_assistant import FAST_VAD

    class Slow(FakeTranscriber):
        async def transcribe(self, audio, hint=""):
            await asyncio.sleep(0.3)
            return "spoken words"

    brain = LockedBrain("all")
    mic = FakeMic()
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), Slow([]), mic, segmenter_config=FAST_VAD,
                          follow_up_seconds=0, voice_lock=enrolled(tmp_path, Embedder(DILSHAN)))
    router = asyncio.create_task(assistant._mic_router())
    listening = asyncio.create_task(assistant._listen(2.0, trigger="wake"))
    await asyncio.sleep(0.05)
    mic.say(seconds=1.6)
    for _ in range(200):
        await asyncio.sleep(0.02)
        if assistant._turn_check is not None:  # the audio was heard and is being transcribed
            break
    assistant.ask("typed instead")
    try:
        assert await asyncio.wait_for(listening, 5.0) == "typed instead"
    finally:
        router.cancel()
    check = assistant._take_check()
    assert (await check.result()).trigger == "typed"


async def test_a_wake_word_with_a_command_checks_the_voice_on_the_wake_segment(tmp_path):
    from arvex.assistant import WAKE
    from arvex.wake import WakeWordMatcher

    from .fakes import FakeTranscriber

    embedder = Embedder(GUEST)
    assistant = Assistant(RecordingHub(), LockedBrain("actions"), FakeSynth(), FakeTranscriber(["Arvex pair my phone"]),
                          wake=WakeWordMatcher(), follow_up_seconds=0, skills=[PairSkill()],
                          voice_lock=enrolled(tmp_path, embedder))
    assistant._mode = WAKE
    assert await assistant._check_one_wake(speech())
    event = assistant.events.get_nowait()
    assert event.kind == "wake" and event.text and event.speaker is not None
    assert (await event.speaker.result()).verdict == "no_match"
    assert await reply(assistant, event.text, assistant._event_check(event)) == (
        VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan"))


async def test_a_bare_wake_word_starts_no_check(tmp_path):
    from arvex.assistant import WAKE
    from arvex.wake import WakeWordMatcher

    from .fakes import FakeTranscriber

    embedder = Embedder()
    assistant = Assistant(RecordingHub(), LockedBrain("actions"), FakeSynth(), FakeTranscriber(["Arvex"]),
                          wake=WakeWordMatcher(), follow_up_seconds=0, voice_lock=enrolled(tmp_path, embedder))
    assistant._mode = WAKE
    assert await assistant._check_one_wake(speech())
    assert assistant.events.get_nowait().speaker is None and embedder.calls == 0


def test_the_fixtures_from_enrolment_still_work(tmp_path):
    assert make_wav(tmp_path / "a.wav").exists() and FakeVerifier().embed(speech()).shape == (192,)


# --- a "no, I said ..." correction and spoken skill commands -----------------------------------------------------
def checking(assistant, answers):
    """The heard check on, and each later listen scripted as (text, confidence, the voice check of that answer)."""
    from arvex.heard import CheckSetting

    assistant.heard_check = CheckSetting()
    script = list(answers)

    async def listen(timeout, follow_up=False, barge_in=False, trigger="wake"):
        text, confidence, check = script.pop(0) if script else ("", None, None)
        assistant._heard_confidence, assistant._turn_check = confidence, check
        return text

    async def say(line):
        return None

    assistant._listen, assistant._say = listen, say


async def test_a_correction_in_another_voice_is_judged_on_that_voice():
    assistant, _ = assistant_with("actions")
    guest = SpeakerCheck.done(result("no_match"))
    checking(assistant, [("No, I said pair my phone", 0.9, guest)])
    checked = await assistant._check_heard("pair my fun", 0.2)
    assert checked.text == "pair my phone" and checked.speaker is guest
    said = await reply(assistant, checked.text, checked.speaker)
    assert said == VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")


async def test_a_yes_keeps_the_first_check_and_a_correction_with_no_check_is_unknown():
    assistant, _ = assistant_with("actions")
    checking(assistant, [("Yes.", 0.9, SpeakerCheck.done(result("no_match")))])
    assert (await assistant._check_heard("pair my phone", 0.2)).speaker is None  # _handle keeps the first one
    checking(assistant, [("No, I said pair my phone", 0.9, None)])
    corrected = await assistant._check_heard("pair my fun", 0.2)
    assert (await corrected.speaker.result()).verdict == "unknown"


class LockedTools:
    """A brain whose spoken tool calls go through the real voice lock gate."""

    def __init__(self, mode):
        from arvex.brain import Brain
        from arvex.skills.keyboard import KeyboardSkill
        from arvex.tools import ToolRegistry

        from .test_skill_keyboard import FakeKeyboard

        self.keyboard = FakeKeyboard()
        self.skill = KeyboardSkill(self.keyboard, wait=0.0)
        self.skill.setup(SkillContext())
        registry = ToolRegistry()
        for tool in self.skill.tools():
            registry.register(tool)

        async def yes(tool, args, tier):
            return True

        self.brain = Brain(client=None, model="m", tools=registry, policy=ToolPolicy(voice_lock=mode), confirm=yes)


async def test_a_spoken_keyboard_command_is_refused_for_a_guest_and_runs_for_dilshan():
    from arvex.skills.keyboard import DONE

    locked = LockedTools("actions")
    assert locked.skill.needs_speaker
    ctx = SkillContext(assistant=locked)
    ctx.speaker = result("no_match")
    said = await locked.skill.run(ctx, locked.skill.match("type: hello"))
    assert said == VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan") and locked.keyboard.typed == []
    ctx.speaker = result("match")
    assert await locked.skill.run(ctx, locked.skill.match("type: hello")) == DONE
    assert locked.keyboard.typed == ["hello"]


async def test_a_guest_cannot_start_learn_my_voice_and_replace_the_voiceprint():
    from arvex.skills.voice_enrol import VoiceEnrolSkill

    skill = VoiceEnrolSkill()
    assert Assistant._skill_tier(skill, skill.match("learn my voice")) == Tier.CONFIRM
    brain = LockedBrain("actions")
    assistant = Assistant(RecordingHub(), brain, FakeSynth(), follow_up_seconds=0, skills=[skill])
    for verdict, line in ((result("no_match"), VOICE_LOCK_NO_MATCH["actions"].format(user_name="Dilshan")),
                          (result("unknown", "wake", "no_voiceprint"), VOICE_LOCK_NO_PRINT)):
        assert await reply(assistant, "learn my voice", SpeakerCheck.done(verdict)) == line
        assert skill.active is None


async def test_a_yes_refused_by_voice_lock_is_logged_with_the_verdict_only(tmp_path):
    log = ActionLog(tmp_path / "actions.jsonl")
    assistant, _ = assistant_with("actions", actions=log)
    assert assistant.confirmer._lock_on() is True

    class Tool:
        name = "send_text"

    await assistant._log_lock_refused_yes(Tool(), result("no_match", score=0.21))
    entry = log.read()[-1]
    assert entry["source"] == "voice_lock" and entry["decision"] == "blocked" and entry["tool"] == "send_text"
    assert entry["speaker"] == "no_match" and entry["speaker_score"] == pytest.approx(0.21)


async def test_the_confirm_lock_follows_the_voice_lock_setting():
    assistant, brain = assistant_with("off")
    assert assistant.confirmer._lock_on() is False
    brain.policy.voice_lock = "all"
    assert assistant.confirmer._lock_on() is True


async def test_the_re_listen_after_noise_is_judged_on_its_own_voice(monkeypatch):  # #916
    monkeypatch.setattr(Assistant, "can_listen", property(lambda self: True))
    assistant, _ = assistant_with("actions")
    assistant.follow_up_seconds = 5
    guest = SpeakerCheck.done(result("no_match"))
    checking(assistant, [("pair my phone", 0.9, guest)])
    checked = await assistant._check_heard("aye aye aye", 0.2)
    assert checked.text == "pair my phone" and checked.speaker is guest
    checking(assistant, [("pair my phone", 0.9, None)])
    unknown = await assistant._check_heard("aye aye aye", 0.2)
    assert (await unknown.speaker.result()).verdict == "unknown"  # never the first segment's check


async def test_a_cut_in_during_say_it_again_starts_no_listen(monkeypatch):  # #916
    monkeypatch.setattr(Assistant, "can_listen", property(lambda self: True))
    assistant, _ = assistant_with("off")
    assistant.follow_up_seconds = 5
    checking(assistant, [])
    listens = []
    cut = Event("barge")

    async def say(line):
        return cut

    async def listen(*args, **kw):
        listens.append(args)
        return "pair my phone"

    assistant._say, assistant._listen = say, listen
    assert await assistant._check_heard("aye aye aye", 0.2) is cut and listens == []
