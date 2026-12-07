"""Voice check (#1443): fake voices and a fake notifier. No network, no sound."""

import asyncio

import pytest

from arvex.notify import Urgency
from arvex.skills import SkillContext
from arvex.skills.voice_check import (
    MISSES_TO_TELL,
    NO_BACKUP,
    NO_VOICE,
    ONLINE_DOWN,
    VoiceCheckSkill,
    try_voice,
    voices_of,
)
from arvex.tts import FallbackSynthesizer

AUDIO = b"x" * 5000


class Voice:
    def __init__(self, audio=AUDIO, fail=False, ready=True):
        self.audio, self.fail, self.ready = audio, fail, ready

    async def synthesize(self, text):
        if self.fail:
            raise ConnectionError("no route")
        return self.audio


class Online:
    """No `ready`: like EdgeSynthesizer."""

    def __init__(self, fail=False):
        self.fail = fail

    async def synthesize(self, text):
        if self.fail:
            raise ConnectionError("no route")
        return AUDIO


class Selector:
    def __init__(self, stock):
        self.stock = stock


class FakeAssistant:
    def __init__(self, synthesizer):
        self.synthesizer = synthesizer


class FakeNotifier:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
        if self.fail:
            raise RuntimeError("no channel")
        self.sent.append((text, urgency))


def skill_with(synthesizer, notifier=None):
    skill = VoiceCheckSkill()
    skill._ctx = SkillContext(assistant=FakeAssistant(synthesizer), notifier=notifier or FakeNotifier())
    return skill


def test_voices_of_finds_each_chain():
    online, local = Online(), Voice()
    chain = FallbackSynthesizer(online, local)
    assert voices_of(Selector(chain)) == (online, local)
    assert voices_of(chain) == (online, local)
    assert voices_of(Selector(online)) == (online, None)
    assert voices_of(local) == (None, local)


def test_voices_of_ignores_a_backup_that_is_not_downloaded():
    online = Online()
    assert voices_of(FallbackSynthesizer(online, Voice(ready=False))) == (online, None)


@pytest.mark.asyncio
async def test_too_little_audio_is_a_failure():
    result = await try_voice("online voice", Voice(audio=b"tiny"))
    assert not result.ok and "4 bytes" in result.why


@pytest.mark.asyncio
async def test_a_slow_voice_is_a_failure():
    class Slow:
        async def synthesize(self, text):
            await asyncio.sleep(1)

    assert not (await try_voice("online voice", Slow(), timeout=0.01)).ok


@pytest.mark.asyncio
async def test_all_well_says_nothing():
    notifier = FakeNotifier()
    assert await skill_with(FallbackSynthesizer(Online(), Voice()), notifier).tick() == ""
    assert notifier.sent == []


@pytest.mark.asyncio
async def test_no_voice_at_all_is_urgent_and_told_once():
    notifier = FakeNotifier()
    skill = skill_with(FallbackSynthesizer(Online(fail=True), Voice(fail=True)), notifier)
    assert await skill.tick() == NO_VOICE
    assert await skill.tick() == ""
    assert notifier.sent == [(NO_VOICE, Urgency.URGENT)]


@pytest.mark.asyncio
async def test_online_only_with_no_backup_is_told():
    notifier = FakeNotifier()
    assert await skill_with(Selector(Online()), notifier).tick() == NO_BACKUP
    assert notifier.sent == [(NO_BACKUP, Urgency.NORMAL)]


@pytest.mark.asyncio
async def test_the_pc_voice_alone_needs_no_backup_alert():
    notifier = FakeNotifier()
    assert await skill_with(Voice(), notifier).tick() == ""
    assert notifier.sent == []


@pytest.mark.asyncio
async def test_an_online_blip_waits_for_misses_in_a_row():
    online = Online(fail=True)
    notifier = FakeNotifier()
    skill = skill_with(FallbackSynthesizer(online, Voice()), notifier)
    for _ in range(MISSES_TO_TELL - 1):
        assert await skill.tick() == ""
    assert await skill.tick() == ONLINE_DOWN
    online.fail = False
    assert await skill.tick() == ""
    assert skill.misses == 0 and skill.told == ""


@pytest.mark.asyncio
async def test_a_problem_that_comes_back_is_told_again():
    voice = FallbackSynthesizer(Online(fail=True), Voice(fail=True))
    notifier = FakeNotifier()
    skill = skill_with(voice, notifier)
    await skill.tick()
    voice.backup.fail = False
    await skill.tick()
    voice.backup.fail = True
    await skill.tick()
    assert [text for text, _ in notifier.sent] == [NO_VOICE, NO_VOICE]


@pytest.mark.asyncio
async def test_a_failed_alert_is_sent_at_the_next_check():
    voice = FallbackSynthesizer(Online(fail=True), Voice(fail=True))
    notifier = FakeNotifier(fail=True)
    skill = skill_with(voice, notifier)
    assert await skill.tick() == ""
    notifier.fail = False
    assert await skill.tick() == NO_VOICE


@pytest.mark.asyncio
async def test_waits_for_the_notifier():
    skill = VoiceCheckSkill()
    skill._ctx = SkillContext(assistant=FakeAssistant(Voice()))
    assert await skill.tick() == ""


def test_zero_minutes_turns_it_off(monkeypatch):
    monkeypatch.setenv("ARVEX_VOICE_CHECK_MINUTES", "0")
    assert VoiceCheckSkill().setup(SkillContext()) is False


@pytest.mark.asyncio
async def test_the_loop_survives_a_bad_check_and_stops_on_close(monkeypatch):
    runs = []
    monkeypatch.setenv("ARVEX_VOICE_CHECK_MINUTES", "60")

    async def fast(_seconds):
        await asyncio.sleep(0)

    skill = VoiceCheckSkill(sleep=fast)

    async def boom():
        runs.append(1)
        raise RuntimeError("bad")

    skill.tick = boom
    assert skill.setup(SkillContext())
    while len(runs) < 2:
        await asyncio.sleep(0)
    await skill.close()
    assert skill._task.cancelled()
