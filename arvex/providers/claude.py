"""The Claude API as a provider (#167): text in, text out, no tools. Each call's cost goes to the usage ledger."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from ..usage import WORK, UsageLedger
from ..usage import ledger as default_ledger
from ..vault.redact import REDACTOR
from .base import CLAUDE, ProviderError, check_messages, collect

log = logging.getLogger(__name__)


class ClaudeProvider:
    kind = CLAUDE
    private_ok = True

    def __init__(self, client, model: str, ledger: UsageLedger = default_ledger, job_kind: str = WORK) -> None:
        self.client = client
        self.model = model
        self.name = "Claude"
        self.ledger = ledger
        self.job_kind = job_kind

    async def stream(self, system: str, messages: list[dict], max_tokens: int = 1024) -> AsyncIterator[str]:
        check_messages(messages)
        request = REDACTOR.scrub_obj({"model": self.model, "system": system, "max_tokens": max_tokens,
                                      "messages": messages})
        try:
            async with self.client.beta.messages.stream(**request) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
        except ProviderError:
            raise
        except Exception as exc:  # anthropic errors, a dropped connection: never the prompt in the message
            raise ProviderError(f"Claude didn't answer ({type(exc).__name__})") from None
        usage = getattr(final, "usage", None)
        if usage is not None:
            self.ledger.record_api_usage_soon(self.model, usage, self.job_kind)

    async def complete(self, system: str, messages: list[dict], max_tokens: int = 1024) -> str:
        return await collect(self.stream(system, messages, max_tokens))
