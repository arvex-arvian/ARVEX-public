"""A fake Ollama for the local model manager tests (#39): a small aiohttp server on 127.0.0.1, no real download."""

from __future__ import annotations

import asyncio
import json
import socket
from types import SimpleNamespace

import pytest
from aiohttp import web

from arvex.skills import SkillContext
from arvex.skills import _local_models_api as api
from arvex.skills.local_models import LocalModelsSkill

GB = 1_000_000_000


class FakeNotifier:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.said = asyncio.Event()

    async def notify(self, text: str) -> None:
        self.lines.append(text)
        self.said.set()


def tags(*models: tuple[str, float, str]) -> list[dict]:
    return [{"name": n, "size": int(size * GB), "digest": d} for n, size, d in models]


@pytest.fixture
async def ollama(monkeypatch):
    """`state.models` is what /api/tags lists; `state.pull_lines` is what /api/pull streams."""
    state = SimpleNamespace(models=tags(("qwen2.5:3b", 1.9, "aaa")), pull_lines=[{"status": "success"}],
                            pulled=[], deleted=[], pull_gate=None, delete_status=200, after_pull=None,
                            tags_status=200)

    async def get_tags(request):
        if state.tags_status != 200:  # an HTML error page, as a broken proxy or server would send
            return web.Response(text="<html>Internal Server Error</html>", status=state.tags_status)
        return web.json_response({"models": state.models})

    async def pull(request):
        body = await request.json()
        state.pulled.append(body["model"])
        resp = web.StreamResponse()
        await resp.prepare(request)
        for i, line in enumerate(state.pull_lines):
            if state.pull_gate is not None and i == len(state.pull_lines) - 1:
                await state.pull_gate.wait()  # the last line waits for the test
            await resp.write((json.dumps(line) + "\n").encode())
        if state.after_pull is not None:
            state.models = state.after_pull
        await resp.write_eof()
        return resp

    async def delete(request):
        body = await request.json()
        if state.delete_status != 200:
            return web.json_response({"error": "model not found"}, status=state.delete_status)
        state.deleted.append(body["model"])
        return web.Response()

    app = web.Application()
    app.router.add_get("/api/tags", get_tags)
    app.router.add_post("/api/pull", pull)
    app.router.add_delete("/api/delete", delete)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    monkeypatch.setattr(api, "BASE", f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}")
    state.free = 100 * GB
    monkeypatch.setattr(api, "free_bytes", lambda where=None: (state.free, "C:"))
    yield state
    if state.pull_gate is not None:
        state.pull_gate.set()
    await runner.cleanup()


def dead_base() -> str:
    """A URL on this PC where nothing listens, as when Ollama isn't installed or running."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


@pytest.fixture
def ollama_down(monkeypatch):
    monkeypatch.setattr(api, "BASE", dead_base())


def backup(model: str = "qwen2.5:3b", can_hold: bool = True) -> SimpleNamespace:
    return SimpleNamespace(model=model, kind="local", can_hold=can_hold, name="Ollama")


def make(backup_brain=None) -> tuple[LocalModelsSkill, SkillContext, FakeNotifier]:
    notifier = FakeNotifier()
    assistant = SimpleNamespace(brain=SimpleNamespace(backup=backup_brain))
    return LocalModelsSkill(), SkillContext(assistant=assistant, notifier=notifier), notifier


async def finished(skill: LocalModelsSkill) -> None:
    """Wait for the background download itself, with a timeout (never a fixed sleep, lesson 19)."""
    await asyncio.wait_for(asyncio.shield(skill._pull), 5)
