"""Voice check: ARVEX tests its own voices at every start and every hour, and tells Dilshan when one is gone (#1443).

On 6 Nov the online voice dropped while the backup was switched off, and Dilshan only found out when his phone
gave him words with no sound. So a minute after each start, then every ARVEX_VOICE_CHECK_MINUTES (0 turns it off),
this makes one short fixed sentence with each voice and checks that real audio comes back. Nothing is played and
the microphone isn't touched. No Claude call, and only that sentence is sent to the online voice.

Telling, once per problem until it clears, also across the hour: no voice at all is urgent, and no backup behind
the online voice is a normal alert. An online voice that is down with the backup working only reaches Dilshan
after MISSES_TO_TELL checks in a row, since a short blip costs him nothing.

A voice that only ran out of time is slow, not gone (#2170): on 27 Nov PRIVATE's only voice (the local one) timed
out three times while the laptop's CPU was full with test runs, worked again each next hour, and every failure sent
an urgent "no working voice" push. So when every failure is a timeout, "no working voice" waits for
SLOW_CHECKS_TO_TELL checks in a row; a voice that errors or returns no audio is still told at once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from ..notify import Urgency
from . import Skill, SkillContext, env_float

log = logging.getLogger(__name__)

FIRST_CHECK_SECONDS = 60.0  # after the start, so the check doesn't compete with loading the speech model
DEFAULT_MINUTES = 60.0
CHECK_TIMEOUT = 30.0  # seconds for one voice; a busy PC can be slow, and nobody is waiting on this
NOTIFY_TIMEOUT = 60.0  # the notifier waits for ARVEX to be idle before it speaks
SENTENCE = "This is a voice check."
MIN_AUDIO_BYTES = 1000  # less than this isn't a spoken sentence, whatever the format
MISSES_TO_TELL = 3
SLOW_CHECKS_TO_TELL = 2  # #2170: timeouts only, in a row, before "no working voice"
TIMED_OUT = "TimeoutError"
BUDGET = "voice"  # the notifier's own hourly phone budget for these alerts

NO_VOICE = "ARVEX has no working voice, so phone replies come as text only."
NO_BACKUP = "ARVEX has no backup voice. If the online voice drops, replies come as text only."
ONLINE_DOWN = "ARVEX's online voice has been down for a while, so it is speaking with the backup voice."


@dataclass
class VoiceResult:
    name: str
    ok: bool
    seconds: float = 0.0
    why: str = ""

    def line(self) -> str:
        return f"{self.name} ok ({self.seconds:.1f} s)" if self.ok else f"{self.name} FAILED ({self.why})"


def voices_of(synthesizer: Any) -> tuple[Any, Any]:
    """The online voice and the backup behind it, either of which can be None."""
    stock = getattr(synthesizer, "stock", synthesizer)  # past the voice selector, to the stock chain
    if hasattr(stock, "primary"):
        backup = stock.backup
        return stock.primary, backup if backup.ready else None
    if hasattr(stock, "ready"):  # ARVEX_TTS=local: the PC voice alone
        return None, stock
    return stock, None


async def try_voice(name: str, voice: Any, timeout: float = CHECK_TIMEOUT) -> VoiceResult:
    started = time.monotonic()
    try:
        audio = await asyncio.wait_for(voice.synthesize(SENTENCE), timeout)
    except Exception as exc:  # noqa: BLE001 - any failure is the answer to this check
        return VoiceResult(name, False, why=type(exc).__name__)
    if len(audio) < MIN_AUDIO_BYTES:
        return VoiceResult(name, False, why=f"only {len(audio)} bytes of audio")
    return VoiceResult(name, True, time.monotonic() - started)


def problem_in(online: VoiceResult | None, backup: VoiceResult | None, misses: int) -> str:
    """The alert these results call for, or "". `misses`: online failures in a row, this one included."""
    working = [r for r in (online, backup) if r is not None and r.ok]
    if not working:
        return NO_VOICE
    if backup is None:
        return NO_BACKUP
    if online is not None and not online.ok and misses >= MISSES_TO_TELL:
        return ONLINE_DOWN
    return ""


class VoiceCheckSkill(Skill):
    name = "voice_check"

    def __init__(self, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self._sleep = sleep
        self._ctx = SkillContext()
        self._task: asyncio.Task | None = None
        self.interval = DEFAULT_MINUTES * 60
        self.misses = 0
        self.told = ""  # the problem Dilshan already knows about
        self.slow = 0  # checks in a row where every voice that failed only ran out of time (#2170)

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        minutes = env_float("ARVEX_VOICE_CHECK_MINUTES", DEFAULT_MINUTES)
        if minutes <= 0:
            log.info("Voice check: off (ARVEX_VOICE_CHECK_MINUTES is 0)")
            return False
        self.interval = minutes * 60
        try:
            self._task = asyncio.get_running_loop().create_task(self._loop(), name="arvex-voice-check")
        except RuntimeError:
            pass  # no loop (a test calling tick() itself)
        return True

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        await self._sleep(FIRST_CHECK_SECONDS)
        while True:
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one bad check never stops the checks
                log.warning("A voice check failed to run (%s)", type(exc).__name__)
            await self._sleep(self.interval)

    async def tick(self) -> str:
        """One check. Returns the alert sent, or ""."""
        assistant, notifier = self._ctx.assistant, self._ctx.notifier
        if assistant is None or notifier is None:
            return ""  # the notifier is attached after skills start; the next check has it
        primary, local = voices_of(assistant.synthesizer)
        online = await try_voice("online voice", primary) if primary is not None else None
        backup = await try_voice("backup voice", local) if local is not None else None
        self.misses = self.misses + 1 if online is not None and not online.ok else 0
        problem = problem_in(online, backup, self.misses)
        failed = [r for r in (online, backup) if r is not None and not r.ok]
        self.slow = self.slow + 1 if problem == NO_VOICE and failed and all(r.why == TIMED_OUT for r in failed) else 0
        if problem == NO_VOICE and 0 < self.slow < SLOW_CHECKS_TO_TELL and self.told != NO_VOICE:
            log.warning("Voice check: %s; only slow (a busy PC?), so no alert unless the next check is slow too",
                        "; ".join(r.line() for r in failed))
            return ""
        results = "; ".join(r.line() for r in (online, backup) if r is not None)
        log.log(logging.WARNING if problem or self.misses else logging.INFO, "Voice check: %s", results or "no voices")
        if problem == self.told:
            return ""
        self.told = problem
        if not problem:
            return ""
        urgency = Urgency.URGENT if problem == NO_VOICE else Urgency.NORMAL
        try:
            await asyncio.wait_for(notifier.notify(problem, urgency, budget=BUDGET), NOTIFY_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - try again at the next check
            log.warning("A voice check alert could not be sent (%s)", type(exc).__name__)
            self.told = ""
            return ""
        return problem
