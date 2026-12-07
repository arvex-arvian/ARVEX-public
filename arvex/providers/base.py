"""The provider interface (#167). See `arvex/providers/__init__.py`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol

from ..config import _env_bool

CLAUDE, LOCAL, FREE_CLOUD = "claude", "local", "free_cloud"
KINDS = (CLAUDE, LOCAL, FREE_CLOUD)
PRIVATE_ENV = "ARVEX_PRIVATE_TO_FREE_CLOUD"


class ProviderError(Exception):
    """The provider couldn't answer (down, a timeout, a bad reply, no key). The message is short and holds no
    prompt text, key or reply text, so it is safe to log."""


class Provider(Protocol):
    name: str  # for logs and "which brain answered?", e.g. "Claude" or "Ollama qwen2.5:3b"
    kind: str  # one of KINDS

    @property
    def private_ok(self) -> bool:
        """Whether private text (memory, notes, email, screen) may be sent to it."""
        ...

    def stream(self, system: str, messages: list[dict], max_tokens: int = 1024) -> AsyncIterator[str]: ...

    async def complete(self, system: str, messages: list[dict], max_tokens: int = 1024) -> str: ...


def private_ok_for(kind: str) -> bool:
    return kind != FREE_CLOUD or _env_bool(PRIVATE_ENV, False)


def check_messages(messages: list[dict]) -> list[dict]:
    """Plain text turns only, starting with the user. ValueError otherwise, so a caller's mistake shows in tests."""
    if not messages or messages[0].get("role") != "user":
        raise ValueError("messages must start with a user turn")
    for m in messages:
        if m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str):
            raise ValueError("each message needs a role of user or assistant and text content")
    return messages


async def collect(stream: AsyncIterator[str]) -> str:
    return "".join([piece async for piece in stream])
