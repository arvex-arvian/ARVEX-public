"""The `SpokenConfirmer`'s read-only state and small helpers: the events, the voice lock check and the cancel line.

Moved out of `confirm.py` (#1732) as a base class, so `SpokenConfirmer` keeps every method and property it had.
"""

from __future__ import annotations

import logging
from typing import Any

from .confirm_lines import pick
from .tools.base import Tier, Tool

log = logging.getLogger("arvex.confirm")  # moved code keeps logging under its old name


class ConfirmerBase:
    @property
    def pending(self) -> bool:
        return self._pending

    @property
    def last_result(self) -> str | None:
        """How the last question ended: approved, timeout (silence or no voice), cancelled or busy."""
        return self._last_result

    @property
    def last_line(self) -> str | None:
        """The last cancel line this confirmer spoke. A caller compares it before and after a question to
        know whether a "no" was already said aloud (Escape says nothing)."""
        return self._last_line

    @property
    def current_id(self) -> str | None:
        """The id of the question open now, else None. A closed id is dead for good."""
        return self._current_id

    @property
    def current_tier(self) -> Tier | None:
        """The tier of the question open now, else None."""
        return self._current_tier

    def _emit(self, message: dict) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(message)
        except Exception:  # telling the phones must never change the answer
            log.warning("Confirmation event failed", exc_info=True)

    async def _voice_verdict(self, speaker: Any) -> str:
        """"match" when the lock is off or the yes is Dilshan's voice, "no_match" for a clear other voice, else
        "unsure" (too short, no voiceprint, slow or failed check). Never raises."""
        if not self._lock_on():
            return "match"
        if speaker is None:
            return "unsure"
        try:
            result = await speaker.result()
        except Exception as exc:  # noqa: BLE001 - a failed check is unsure, never a yes
            log.warning("The voice check on a yes failed (%s)", type(exc).__name__)
            return "unsure"
        if result.verdict == "match":
            return "match"
        return "no_match" if result.verdict == "no_match" else "unsure"

    async def _lock_refused(self, tool: Tool, speaker: Any) -> None:
        if self._on_lock_refused is None:
            return
        try:
            result = await speaker.result() if speaker is not None else None
            await self._on_lock_refused(tool, result)
        except Exception as exc:  # noqa: BLE001 - the action stays unrun either way
            log.warning("Couldn't log a voice lock refusal (%s)", type(exc).__name__)

    async def _cancel(self, options: tuple[str, ...]) -> None:
        self._last_line = pick(options, self._last_line)
        await self.io.say(self._last_line)
