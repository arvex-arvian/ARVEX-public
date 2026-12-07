"""The local brain: local-first answers, its tool calls and what it is given to read.

Split (#1708): the tool turn (`LocalToolTurnMixin`, its lines and limits) lives in `local_toolturn.py`;
`LocalBrainMixin` inherits it, and the names are re-exported here.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os

from ..local_persona import LOCAL_PERSONA, local_prompt
from ..vault.redact import REDACTOR
from ..voiceid import SpeakerCheck
from .helpers import _text_of
from .local_toolturn import (  # noqa: F401  (re-exported, so `local.<name>` keeps working)
    LOCAL_RESULT_CHARS,
    LOCAL_WORDS_MAX_TOKENS,
    SAID_LOCAL_PAUSED,
    LocalToolTurnMixin,
    ToolOutcome,
)

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

# The backup brain (#167) answers when Claude can't be used (the monthly cap, #223): text only, no tools, unless
# local tools (#50) are on.
# The shared persona (#51), then the no-tools line. `local_prompt` fills in the name and the reply length.
BACKUP_PROMPT = (LOCAL_PERSONA + " You have no tools this turn, so you can't act on the PC, read email or search "
                 "the web; if asked, say so plainly.")
# With local tools on (#50) the backup may use the few safe tools in the block that follows, and nothing else.
BACKUP_TOOLS_PROMPT = (LOCAL_PERSONA + " You may use only the tools listed below. You can't act on the PC in other "
                       "ways, read email or search the web; if asked, say so plainly.")
# The local brain's call was still wrong after one repair try, so nothing ran and Claude can't answer either.
SAID_LOCAL_CANT = "I can't do that right now. My built-in commands still work."
BACKUP_HISTORY_TURNS = 6
BACKUP_MAX_TOKENS = 400
# Fit the conversation into the backup brain's memory (#219). Ollama's default context is 2048 tokens; the prompt,
# the reply room and the recent turns must all fit, or the model silently forgets the start (the system prompt).
CONTEXT_ENV = "ARVEX_LOCAL_CONTEXT"
DEFAULT_CONTEXT_TOKENS = 2048
CHARS_PER_TOKEN = 3  # cautious: English is nearer 4, but numbers and names take more
MAX_TURN_CHARS = 800  # one long earlier answer is cut, so it can't crowd out the rest


def _context_chars() -> int:
    """`ARVEX_LOCAL_CONTEXT` (the backup brain's context in tokens, 1024 to 131072) as characters."""
    raw = os.environ.get(CONTEXT_ENV, "").strip()
    try:
        tokens = int(raw) if raw else DEFAULT_CONTEXT_TOKENS
    except ValueError:
        tokens = DEFAULT_CONTEXT_TOKENS
    if not 1024 <= tokens <= 131072:
        tokens = DEFAULT_CONTEXT_TOKENS
    return tokens * CHARS_PER_TOKEN


class LocalBrainMixin(LocalToolTurnMixin):
    """Brain methods for the backup brain on this PC and local-first answers."""

    def _backup_on(self) -> bool:
        """A backup brain is set and "free models" is on (#963): "turn off free models" stops it answering too."""
        if self.backup is None:
            return False
        from ..sources import switches
        from ..usage import FREE

        try:
            return switches().is_on(FREE)
        except Exception as exc:  # noqa: BLE001 - an unreadable switch file never takes the backup away
            log.warning("The brain sources couldn't be read (%s); the backup brain stays on", type(exc).__name__)
            return True

    def claude_skipped(self) -> bool:
        """True when an owner's turn wouldn't go to Claude first: local-first mode, or Claude failed a moment ago
        (#170). The command router (#926) then keeps to its local pass."""
        return self._backup_on() and (self.local_first or self.monotonic() < self._claude_retry_at)

    def _backup_messages(self, user_text: str, system: str = "") -> list[dict]:
        """Recent turns as plain text (only when the backup may see private text), then this question, cut to
        fit the backup brain's context (#219): the newest turns that fit are kept, oldest dropped first."""
        budget = _context_chars() - len(system) - BACKUP_MAX_TOKENS * CHARS_PER_TOKEN
        question = REDACTOR.scrub(user_text)
        if len(question) > max(budget, MAX_TURN_CHARS):  # a pasted wall of text: keep its start
            question = question[:max(budget, MAX_TURN_CHARS)].rstrip() + " ..."
        budget -= len(question)
        recent: list[dict] = []
        if self.backup.private_ok:
            for m in reversed(self.history[-BACKUP_HISTORY_TURNS * 2:]):
                text = _text_of(m.get("content"))
                if not text:
                    continue
                if len(text) > MAX_TURN_CHARS:
                    text = text[:MAX_TURN_CHARS].rstrip() + " ..."
                if len(text) > budget:
                    break
                budget -= len(text)
                recent.insert(0, {"role": m["role"], "content": text})
            while recent and recent[0]["role"] != "user":
                recent.pop(0)
        return [*recent, {"role": "user", "content": question}]

    def set_local_first(self, on: bool) -> bool:
        """Turn local first on or off for the next turn (#47). On only with a local backup brain, as at start.
        Returns what now applies."""
        self.local_first = on and self.backup is not None and self.backup.kind == "local"
        if self.local_first:
            self.keep_local_ready()
        return self.local_first

    def keep_local_ready(self) -> None:
        """Ask Ollama to keep the model loaded for the keep-alive time (#222), in the background: at start-up with
        local first on, and after each local answer, so the next one doesn't wait for the model to load."""
        backup = self.backup
        if backup is None or not getattr(backup, "can_hold", False) or not self._backup_on():
            return
        if self._warming is not None and not self._warming.done():
            return
        try:
            self._warming = asyncio.get_running_loop().create_task(self._warm(backup), name="arvex-local-warm")
        except RuntimeError:
            return  # no running loop (a test calling this directly)

    @staticmethod
    async def _warm(backup) -> None:
        ok, line = await backup.warm()
        if ok:
            log.info("Local brain: %s", line)
        else:
            log.warning("Local brain: %s", line)

    def _local_tool_block(self) -> str:
        """The tools part of a local brain's prompt (#50), or '' when it gets none: local tools off, no tools,
        or a backup that isn't on this PC (a free cloud brain never gets tools)."""
        if self.backup is None or self.backup.kind != "local" or self.tools is None:
            return ""
        from .. import local_tools

        return local_tools.tool_block(self.tools, self.policy) if local_tools.enabled() else ""

    def _local_system(self, plain: str, with_tools: str, block: str) -> str:
        """A local brain's system prompt: `plain`, or `with_tools` and the tool block when it has tools."""
        if not block:
            return local_prompt(plain, self.user_name, self._reply_level())
        return local_prompt(with_tools, self.user_name, self._reply_level()) + "\n\n" + block

    async def _local_first_reply(self, user_text: str, now: dt.datetime | None,
                                 speaker: SpeakerCheck | None = None, safe_only: bool = False) -> str | None:
        """The local brain's whole answer to an easy question, or None so Claude answers instead. The answer is
        collected before a word is said, so a pass, a hedge, an error or a slow brain costs only the wait. With
        local tools on (#50) a checked call runs instead; a call that can't be fixed hands over to Claude."""
        from .. import local_tools, router
        from ..providers import ProviderError
        from ..providers.base import collect

        block = self._local_tool_block()
        picked = router.route(user_text, local_tools=bool(block))
        if not picked.local:
            log.debug("Local first: Claude answers (%s)", picked.reason)
            return None
        system = self._local_system(router.LOCAL_FIRST_PROMPT, router.LOCAL_FIRST_TOOLS_PROMPT, block)
        messages = self._backup_messages(user_text, system)
        deadline = self.monotonic() + router.seconds()  # the proposal and the repair share it
        try:
            reply_text = await asyncio.wait_for(collect(self.backup.stream(system, messages, BACKUP_MAX_TOKENS)),
                                                timeout=router.seconds())
        except (ProviderError, asyncio.TimeoutError) as exc:
            log.info("Local first: the local brain didn't answer (%s); Claude answers", type(exc).__name__)
            return None
        if block and local_tools.parse(reply_text).text is None:
            reply_text = await self._local_tool_turn(user_text, system, messages, reply_text, now=now,
                                                     speaker=speaker, safe_only=safe_only,
                                                     seconds=deadline - self.monotonic())
            if reply_text is None:
                log.info("Local first: the local brain's call didn't pass the check; Claude answers")
                return None
        elif router.passed(reply_text):
            log.info("Local first: the local brain passed; Claude answers")
            return None
        else:
            reply_text = reply_text.strip()
            self._remember_turn(user_text, reply_text, now or dt.datetime.now())
        self.keep_local_ready()
        self.turns_by_brain["local"] += 1
        self.last_brain = "local"
        log.info("Turns this run: local brain %(local)s, Claude %(claude)s", self.turns_by_brain)
        return reply_text
