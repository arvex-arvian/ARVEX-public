"""#222: keep the local model loaded, and let go of it by voice ("free the GPU"). Ollama only."""

import asyncio
import datetime as dt
import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

from arvex.brain import Brain
from arvex.providers import openai_compat
from arvex.providers.openai_compat import OpenAICompatProvider, keep_alive
from arvex.skills import SkillContext, run_skill
from arvex.skills.backup_brain import BackupBrainSkill

from .fakes import FakeClient
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 10, 28, 9, 30)


@pytest.fixture
async def ollama():
    state = SimpleNamespace(bodies=[], status=200)

    async def generate(request):
        state.bodies.append(await request.json())
        return web.json_response({"done": True}, status=state.status)

    app = web.Application()
    app.router.add_post("/api/generate", generate)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    state.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1"
    yield state
    await runner.cleanup()


def provider(url, preset="ollama"):
    return OpenAICompatProvider(url, "qwen2.5:3b", name="Ollama", preset=preset)


async def test_warm_loads_the_model_with_the_keep_alive(ollama, monkeypatch):
    monkeypatch.delenv(openai_compat.KEEP_ALIVE_ENV, raising=False)
    ok, line = await provider(ollama.url).warm()
    assert ok and line == "Ollama is ready."
    assert ollama.bodies == [{"model": "qwen2.5:3b", "keep_alive": "60m"}]  # no prompt: nothing is generated


async def test_unload_frees_the_memory(ollama):
    ok, line = await provider(ollama.url).unload()
    assert ok and "memory is free" in line
    assert ollama.bodies == [{"model": "qwen2.5:3b", "keep_alive": "0"}]


async def test_warm_reports_a_missing_model(ollama):
    ollama.status = 404
    ok, line = await provider(ollama.url).warm()
    assert not ok and "(404)" in line


async def test_warm_when_ollama_is_not_running():
    ok, line = await provider("http://127.0.0.1:9/v1").warm()
    assert not ok and "isn't running" in line


async def test_lm_studio_and_cloud_brains_are_left_alone(ollama):
    lm = provider(ollama.url, preset="lmstudio")
    assert not lm.can_hold
    ok, line = await lm.unload()
    assert not ok and "keeps whichever model" in line and ollama.bodies == []
    assert not OpenAICompatProvider("https://api.groq.com/openai/v1", "m", "k", preset="ollama").can_hold


@pytest.mark.parametrize("raw, want", [("", "60m"), ("2h", "2h"), ("-1", "-1"), ("30M", "30m"), ("soon", "60m"),
                                       ("5 minutes", "60m")])
def test_keep_alive_setting(monkeypatch, raw, want):
    monkeypatch.setenv(openai_compat.KEEP_ALIVE_ENV, raw)
    assert keep_alive() == want


# ---------------------------------------------------------------- the brain


class Holding(FakeProvider):
    can_hold = True

    def __init__(self, *replies, **kw):
        super().__init__(*replies, **kw)
        self.warmed = 0

    async def warm(self):
        self.warmed += 1
        return True, "Ollama is ready."


async def test_a_local_answer_keeps_the_model_loaded():
    local = Holding("Paris.")
    brain = Brain(FakeClient([]), model="m", backup=local, local_first=True)
    out = "".join([p async for p in brain.reply("what is the capital of France?", now=NOW)])
    assert out == "Paris."
    await asyncio.sleep(0)
    await brain._warming
    assert local.warmed == 1
    await brain.close()


async def test_a_backup_answer_from_the_local_brain_keeps_it_loaded_too():
    local = Holding("Hello.")
    brain = Brain(None, model="m", backup=local)
    "".join([p async for p in brain.reply("Hi", now=NOW)])
    await brain._warming
    assert local.warmed == 1


async def test_warming_never_runs_twice_at_once_and_failures_are_only_logged(caplog):
    class Slow(Holding):
        async def warm(self):
            self.warmed += 1
            await asyncio.sleep(0.05)
            return False, "Ollama isn't running on this PC. Start it, then ask again."

    local = Slow()
    brain = Brain(FakeClient([]), model="m", backup=local, local_first=True)
    brain.keep_local_ready()
    brain.keep_local_ready()
    with caplog.at_level(logging.WARNING):
        await brain._warming
    assert local.warmed == 1 and "isn't running" in caplog.text


def test_no_warming_without_a_holdable_brain():
    brain = Brain(FakeClient([]), model="m", backup=FakeProvider("x"), local_first=True)
    brain.keep_local_ready()
    assert brain._warming is None


# ---------------------------------------------------------------- by voice


def ask(backup, text):
    ctx = SkillContext(assistant=SimpleNamespace(brain=SimpleNamespace(backup=backup)))
    skill = BackupBrainSkill()
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, ctx, request)]

    return asyncio.run(go())


@pytest.mark.parametrize("text, want", [("free the GPU", "unload"), ("ARVEX, free up the GPU", "unload"),
                                        ("unload the local model", "unload"), ("free the RAM from the local brain",
                                                                               "unload"),
                                        ("load the local brain", "load"), ("warm up the backup brain", "load"),
                                        ("get the local model ready", "load")])
def test_voice_phrases(text, want):
    assert BackupBrainSkill().match(text) == want


@pytest.mark.parametrize("text", ["free the photos", "load the dishwasher", "unload the car", "free up memory"])
def test_other_voice_phrases(text):
    assert BackupBrainSkill().match(text) is None


def test_free_the_gpu_by_voice():
    class Fake:
        name, kind, private_ok = "Ollama", "local", True

        async def unload(self):
            return True, "Ollama has let go of the model, so its memory is free."

        async def warm(self):
            return True, "Ollama is ready."

    assert ask(Fake(), "free the GPU") == ["Ollama has let go of the model, so its memory is free."]
    assert ask(Fake(), "load the local brain") == ["Ollama is ready."]
