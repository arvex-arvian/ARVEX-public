"""Voice check (#2170): a voice that only timed out needs two slow checks in a row."""

import asyncio

import pytest

from arvex.notify import Urgency
from arvex.skills.voice_check import NO_VOICE, try_voice
from arvex.tts import FallbackSynthesizer

from .test_skill_voice_check import AUDIO, FakeNotifier, Voice, skill_with


class Busy:
    """A voice on a busy laptop: times out while `busy`, else speaks."""

    ready = True

    def __init__(self, busy=True):
        self.busy = busy

    async def synthesize(self, text):
        if self.busy:
            raise asyncio.TimeoutError
        return AUDIO


@pytest.mark.asyncio
async def test_a_slow_pc_voice_once_is_not_no_voice():
    """27 Nov: the only voice timed out each time the CPU was full, worked the next hour, and pushed urgently."""
    notifier, voice = FakeNotifier(), Busy()
    skill = skill_with(voice, notifier)
    assert await skill.tick() == ""  # slow once: logged, not pushed
    voice.busy = False
    assert await skill.tick() == ""
    voice.busy = True
    assert await skill.tick() == ""  # slow again after a good check: still only once in a row
    assert notifier.sent == []


@pytest.mark.asyncio
async def test_slow_twice_in_a_row_is_told_and_then_once_only():
    notifier, voice = FakeNotifier(), Busy()
    skill = skill_with(voice, notifier)
    assert await skill.tick() == ""
    assert await skill.tick() == NO_VOICE
    assert await skill.tick() == ""
    assert notifier.sent == [(NO_VOICE, Urgency.URGENT)]
    voice.busy = False
    assert await skill.tick() == ""  # back: the next outage is told again, after its own two checks
    voice.busy = True
    assert await skill.tick() == "" and await skill.tick() == NO_VOICE


@pytest.mark.asyncio
async def test_a_voice_that_errors_is_still_told_at_once():
    notifier = FakeNotifier()
    assert await skill_with(Voice(fail=True), notifier).tick() == NO_VOICE
    assert notifier.sent == [(NO_VOICE, Urgency.URGENT)]


@pytest.mark.asyncio
async def test_a_real_wait_for_timeout_is_named_a_timeout():
    never = asyncio.Event()

    class Hung:
        async def synthesize(self, text):
            await never.wait()

    result = await try_voice("backup voice", Hung(), timeout=0.01)
    assert not result.ok and result.why == "TimeoutError"


@pytest.mark.asyncio
async def test_a_slow_online_voice_with_a_working_backup_does_not_count():
    """Online slow with the backup ok, then both slow: the first no-voice check, so no push yet."""
    online, backup = Busy(), Busy(busy=False)
    notifier = FakeNotifier()
    skill = skill_with(FallbackSynthesizer(online, backup), notifier)
    assert await skill.tick() == ""  # online slow, backup ok
    backup.busy = True
    assert await skill.tick() == ""  # both slow: first no-voice check
    assert notifier.sent == []
    assert await skill.tick() == NO_VOICE  # second in a row
    assert notifier.sent == [(NO_VOICE, Urgency.URGENT)]
