"""One turn from the backup brain when Claude can't be used."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import AsyncIterator

from ..voiceid import SpeakerCheck
from .fallbacks import SAID_BACKUP
from .local import BACKUP_MAX_TOKENS, BACKUP_PROMPT, BACKUP_TOOLS_PROMPT, SAID_LOCAL_CANT

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before


class BackupReplyMixin:
    """Brain method that answers a turn from the backup brain."""

    async def _backup_reply(self, user_text: str, refusal: str, now: dt.datetime | None, notice: str = SAID_BACKUP,
                            error: Exception | None = None, speaker: SpeakerCheck | None = None,
                            safe_only: bool = False) -> AsyncIterator[str]:
        """One turn from the backup brain: no memory or chat notes, and no tools but the local few (#50).
        Recent turns go along only when
        the backup may see private text (a brain on this PC, or a free cloud Dilshan allowed). If the backup
        fails too, `error` (Claude's own failure) is raised again, or else `refusal` is said. Its reply joins
        the history like any other. `notice` is said before the first word: the cap's once a month, others once
        an hour.

        With local tools on (#50) the first visible character is peeked at: a reply that opens like a call is
        collected and checked, never spoken; plain words stream as before. A call that can't be fixed says
        SAID_LOCAL_CANT and runs nothing."""
        from .. import local_tools, router
        from ..providers import ProviderError

        self.last_brain = ""  # "backup" only once it really answers, not on the refusal or Claude's error (#40)
        when = now or dt.datetime.now()
        told = (notice, when.year, when.month) if notice == SAID_BACKUP else (notice, when.date(), when.hour)
        block = self._local_tool_block()
        system = self._local_system(BACKUP_PROMPT, BACKUP_TOOLS_PROMPT, block)
        messages = self._backup_messages(user_text, system)
        parts: list[str] = []
        head = ""  # held until its first visible character shows whether it is a call (local tools only)
        calling = False
        try:
            async for piece in self.backup.stream(system, messages, BACKUP_MAX_TOKENS):
                if block and not parts:
                    head += piece
                    if calling or not head.strip():
                        continue
                    if local_tools.starts_call(head):
                        calling = True
                        continue
                    piece, head = head, ""
                if not parts and notice and told not in self._backup_told:
                    self._backup_told.add(told)
                    yield notice
                self.last_brain = "backup"
                parts.append(piece)
                yield piece
        except ProviderError as exc:
            log.warning("The backup brain failed (%s)", exc)
            if not parts:
                if error is not None:
                    raise error from None
                yield refusal
            return
        if calling:
            said = await self._local_tool_turn(user_text, system, messages, head, now=when, speaker=speaker,
                                               safe_only=safe_only, seconds=router.seconds())
            if notice and told not in self._backup_told:
                self._backup_told.add(told)
                yield notice
            yield said if said is not None else SAID_LOCAL_CANT
            if said is not None:
                self.last_brain = "backup"
                self.keep_local_ready()
            return
        reply_text = "".join(parts).strip()
        if not reply_text:
            self.last_brain = ""  # only blanks came back, so the refusal or Claude's error is what gets said
            if error is not None:
                raise error
            yield refusal
            return
        self._remember_turn(user_text, reply_text, when)
        if self.backup.kind == "local":
            self.keep_local_ready()
