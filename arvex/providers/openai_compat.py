"""Any brain that speaks the OpenAI chat API (#167): Ollama, llama.cpp and LM Studio on this PC, or a free
online tier such as Groq. One class, streamed over server-sent events with aiohttp.

The backup brain comes from settings (all blank by default, so nothing changes until Dilshan sets one):

| Setting | Meaning |
| --- | --- |
| `ARVEX_BACKUP_BRAIN_URL` | the API base: `http://127.0.0.1:11434/v1` (Ollama), `https://api.groq.com/openai/v1` |
| `ARVEX_BACKUP_BRAIN_MODEL` | the model name, e.g. `qwen2.5:3b` |
| `ARVEX_BACKUP_BRAIN_KEY` | its API key, if it needs one (never logged) |

A URL on this PC (127.0.0.1, localhost, ::1) is a `local` brain; anything else is `free_cloud`, which never gets
private text by default. Only https is allowed off the PC.

`ARVEX_BACKUP_BRAIN` names a brain on this PC instead of a URL (#168, #169): `ollama` (port 11434, model
`qwen2.5:3b` unless `ARVEX_BACKUP_BRAIN_MODEL` says otherwise), `lmstudio` (port 1234) or `llamacpp` (port 8080;
these two serve whichever model is loaded). `check()` asks the brain which models it has, for `--check` and
"is the backup brain ready?". Beginner steps: docs/LOCAL_BRAIN.md.

Keeping it ready (#222): Ollama unloads a model 5 minutes after its last use, and loading it again on a CPU takes
seconds. With Ollama, `warm()` loads the model and keeps it for `ARVEX_LOCAL_KEEP_ALIVE` (default 60m) after each
use, and `unload()` frees its memory now ("free the GPU"). LM Studio and llama.cpp keep whatever model is loaded.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from urllib.parse import urlparse

import aiohttp

from ..config import _env_str
from .base import FREE_CLOUD, LOCAL, ProviderError, check_messages, collect, private_ok_for  # noqa: F401
from .openai_settings import (  # noqa: F401 (re-exported, so openai_compat.KEEP_ALIVE_ENV, PRESETS etc. still work)
    _KEEP_ALIVE,
    CHECK_TIMEOUT,
    CONNECT_TIMEOUT,
    DEFAULT_KEEP_ALIVE,
    FIRST_TOKEN_TIMEOUT,
    KEEP_ALIVE_ENV,
    LOCAL_HOSTS,
    MAX_REPLY_CHARS,
    NAMES,
    PRESETS,
    TOTAL_TIMEOUT,
    WARM_TIMEOUT,
    _delta,
    check_url,
    keep_alive,
    kind_of,
)

log = logging.getLogger(__name__)


class OpenAICompatProvider:
    def __init__(self, base_url: str, model: str, api_key: str = "", name: str = "",
                 timeout: float = TOTAL_TIMEOUT, preset: str = "") -> None:
        self.base_url = check_url(base_url)
        self.model = model
        self._key = api_key
        self.kind = kind_of(self.base_url)
        self.name = name or f"{urlparse(self.base_url).hostname} {model}"
        self.timeout = timeout
        self.preset = preset

    def __repr__(self) -> str:  # never the key
        return f"OpenAICompatProvider({self.name!r}, kind={self.kind!r})"

    @property
    def private_ok(self) -> bool:
        return private_ok_for(self.kind)

    async def stream(self, system: str, messages: list[dict], max_tokens: int = 1024) -> AsyncIterator[str]:
        body = {"model": self.model, "stream": True, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, *check_messages(messages)]}
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        timeout = aiohttp.ClientTimeout(total=self.timeout, connect=CONNECT_TIMEOUT,
                                        sock_read=FIRST_TOKEN_TIMEOUT)
        size = 0
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(f"{self.base_url}/chat/completions", json=body, headers=headers) as resp:
                    if resp.status != 200:
                        raise ProviderError(f"{self.name} answered {resp.status}")
                    async for raw in resp.content:
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            return
                        text = _delta(data)
                        if text:
                            size += len(text)
                            if size > MAX_REPLY_CHARS:
                                raise ProviderError(f"{self.name} sent too long a reply")
                            yield text
        except ProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            raise ProviderError(f"{self.name} didn't answer ({type(exc).__name__})") from None

    async def complete(self, system: str, messages: list[dict], max_tokens: int = 1024) -> str:
        return await collect(self.stream(system, messages, max_tokens))

    async def check(self) -> tuple[bool, str]:
        """(ready, a short line for the self-check and "is the backup brain ready?"). Never raises."""
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=CHECK_TIMEOUT)) as session:
                async with session.get(f"{self.base_url}/models", headers=headers) as resp:
                    if resp.status in (401, 403):
                        return False, f"{self.name} refused the key. Check ARVEX_BACKUP_BRAIN_KEY."
                    if resp.status != 200:
                        return False, f"{self.name} answered {resp.status}."
                    data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
            if self.kind == LOCAL:
                return False, f"{self.name} isn't running on this PC. Start it, then ask again."
            return False, f"I can't reach {self.name}."
        models = {str(m.get("id")) for m in (data.get("data") or []) if isinstance(m, dict)} \
            if isinstance(data, dict) else set()
        if self.preset in ("lmstudio", "llamacpp"):
            return (True, f"{self.name} is ready.") if models else (False, f"{self.name} has no model loaded.")
        if self.model in models or f"{self.model}:latest" in models:
            return True, f"{self.name} is ready."
        fix = PRESETS[self.preset][2].format(model=self.model) if self.preset in PRESETS else ""
        return False, f"{self.name} doesn't have the model {self.model}. {fix}".strip()

    @property
    def can_hold(self) -> bool:
        """Whether ARVEX can load and unload the model itself (Ollama on this PC)."""
        return self.preset == "ollama" and self.kind == LOCAL

    async def warm(self) -> tuple[bool, str]:
        """Load the model now and keep it for the keep-alive time. Never raises."""
        return await self._hold(keep_alive(), "is ready", "couldn't load")

    async def unload(self) -> tuple[bool, str]:
        """Free the model's memory now; it loads again the next time it's needed. Never raises."""
        return await self._hold("0", "has let go of the model, so its memory is free", "couldn't unload")

    async def _hold(self, keep: str, done: str, failed: str) -> tuple[bool, str]:
        if not self.can_hold:
            return False, f"{self.name} keeps whichever model it has loaded. Load or unload it in {self.name}."
        native = self.base_url.removesuffix("/v1")
        body = {"model": self.model, "keep_alive": keep}  # no prompt: Ollama only loads or unloads the model
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=WARM_TIMEOUT)) as session:
                async with session.post(f"{native}/api/generate", json=body) as resp:
                    await resp.read()
                    if resp.status != 200:
                        return False, f"{self.name} {failed} {self.model} ({resp.status})."
        except (aiohttp.ClientError, TimeoutError, OSError):
            return False, f"{self.name} isn't running on this PC. Start it, then ask again."
        return True, f"{self.name} {done}."


def backup_from_env() -> OpenAICompatProvider | None:
    """The backup brain from `ARVEX_BACKUP_BRAIN` or `ARVEX_BACKUP_BRAIN_*`, or None when it isn't set or the URL
    is not allowed."""
    url, model = _env_str("ARVEX_BACKUP_BRAIN_URL", ""), _env_str("ARVEX_BACKUP_BRAIN_MODEL", "")
    preset = _env_str("ARVEX_BACKUP_BRAIN", "").strip().lower().replace(" ", "").replace(".", "")
    if preset:
        if preset not in PRESETS:
            log.warning("ARVEX_BACKUP_BRAIN must be one of %s; no backup brain.", ", ".join(PRESETS))
            return None
        base, default_model, _ = PRESETS[preset]
        try:
            provider = OpenAICompatProvider(url or base, model or default_model, name=NAMES[preset], preset=preset)
        except ValueError as exc:
            log.warning("ARVEX_BACKUP_BRAIN_URL isn't usable: %s.", exc)
            return None
        log.info("Backup brain: %s (%s).", provider.name, provider.kind)
        return provider
    if not url and not model:
        return None
    if not url or not model:
        log.warning("Set both ARVEX_BACKUP_BRAIN_URL and ARVEX_BACKUP_BRAIN_MODEL to use a backup brain.")
        return None
    try:
        provider = OpenAICompatProvider(url, model, _env_str("ARVEX_BACKUP_BRAIN_KEY", ""))
    except ValueError as exc:
        log.warning("ARVEX_BACKUP_BRAIN_URL isn't usable: %s.", exc)
        return None
    log.info("Backup brain: %s (%s).", provider.name, provider.kind)
    return provider
