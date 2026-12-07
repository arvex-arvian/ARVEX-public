"""Settings for the OpenAI-compatible backup brain (#167, #168, #222): timeouts, the presets for brains on this
PC, the URL checks, the Ollama keep-alive and the parser for one streamed chunk. The provider itself and the
settings table are in `openai_compat.py`, which re-exports these names.
"""

from __future__ import annotations

import json
import logging
import re
from urllib.parse import urlparse

from ..config import _env_str
from .base import FREE_CLOUD, LOCAL, ProviderError

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 5.0
FIRST_TOKEN_TIMEOUT = 30.0  # a local model on a CPU can take a while to load
TOTAL_TIMEOUT = 120.0
MAX_REPLY_CHARS = 20_000
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
CHECK_TIMEOUT = 5.0
WARM_TIMEOUT = 120.0  # loading a 3B model from disk on a CPU
KEEP_ALIVE_ENV = "ARVEX_LOCAL_KEEP_ALIVE"
DEFAULT_KEEP_ALIVE = "60m"
_KEEP_ALIVE = re.compile(r"^(?:-1|0|\d{1,4}[smh])$")
# name: (base URL, default model, a beginner's fix when the model is missing; "" = the server picks the model)
PRESETS = {
    "ollama": ("http://127.0.0.1:11434/v1", "qwen2.5:3b", "Run: ollama pull {model}"),
    "lmstudio": ("http://127.0.0.1:1234/v1", "local-model", "Load a model in LM Studio's Developer tab"),
    "llamacpp": ("http://127.0.0.1:8080/v1", "local-model", "Start llama-server with a model"),
}
NAMES = {"ollama": "Ollama", "lmstudio": "LM Studio", "llamacpp": "llama.cpp"}


def kind_of(base_url: str) -> str:
    return LOCAL if (urlparse(base_url).hostname or "") in LOCAL_HOSTS else FREE_CLOUD


def check_url(base_url: str) -> str:
    """The base URL without a trailing slash. ValueError for anything but http on this PC or https."""
    parts = urlparse(base_url.strip())
    if not parts.hostname or parts.username or parts.password:
        raise ValueError("the brain URL needs a host and no user name or password in it")
    if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS):
        return base_url.strip().rstrip("/")
    raise ValueError("the brain URL must be https, or http on this PC")


def keep_alive() -> str:
    """`ARVEX_LOCAL_KEEP_ALIVE`: how long Ollama keeps the model after each use, like 60m, 2h or -1 (always)."""
    raw = _env_str(KEEP_ALIVE_ENV, "").strip().lower()
    if not raw:
        return DEFAULT_KEEP_ALIVE
    if _KEEP_ALIVE.match(raw):
        return raw
    log.warning("%s must look like 60m, 2h or -1; using %s.", KEEP_ALIVE_ENV, DEFAULT_KEEP_ALIVE)
    return DEFAULT_KEEP_ALIVE


def _delta(data: str) -> str:
    """The text in one streamed chunk, or '' for a chunk without any (role, finish, usage)."""
    try:
        chunk = json.loads(data)
        choices = chunk.get("choices") or []
        content = (choices[0].get("delta") or {}).get("content") if choices else None
    except (ValueError, AttributeError, TypeError, IndexError):
        raise ProviderError("the brain sent a reply in an unknown format") from None
    return content if isinstance(content, str) else ""
