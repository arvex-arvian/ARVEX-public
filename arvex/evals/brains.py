"""Which brain to grade (#26), built the way ARVEX builds it, and a quick check that it can answer.

Claude uses the same key and model as live chat (`ANTHROPIC_API_KEY`, `ARVEX_MODEL`). Ollama and LM Studio use
their presets on this PC. Groq and Gemini have no settings of their own: they are the backup brain set in
`ARVEX_BACKUP_BRAIN_URL`, `_MODEL` and `_KEY`, and the URL must be theirs. `backup` is whatever backup is set.
Keys are read from the environment or `.env` and never printed.
"""

from __future__ import annotations

from urllib.parse import urlparse

from ..config import Settings
from ..providers.base import CLAUDE
from ..providers.claude import ClaudeProvider
from ..providers.openai_compat import NAMES, PRESETS, OpenAICompatProvider, backup_from_env

BRAINS = ("claude", "ollama", "lmstudio", "groq", "gemini", "backup")
CLOUD_HOSTS = {"groq": "api.groq.com", "gemini": "generativelanguage.googleapis.com"}


class BrainUnavailable(Exception):
    """The brain can't be used. The message is one line, safe to print."""


def _claude(settings: Settings, model: str):
    if not settings.anthropic_api_key:
        raise BrainUnavailable("ANTHROPIC_API_KEY is not set. Put it in .env to grade Claude.")
    from ..brain.claude_request import create_client

    return ClaudeProvider(create_client(settings.anthropic_api_key), model or settings.model)


def _local(brain: str, model: str):
    configured = backup_from_env()
    if configured is not None and configured.preset == brain:  # ARVEX's own backup: its URL and model
        return _with_model(configured, model)
    base, default_model, _ = PRESETS[brain]
    return OpenAICompatProvider(base, model or default_model, name=NAMES[brain], preset=brain)


def _cloud(brain: str, model: str):
    configured = backup_from_env()
    host = CLOUD_HOSTS.get(brain)
    if configured is None or (host and urlparse(configured.base_url).hostname != host):
        need = f" for {brain}" if host else ""
        raise BrainUnavailable(f"Set ARVEX_BACKUP_BRAIN_URL, _MODEL and _KEY{need} to grade that brain.")
    return _with_model(configured, model)


def _with_model(provider: OpenAICompatProvider, model: str) -> OpenAICompatProvider:
    """The configured brain, asked for `model` instead when one is given (its URL and key stay)."""
    if model:
        if provider.name.endswith(f" {provider.model}"):
            provider.name = provider.name[:-len(provider.model)] + model
        provider.model = model
    return provider


def make(brain: str, model: str = "", settings: Settings | None = None):
    """The provider for `brain`. BrainUnavailable when it isn't set up."""
    if brain not in BRAINS:
        raise BrainUnavailable(f"Unknown brain {brain!r}; pick one of {', '.join(BRAINS)}.")
    settings = settings or Settings.from_env()  # also reads .env into the environment
    if brain == "claude":
        return _claude(settings, model)
    if brain in PRESETS:
        return _local(brain, model)
    return _cloud(brain, model)


async def ready(provider) -> tuple[bool, str]:
    """(usable, a one-line reason). Never raises. Claude was checked for a key in `make`; its first case shows
    whether the key works. An Ollama brain is loaded first, so loading isn't counted as thinking time."""
    if provider.kind == CLAUDE:
        return True, f"{provider.name} {provider.model}"
    try:
        ok, line = await provider.check()
        if ok and getattr(provider, "can_hold", False):
            ok, line = await provider.warm()
    except Exception as exc:  # noqa: BLE001 - a pre-flight never shows a traceback
        return False, f"{provider.name} couldn't be checked ({type(exc).__name__})."
    return ok, line
