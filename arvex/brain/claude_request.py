"""Claude's request: the client, the server tools, the request body, a turn's notes and the usage it reports."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from ..guest import GUEST_MAX_TOKENS, guest_schemas
from ..phonecontext import shared_phone_context
from ..vault.redact import REDACTOR
from .chat_turn import NO_TOOLS
from .helpers import _CACHE, _cache_history, _cost_of
from .toolset import ALL, loaded, more_tools_schema, split_tools

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

# Models that accept server-side refusal fallbacks in "default" mode.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_PAUSE_CONTINUES = 3
# Run by Anthropic's servers, never by us; max_uses comes from config (default 3).
WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}
# Reads one page for the user; run by Anthropic's servers, never by us, and only for web addresses
# already in the conversation. The page size is capped so one fetch can't cost much.
WEB_FETCH_TOOL = {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 2,
                  "max_content_tokens": 20000}
_WEB_FETCH_BETA = "web-fetch-2025-09-10"


def create_client(api_key: str):
    from anthropic import AsyncAnthropic

    return AsyncAnthropic(api_key=api_key or None, max_retries=2, timeout=60.0)


class ClaudeRequestMixin:
    """Brain methods that build Claude's request and note what it cost."""

    def _split_enabled(self) -> tuple[list[dict], list[dict]]:
        """The enabled tools as (sent in full, behind `more_tools`); all in full with ARVEX_TOOL_SET=all (#1962)."""
        enabled = [t for t in self.tools.schemas() if self.policy.is_enabled(t["name"])] if self.tools else []
        return (enabled, []) if self.tool_set == ALL else split_tools(enabled)

    def _request(self, messages: list[dict], with_tools: bool = True, guest: bool = False,
                 chat: bool = False) -> dict:
        params: dict = {
            "model": self.model,
            "max_tokens": min(self.max_tokens, GUEST_MAX_TOKENS) if guest else self.max_tokens,
            # Prompt caching (#673): the tools and system prompt, the history up to the last reply,
            # and (top-level) the newest block, so Claude re-reads only this turn. Fewer tokens to read
            # means the first words come sooner, and cached tokens cost a tenth.
            "system": [{"type": "text", "text": self.guest_system if guest else self.system,
                        "cache_control": _CACHE}],
            "messages": _cache_history(messages, len(self.history_for(guest))),
            "cache_control": _CACHE,
        }
        tools: list[dict] = []
        if with_tools and guest and self.tools is not None and len(self.tools):
            enabled = [t for t in self.tools.schemas() if self.policy.is_enabled(t["name"])]
            tools.extend(guest_schemas(enabled, self.guest_tools))
        elif with_tools and self.tools is not None and len(self.tools):
            core, deferred = self._split_enabled()
            tools.extend(core)
            if deferred:  # the same on every turn; what this turn loaded goes last, so the core stays cached
                # Its own breakpoint (the 4th of 4): a turn that loads a tool still reads the core tools from the
                # cache, though the system prompt and history after the loaded schemas are written again.
                tools.append({**more_tools_schema(deferred), "cache_control": _CACHE})
                tools.extend(loaded(deferred, messages))
        paused = self.pause is not None and self.pause.paused
        web = with_tools and not guest and not paused  # a guest gets no web search or fetch
        if web and self._search_active():  # the kill switch stops server-side search too
            tools.append({**WEB_SEARCH_TOOL, "max_uses": self.web_search_max_uses})
        betas: list[str] = []
        if web and self._fetch_active():
            tools.append({**WEB_FETCH_TOOL, "max_uses": self.web_fetch_max_uses})
            betas.append(_WEB_FETCH_BETA)
        if tools:
            params["tools"] = tools
            if chat:  # one call: the tools stay in the cached prompt, but none can be asked for (#1962)
                params["tool_choice"] = NO_TOOLS
        if self.effort:
            params["output_config"] = {"effort": self.effort}
        if self.model in _FALLBACK_MODELS:
            betas.append(_FALLBACK_BETA)
            params["fallbacks"] = "default"
        if betas:
            params["betas"] = betas
        return REDACTOR.scrub_obj(params)  # a saved password never leaves the PC (#371)

    async def _stream_text(self, stream) -> AsyncIterator[str]:
        """The reply's text deltas from one streamed call, noting in `last_turn_calls` its time to the first
        content of any kind (so a call that only asks for a tool counts too); None if nothing came (#1962)."""
        opened = self.monotonic()
        self.last_turn_calls.append(None)
        at = len(self.last_turn_calls) - 1
        async for event in stream:
            kind = getattr(event, "type", "")
            if kind in ("content_block_start", "content_block_delta") and self.last_turn_calls[at] is None:
                self.last_turn_calls[at] = self.monotonic() - opened
            delta = getattr(event, "delta", None)
            if kind == "content_block_delta" and getattr(delta, "type", "") == "text_delta":
                yield delta.text

    async def _turn_notes(self, user_text: str) -> str:
        """The owner's notes for this turn's request (moved out of `reply` as is, #1708)."""
        if self.memory is not None:
            self.memory.begin_turn(user_text)
        self._touch()
        notes = await self._summary_notes() + await self._notes(user_text)
        if self.self_state is not None:
            notes = self.self_state.block() + notes
        notes = shared_phone_context().note(self.user_name) + notes  # city and a count only (#123)
        return notes

    def _log_usage(self, final) -> None:
        """Log and record the tokens one streamed reply used (moved out of `reply` as is, #1708)."""
        from . import claude  # read the ledger there at call time, so a patch on `claude` still applies

        usage = getattr(final, "usage", None)
        if usage is not None:  # shows on the PC whether the prompt cache is working
            counts = [getattr(usage, k, None) for k in ("cache_read_input_tokens", "cache_creation_input_tokens",
                                                         "input_tokens")]
            prompt = sum(c for c in counts if isinstance(c, int))  # the whole prompt Claude read first (#1962)
            log.info("Claude read %s tokens from the cache, wrote %s to it, %s new, prompt %s",
                     *("?" if c is None else c for c in counts), prompt)
            served = getattr(final, "model", None)  # a refusal fallback may have answered instead
            served = served if isinstance(served, str) and served else self.model
            claude.usage_ledger.record_api_usage_soon(served, usage)  # numbers only, for the per-source breakdown
            if self.spend_cap is not None:
                self.spend_cap.note_spent(_cost_of(served, usage))
