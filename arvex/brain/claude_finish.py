"""The end of a Claude turn: the reply as stored, the guest's or owner's history, and the chat notes notice."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from ..guest import GUEST_HISTORY_TURNS
from ..summaries import SAID_SUMMARY_NOTICE
from .helpers import _cut_to_sentence
from .phrases import TOOL_FAILURES, pick_phrase

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before


class ClaudeFinishMixin:
    """Brain methods that finish a streamed Claude turn."""

    async def _finish_turn(self, parts: list[str], cut_off: bool, tool_failed: bool, guest: bool,
                           history: list[dict], user_message: dict, tainted: bool) -> AsyncIterator[str]:
        """Store the turn and yield its last words (moved out of `reply` as is, #1708). Nothing after a yield
        runs if the reply is interrupted there, as before."""
        reply_text = "".join(parts).strip()
        if cut_off:
            reply_text = _cut_to_sentence(reply_text)  # so history never holds a sentence that just stops
        if not reply_text and tool_failed:
            # Stored below like any reply, so a follow-up "yes" to "Shall I try again?" has context.
            reply_text = pick_phrase(TOOL_FAILURES)
            yield reply_text
        if guest:
            if reply_text:  # in RAM only, and apart from the owner's history
                history.append(user_message)
                history.append({"role": "assistant", "content": reply_text})
                del history[:-GUEST_HISTORY_TURNS * 2]
                while history and history[0]["role"] != "user":
                    history.pop(0)
            return
        if not reply_text:
            self._touch()
            return

        # Store text only: thinking blocks are tied to the exact history that produced them,
        # and we trim old turns, so replaying them could be rejected.
        self.history.append(user_message)
        self.history.append({"role": "assistant", "content": reply_text})
        self.last_reply_tainted = tainted
        self._trim()
        self._touch()
        if self.summaries is not None and self.summaries.has_held():
            # The first note waits in RAM until ARVEX has said it keeps notes; the notice joins this reply.
            # Flag and note are written only after the notice was handed on: if the reply is
            # interrupted the generator stops at the yield and nothing is saved.
            try:
                told = await asyncio.wait_for(self.summaries.pending_notice(), 2.0)
            except Exception as exc:
                log.warning("Chat notes notice skipped (%s)", type(exc).__name__)
                told = False
            if told:
                yield " " + SAID_SUMMARY_NOTICE
                await self.summaries.commit_held()
