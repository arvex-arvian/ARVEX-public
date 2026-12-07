"""A small client for Ollama's own API, for the local model manager (#39). No shell commands.

It only ever talks to Ollama on this PC: `BASE` is fixed, and neither `OLLAMA_HOST` nor the backup brain URL is
read. API reference: github.com/ollama/ollama/blob/main/docs/api.md.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import aiohttp

BASE = "http://127.0.0.1:11434"
LIST_TIMEOUT = 3.0
DELETE_TIMEOUT = 4.0  # the yes/no answer is given 5 s in all
CONNECT_TIMEOUT = 3.0
STALL_TIMEOUT = 120.0  # a download with no news from Ollama for this long has stalled
MAX_REASON = 120  # characters of Ollama's own error that are spoken
STALLED = "Ollama stopped sending anything for two minutes"
STOPPED = "Ollama stopped before it finished"


class OllamaError(Exception):
    """Ollama refused or stopped. `str()` is a short reason ARVEX can say."""


class OllamaDown(OllamaError):
    """Ollama isn't installed or isn't running (connection refused or timed out)."""

    def __init__(self) -> None:
        super().__init__("Ollama isn't running")


@dataclass(frozen=True)
class Model:
    name: str
    size: int  # bytes on disk
    digest: str


def _reason(data: object, status: int) -> str:
    error = data.get("error") if isinstance(data, dict) else None
    text = " ".join(str(error).split())[:MAX_REASON] if error else f"Ollama answered {status}"
    return text.rstrip(".")


async def list_models() -> list[Model]:
    """GET /api/tags: every model Ollama has, in name order."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=LIST_TIMEOUT)) as session:
            async with session.get(f"{BASE}/api/tags") as resp:
                body = await resp.read()
                if resp.status != 200:  # before the body is read as JSON: a 500 page is not "Ollama isn't running"
                    raise OllamaError(_reason(_json(body), resp.status))
                data = _json(body)
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        raise OllamaDown() from None
    found = data.get("models") if isinstance(data, dict) else None
    models = [Model(str(m["name"]), m["size"] if isinstance(m.get("size"), int) else 0, str(m.get("digest", "")))
              for m in found or [] if isinstance(m, dict) and m.get("name")]
    return sorted(models, key=lambda m: m.name)


async def pull(name: str) -> AsyncIterator[dict]:
    """POST /api/pull, streamed: each progress line Ollama sends. Ends after {"status": "success"}.

    Raises OllamaDown if Ollama can't be reached or goes quiet for STALL_TIMEOUT, and OllamaError with its reason
    if it refuses or the stream ends without success.
    """
    timeout = aiohttp.ClientTimeout(total=None, connect=CONNECT_TIMEOUT, sock_read=STALL_TIMEOUT)
    answered = False
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(f"{BASE}/api/pull", json={"model": name, "stream": True}) as resp:
                answered = True
                if resp.status != 200:
                    raise OllamaError(_reason(_json(await resp.read()), resp.status))
                async for raw in resp.content:
                    line = _json(raw)
                    if not isinstance(line, dict):
                        continue
                    if line.get("error"):
                        raise OllamaError(_reason(line, resp.status))
                    yield line
                    if line.get("status") == "success":
                        return
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        if not answered:
            raise OllamaDown() from None
        if isinstance(exc, asyncio.TimeoutError):  # aiohttp's read timeouts are TimeoutErrors too
            raise OllamaError(STALLED) from None
        raise OllamaError(STOPPED) from None
    raise OllamaError(STOPPED)


async def delete(name: str) -> None:
    """DELETE /api/delete. Raises OllamaDown or OllamaError (for example, the model isn't there)."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=DELETE_TIMEOUT)) as session:
            async with session.delete(f"{BASE}/api/delete", json={"model": name}) as resp:
                body = await resp.read()
                if resp.status != 200:
                    raise OllamaError(_reason(_json(body), resp.status))
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
        raise OllamaDown() from None


def _json(raw: bytes) -> object:
    try:
        return json.loads(raw.decode("utf-8", errors="replace") or "null")
    except ValueError:
        return None


def models_dir() -> Path:
    """Where Ollama keeps its models: OLLAMA_MODELS if ARVEX can see it, else %USERPROFILE%\\.ollama\\models."""
    found = os.environ.get("OLLAMA_MODELS", "").strip()
    return Path(found) if found else Path.home() / ".ollama" / "models"


def free_bytes(where: Path | None = None) -> tuple[int, str]:
    """(free bytes, the drive's spoken name) for the models folder, or its nearest folder that exists. Blocking:
    run it with asyncio.to_thread. Raises OSError."""
    path = where or models_dir()
    while not path.exists() and path.parent != path:
        path = path.parent
    drive = path.drive or "this disk"
    return shutil.disk_usage(path).free, drive
