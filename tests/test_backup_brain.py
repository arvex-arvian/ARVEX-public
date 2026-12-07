"""#168/#169: backup brains on this PC by name, their check, and the voice question. A local aiohttp server plays
Ollama; no Ollama, model or network needed."""

import asyncio
import logging
from types import SimpleNamespace

import pytest
from aiohttp import web

from arvex.providers import LOCAL, OpenAICompatProvider, backup_from_env
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills.backup_brain import SAID_NONE, BackupBrainSkill


@pytest.fixture
def env(monkeypatch):
    for name in ("", "_URL", "_MODEL", "_KEY"):
        monkeypatch.delenv(f"ARVEX_BACKUP_BRAIN{name}", raising=False)
    return monkeypatch


@pytest.fixture
async def models_server():
    state = SimpleNamespace(models=["qwen2.5:3b"], status=200, auth=[])

    async def models(request):
        state.auth.append(request.headers.get("Authorization"))
        if state.status != 200:
            return web.Response(status=state.status)
        return web.json_response({"object": "list", "data": [{"id": m, "object": "model"} for m in state.models]})

    app = web.Application()
    app.router.add_get("/v1/models", models)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    state.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1"
    yield state
    await runner.cleanup()


@pytest.mark.parametrize("name, url, model, shown", [
    ("ollama", "http://127.0.0.1:11434/v1", "qwen2.5:3b", "Ollama"),
    ("Ollama", "http://127.0.0.1:11434/v1", "qwen2.5:3b", "Ollama"),
    ("lmstudio", "http://127.0.0.1:1234/v1", "local-model", "LM Studio"),
    ("llama.cpp", "http://127.0.0.1:8080/v1", "local-model", "llama.cpp"),
])
def test_presets(env, name, url, model, shown):
    env.setenv("ARVEX_BACKUP_BRAIN", name)
    provider = backup_from_env()
    assert (provider.base_url, provider.model, provider.name, provider.kind) == (url, model, shown, LOCAL)


def test_a_preset_takes_a_model_and_port_override(env):
    env.setenv("ARVEX_BACKUP_BRAIN", "ollama")
    env.setenv("ARVEX_BACKUP_BRAIN_MODEL", "qwen2.5:7b")
    env.setenv("ARVEX_BACKUP_BRAIN_URL", "http://localhost:11500/v1")
    provider = backup_from_env()
    assert provider.model == "qwen2.5:7b" and provider.base_url == "http://localhost:11500/v1"


@pytest.mark.parametrize("name, url", [("chatgpt", ""), ("ollama", "http://example.com/v1")])
def test_unknown_or_unsafe_is_no_backup(env, caplog, name, url):
    env.setenv("ARVEX_BACKUP_BRAIN", name)
    if url:
        env.setenv("ARVEX_BACKUP_BRAIN_URL", url)
    with caplog.at_level(logging.WARNING):
        assert backup_from_env() is None
    assert "ARVEX_BACKUP_BRAIN" in caplog.text


async def test_check_ready(models_server):
    provider = OpenAICompatProvider(models_server.url, "qwen2.5:3b", name="Ollama", preset="ollama")
    assert await provider.check() == (True, "Ollama is ready.")


async def test_check_missing_model_says_how_to_get_it(models_server):
    models_server.models = ["llama3.2:1b"]
    provider = OpenAICompatProvider(models_server.url, "qwen2.5:3b", name="Ollama", preset="ollama")
    assert await provider.check() == (False, "Ollama doesn't have the model qwen2.5:3b. Run: ollama pull qwen2.5:3b")


async def test_check_latest_tag_counts(models_server):
    models_server.models = ["mistral:latest"]
    assert (await OpenAICompatProvider(models_server.url, "mistral", preset="ollama").check())[0]


async def test_lm_studio_needs_any_model_loaded(models_server):
    provider = OpenAICompatProvider(models_server.url, "local-model", name="LM Studio", preset="lmstudio")
    assert (await provider.check())[0]
    models_server.models = []
    assert await provider.check() == (False, "LM Studio has no model loaded.")


async def test_check_not_running():
    provider = OpenAICompatProvider("http://127.0.0.1:9/v1", "qwen2.5:3b", name="Ollama", preset="ollama")
    assert await provider.check() == (False, "Ollama isn't running on this PC. Start it, then ask again.")


async def test_check_sends_the_key_and_reports_a_refusal(models_server):
    models_server.status = 401
    provider = OpenAICompatProvider(models_server.url, "m", api_key="sk-test", name="Brain")
    assert await provider.check() == (False, "Brain refused the key. Check ARVEX_BACKUP_BRAIN_KEY.")
    assert models_server.auth == ["Bearer sk-test"]


# ---------------------------------------------------------------- by voice


