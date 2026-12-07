"""The Claude provider: the request, the streamed reply and the client."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import AsyncIterator

from ..language import EN
from ..usage import ledger as usage_ledger  # noqa: F401  (`_log_usage` reads it here, so a patch here applies)
from ..voiceid import SpeakerCheck
from .claude_finish import ClaudeFinishMixin
from .claude_request import (  # noqa: F401  (moved there in #1708; re-exported so `claude.<name>` keeps working)
    _FALLBACK_BETA,
    _FALLBACK_MODELS,
    _WEB_FETCH_BETA,
    MAX_PAUSE_CONTINUES,
    WEB_FETCH_TOOL,
    WEB_SEARCH_TOOL,
    ClaudeRequestMixin,
    create_client,
)
from .fallbacks import (
    RETRY_CLAUDE_KEY_SECONDS,
    RETRY_CLAUDE_SECONDS,
    SAID_BOTH_DOWN,
    SAID_CLAUDE_DOWN,
    SAID_NO_KEY,
    _key_or_credit,
    claude_unavailable,
)
from .helpers import _error_result, _split_tail
from .phrases import BRIEF_NOTE, REFUSAL_REPLY, TOOL_FILLERS, pick_phrase, voice_lock_line

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before


class ClaudeMixin(ClaudeRequestMixin, ClaudeFinishMixin):
    """Brain methods that ask Claude and stream its reply."""

    async def reply(self, user_text: str, now: dt.datetime | None = None,
                    safe_only: bool = False, speaker: SpeakerCheck | None = None,
                    guest: bool = False, brief: bool = False) -> AsyncIterator[str]:
        """Stream ARVEX's reply as text deltas. The turn is added to history only if it completes.

        `brief`: a phone Shortcut reads the answer out (#191), so this turn only is asked to be short.

        `safe_only`: speech to text wasn't sure of `user_text`, so only SAFE tools may run this turn (#680).
        `speaker` is this turn's voice lock check. It is awaited only when a tool call needs it, and
        nothing about it goes into the prompt.
        `guest` (#132): the guest prompt, the guest tools only, its own short history, and no memory, chat
        notes or live settings. Nothing from the turn reaches memory, summaries or the owner's history.
        """
        self._lock_refusal = None
        self.last_turn_tools, self.last_turn_calls, self.last_turn_kind = [], [], None
        if self.client is None:  # no Claude key (#218): the backup brain answers, or the built-in commands only
            if self._backup_on() and not guest:
                async for piece in self._backup_reply(user_text, SAID_NO_KEY, now, notice="", speaker=speaker,
                                                      safe_only=safe_only):
                    yield piece
            else:
                yield SAID_NO_KEY
            return
        # "Turn off free models" holds here too. The local prompt is English only, so Sinhala skips it (#73, #296).
        if self.local_first and not guest and self._backup_on() and self._language() == EN:
            local_text = await self._local_first_reply(user_text, now, speaker, safe_only)
            if local_text is not None:
                yield local_text
                return
        if self.spend_cap is not None:
            allowed, line = await self.spend_cap.before_turn()
            if not allowed and self._backup_on() and not guest:
                async for piece in self._backup_reply(user_text, line, now, speaker=speaker, safe_only=safe_only):
                    yield piece
                return
            if line:
                yield line + " "
            if not allowed:
                return
        if not guest and self._backup_on() and self.monotonic() < self._claude_retry_at:
            # Claude failed a moment ago: don't make Dilshan wait for it to time out again (#170).
            async for piece in self._backup_reply(user_text, SAID_BOTH_DOWN, now, notice=SAID_CLAUDE_DOWN,
                                                  speaker=speaker, safe_only=safe_only):
                yield piece
            return
        if self.local_first and not guest:
            self.turns_by_brain["claude"] += 1
            log.info("Turns this run: local brain %(local)s, Claude %(claude)s", self.turns_by_brain)
        self.last_brain, stamp = "claude", (now or dt.datetime.now()).strftime("%A %d %B %Y, %H:%M")  # #40
        notes = ""
        if not guest:
            notes = await self._turn_notes(user_text)
        if brief:
            notes = BRIEF_NOTE + notes  # this turn's request only, never stored
        history = self.history_for(guest)
        user_message = {"role": "user", "content": f"[{stamp}] {user_text}"}
        # The notes go in this turn's request only, so the system prompt (and its cache) stays the same
        # and the stored history holds just what was said.
        sent_message = {"role": "user", "content": f"[{stamp}] {notes}{user_text}"}
        turn_messages = [*history, sent_message]

        parts: list[str] = []
        self.sources = []
        pauses = 0
        calls = 0
        tainted = False  # outside text was read this turn; a local, so the next turn starts clean
        filler_used = False
        last_filler: str | None = None
        tool_failed = False
        refusal_told = False
        cut_off = False
        chat = self._chat_turn(user_text, safe_only, guest)  # one call with no tool choice (#1962)
        self.last_turn_kind = "chat" if chat else "tools"
        while True:
            last = calls >= self.max_tool_calls
            request = self._request(turn_messages, with_tools=not last, guest=guest, chat=chat)
            tail = ""  # a word still being written: spoken once the next piece shows it is whole
            try:
                async with self.client.beta.messages.stream(**request) as stream:
                    async for text in self._stream_text(stream):
                        text, tail = _split_tail(tail + text)
                        if text:
                            parts.append(text)
                            yield text
                    final = await stream.get_final_message()
            except Exception as exc:
                # Claude down, out of credit or refusing the key before saying a word: the backup answers.
                if parts or tail or calls or pauses or guest or not self._backup_on() or not claude_unavailable(exc):
                    raise
                wait = RETRY_CLAUDE_KEY_SECONDS if _key_or_credit(exc) else RETRY_CLAUDE_SECONDS
                self._claude_retry_at = self.monotonic() + wait
                log.warning("Claude is unavailable (%s); the backup brain answers for the next %.0f s",
                            type(exc).__name__, wait)
                async for piece in self._backup_reply(user_text, "", now, notice=SAID_CLAUDE_DOWN, error=exc,
                                                      speaker=speaker, safe_only=safe_only):
                    yield piece
                return
            if final.stop_reason == "max_tokens":
                cut_off = True  # the last word may be half written: it is dropped, never spoken
                log.warning("Claude stopped at %s; the reply is cut back to whole words", final.stop_reason)
            elif tail:
                parts.append(tail)
                yield tail
            self._log_usage(final)

            if final.stop_reason == "refusal":
                log.info("Request declined (%s)", getattr(final, "stop_details", None))
                if not "".join(parts).strip():
                    yield REFUSAL_REPLY
                # Leave declined turns out of the history so they don't colour later replies.
                if not guest:
                    self._touch()
                return
            content = getattr(final, "content", None) or []
            self._collect_sources(content)
            if any(getattr(b, "type", "") == "web_fetch_tool_result" for b in content):
                tainted = True  # page text is in the context now: any action after it needs a yes
            if final.stop_reason == "pause_turn" and pauses < MAX_PAUSE_CONTINUES:
                # The server paused a long search turn: send it back as it is to carry on.
                pauses += 1
                turn_messages.append({"role": "assistant", "content": list(content)})
                continue
            blocks = [b for b in content if getattr(b, "type", "") == "tool_use"]
            if final.stop_reason != "tool_use" or not blocks or last:
                break

            # Tool blocks live in this turn's messages only; the stored history stays text.
            turn_messages.append({"role": "assistant", "content": list(content)})
            results = []
            for block in blocks:
                if calls >= self.max_tool_calls:
                    results.append(_error_result(block, "tool call limit reached"))
                    continue
                calls += 1
                task = asyncio.ensure_future(self._run_tool(block, user_text, tainted, safe_only, speaker, guest))
                try:
                    if not filler_used and not parts and not self._asks_first(block, tainted):  # (#1963)
                        done, _ = await asyncio.wait({task}, timeout=self.tool_filler_delay)
                        if not done:
                            filler_used = True
                            last_filler = pick_phrase(TOOL_FILLERS, last_filler)
                            yield last_filler + " "
                    result, read_outside = await task
                    results.append(result)
                    tool_failed = tool_failed or bool(result.get("is_error"))
                    tainted = tainted or read_outside
                finally:
                    if not task.done():
                        task.cancel()
            turn_messages.append({"role": "user", "content": results})
            if self._lock_refusal is not None and not refusal_told:
                # One fixed line per turn, said by us, so Claude doesn't have to (and can't make one up).
                refusal_told = True
                line = voice_lock_line(self.policy, self._lock_refusal, self.user_name) + " "
                parts.append(line)
                yield line

        async for piece in self._finish_turn(parts, cut_off, tool_failed, guest, history, user_message, tainted):
            yield piece
