"""The Sunday Short cut itself (#1115): cut this week's Short, queue it for the final OK and send one push.

Moved out of `nova_cut.py` (#1752) as a mixin of `NovaCutSkill`, which sets `root`, `clock`, `phone_host`, `_brain`,
`_runner` and `_cutting`. It is not a `Skill` itself, so skill discovery never finds it.
"""

from __future__ import annotations

import asyncio
import logging

from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from ..youtube import preview
from ..youtube.cut import Brain, CutError, CutResult, long_root, make_cut, this_weeks_long
from ..youtube.edit import SAID_FAILED
from ..youtube.ffmpeg import FfmpegError
from ..youtube.upload import OK_REF
from . import SkillContext
from .nova_cut_words import (
    MAX_TOKENS,
    PUSH_BUDGET,
    PUSH_TIMEOUT,
    SAID_ALREADY,
    SAID_FILE,
    SAID_NO_LONG,
    SAID_READY,
)

log = logging.getLogger(__name__)


class NovaCutWork:
    def _client_brain(self, ctx: SkillContext) -> Brain:
        brain = ctx.assistant.brain

        async def ask(system: str, prompt: str) -> str:
            response = await brain.client.beta.messages.create(
                model=brain.model, system=system, max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": REDACTOR.scrub(prompt)}])
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        return ask

    async def cut_and_queue(self, ctx: SkillContext) -> CutResult | None:
        """Cut this week's Short, then put "upload the new Short" in the final-OK queue and send one push. None when
        there is no long video this week. A video that already has its Short is not cut again. Raises CutError (its
        message is speakable), FfmpegError or OSError."""
        from ..autopilot.jobs import ask_ok  # the final-OK queue lives there; imported late to keep the packages apart

        async with self._cutting:  # a second caller waits, then finds the first one's Short and skips it
            src = await asyncio.to_thread(lambda: this_weeks_long(long_root(self.root), self.clock().date()))
            if src is None:
                return None
            result = await make_cut(src, self.root, self._brain or self._client_brain(ctx), self._runner, self.clock)
            if result.skipped:
                return result
            preview.set_waiting(self.root, True)
            await ask_ok("upload", f"the Sunday Short, {result.topic[:50]}", ref=OK_REF + result.folder.path.name)
            await self._push(ctx, result)
            return result

    async def _push(self, ctx: SkillContext, result: CutResult) -> None:
        """One "Short ready" push per Short, the channel, the topic and the link only. Never raises."""
        notifier = getattr(ctx, "notifier", None)
        if notifier is None:
            return
        name = result.folder.path.name
        try:
            if not await asyncio.to_thread(preview.claim_push, self.root, name):
                return
            script = await asyncio.to_thread(preview.script_of, result.folder)
            text = preview.push_text(script, name, self.phone_host)
            await asyncio.wait_for(notifier.notify(text, budget=PUSH_BUDGET), PUSH_TIMEOUT)
        except Exception as exc:
            log.warning("The Sunday Short push failed (%s)", type(exc).__name__)

    async def _cut_job(self, ctx: SkillContext) -> None:
        line = await self.cut_line(ctx)
        notifier = getattr(ctx, "notifier", None)
        if notifier is None:
            return
        try:
            await asyncio.wait_for(notifier.notify(line), PUSH_TIMEOUT)
        except Exception as exc:
            log.warning("The Sunday Short note wasn't sent (%s)", type(exc).__name__)

    async def cut_line(self, ctx: SkillContext) -> str:
        """`cut_and_queue` as one spoken line, for a voice request."""
        try:
            result = await self.cut_and_queue(ctx)
        except CutError as exc:
            return str(exc)
        except FfmpegError as exc:
            log.warning("The Sunday Short edit failed (%s)", type(exc).__name__)
            return SAID_FAILED
        except OSError as exc:
            log.warning("The Sunday Short hit a file problem (%s)", type(exc).__name__)
            return SAID_FILE
        if result is None:
            return SAID_NO_LONG
        return SAID_ALREADY if result.skipped else SAID_READY