def ask(backup, text):
    skill = BackupBrainSkill()
    request = skill.match(text)
    assert request is not None, text
    ctx = SkillContext(assistant=SimpleNamespace(brain=SimpleNamespace(backup=backup)))

    async def go():
        return [p async for p in run_skill(skill, ctx, request)]

    return asyncio.run(go())


def test_found_automatically():
    assert any(c.__name__ == "BackupBrainSkill" for c in discover())


@pytest.mark.parametrize("text", ["is the backup brain ready?", "ARVEX, is your local model running",
                                  "check the backup brain", "which backup brain do you have?",
                                  "do you have a backup brain"])
def test_phrases(text):
    assert BackupBrainSkill().match(text)


@pytest.mark.parametrize("text", ["is the brain ready", "use the backup brain", "which brain answered"])
def test_other_phrases(text):
    assert BackupBrainSkill().match(text) is None


def test_no_backup():
    assert ask(None, "is the backup brain ready?") == [SAID_NONE]


def test_ready_and_which():
    class Fake:
        name, kind, private_ok = "Ollama", LOCAL, True

        async def check(self):
            return True, "Ollama is ready."

    assert ask(Fake(), "is the backup brain ready?") == ["Ollama is ready."]
    assert ask(Fake(), "which backup brain do you have?") == ["My backup brain is Ollama, on this PC."]
    cloud = Fake()
    cloud.kind, cloud.private_ok, cloud.name = "free_cloud", False, "Groq"
    assert ask(cloud, "which backup brain do you have") == [
        "My backup brain is Groq, online, and it never sees private things."]


# ---------------------------------------------------------------- "can you work offline?" (#92)


@pytest.mark.parametrize("text", ["ARVEX, can you work offline?", "can you run offline", "do you work offline",
                                  "are you offline ready?", "Are you ready to work offline?",
                                  "can you work without the internet"])
def test_offline_phrases(text):
    assert BackupBrainSkill().match(text) == "offline"


@pytest.mark.parametrize("text", ["go offline", "work offline tomorrow", "is the offline brain ready"])
def test_offline_does_not_take_other_phrases(text):
    assert BackupBrainSkill().match(text) != "offline"


class LocalBrain:
    name, kind, private_ok = "Ollama", LOCAL, True

    def __init__(self, ok=True, line="Ollama is ready."):
        self.result = (ok, line)

    async def check(self):
        return self.result


def ask_offline(tmp_path, monkeypatch, backup, hearing=True, voice=True):
    from arvex.skills import backup_brain

    voice_dir = tmp_path / "kokoro"
    voice_dir.mkdir(exist_ok=True)
    if voice:
        for name in ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin"):
            (voice_dir / name).write_bytes(b"x")
    seen = []
    monkeypatch.setattr(backup_brain, "model_on_this_pc", lambda name: seen.append(name) or hearing)
    skill = BackupBrainSkill()
    settings = SimpleNamespace(whisper_model="medium.en", local_voice_dir=voice_dir)
    ctx = SkillContext(settings=settings, assistant=SimpleNamespace(brain=SimpleNamespace(backup=backup)))

    async def go():
        return [p async for p in run_skill(skill, ctx, skill.match("can you work offline?"))]

    said = asyncio.run(go())
    assert seen == ["medium.en"]
    return said


def test_offline_all_ready(tmp_path, monkeypatch):
    assert ask_offline(tmp_path, monkeypatch, LocalBrain()) == [
        "The brain, hearing and voice are all on this PC and ready."]


def test_offline_brain_not_running(tmp_path, monkeypatch):
    backup = LocalBrain(False, "Ollama isn't running on this PC. Start it, then ask again.")
    assert ask_offline(tmp_path, monkeypatch, backup) == [
        "Hearing and voice are ready on this PC; the brain isn't: Ollama isn't running on this PC."]


def test_offline_no_brain_and_no_voice(tmp_path, monkeypatch):
    assert ask_offline(tmp_path, monkeypatch, None, voice=False) == [
        "Hearing is ready on this PC; the brain and voice aren't: there's no local brain set up."]


def test_offline_an_online_backup_isnt_local(tmp_path, monkeypatch):
    cloud = LocalBrain()
    cloud.kind, cloud.name = "free_cloud", "Groq"
    assert ask_offline(tmp_path, monkeypatch, cloud, hearing=False) == [
        "Voice is ready on this PC; the brain and hearing aren't: Groq is online."]


def test_offline_nothing_ready(tmp_path, monkeypatch):
    assert ask_offline(tmp_path, monkeypatch, None, hearing=False, voice=False) == [
        "I can't work offline yet: the brain, hearing and voice aren't ready on this PC; "
        "there's no local brain set up."]


def test_offline_hearing_missing_only(tmp_path, monkeypatch):
    assert ask_offline(tmp_path, monkeypatch, LocalBrain(), hearing=False) == [
        "The brain and voice are ready on this PC; hearing isn't."]
