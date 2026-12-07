"""#171: easy questions go to the local brain first; hard ones, tools and passes go to Claude."""

import asyncio
import datetime as dt

import pytest

from arvex import main as arvex_main
from arvex import router
from arvex.brain import Brain
from arvex.providers import FREE_CLOUD, ProviderError
from arvex.startup import checks

from .fakes import FakeClient
from .test_providers import FakeProvider

NOW = dt.datetime(2026, 10, 28, 9, 30)


async def collect(brain, text, **kw):
    return "".join([p async for p in brain.reply(text, now=NOW, **kw)]).strip()


# ---------------------------------------------------------------- the word rules


@pytest.mark.parametrize("text", [
    "tell a joke",
    "what is the capital of France?",
    "who wrote Hamlet?",
    "good morning ARVEX",
    "how are you?",
    "thanks, that was helpful",
])
def test_easy_questions_go_local(text):
    assert router.route(text).local


@pytest.mark.parametrize("text", [
    "open Spotify",
    "what's the weather like?",
    "read my email",
    "search for the best laptops",
    "what's on the screen?",
    "remind me to call mum",
    "why is the sky blue?",
    "explain Kubernetes pods",
    "write a cover letter",
    "fix this Python error",
    "what is 17 times 23?",
    "summarise https://example.com",
    "what is the latest news?",
    "compare AWS and Azure",
    "",
    " ".join(["word"] * 25),
])
def test_hard_or_tool_questions_go_to_claude(text):
    assert not router.route(text).local


@pytest.mark.parametrize("reply,passed", [
    ("PASS", True),
    ("pass.", True),
    ("", True),
    ("   ", True),
    ("I'm not sure about that.", True),
    ("I don't have access to your files.", True),
    ("Paris, the city of light.", False),
    ("Shakespeare, of course.", False),
])
def test_passed(reply, passed):
    assert router.passed(reply) is passed


def test_enabled_and_seconds(monkeypatch):
    monkeypatch.delenv(router.ENV, raising=False)
    assert not router.enabled()
    monkeypatch.setenv(router.ENV, "true")
    assert router.enabled()
    monkeypatch.setenv(router.SECONDS_ENV, "3")
    assert router.seconds() == 3
    for bad in ("abc", "0", "500"):
        monkeypatch.setenv(router.SECONDS_ENV, bad)
        assert router.seconds() == router.DEFAULT_SECONDS


# ---------------------------------------------------------------- the brain


async def test_easy_question_the_local_brain_answers_and_claude_is_never_called():
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris, naturally.")
    brain = Brain(client, model="m", backup=local, local_first=True)
    assert await collect(brain, "what is the capital of France?") == "Paris, naturally."
    assert client.requests == []
    assert router.PASS_WORD in local.calls[0][0]  # the local prompt tells it how to pass
    assert brain.history[-1] == {"role": "assistant", "content": "Paris, naturally."}
    assert brain.turns_by_brain == {"local": 1, "claude": 0}


async def test_hard_question_goes_straight_to_claude():
    client = FakeClient([["Because of Rayleigh scattering."]])
    local = FakeProvider("Blue light.")
    brain = Brain(client, model="m", backup=local, local_first=True)
    assert await collect(brain, "why is the sky blue?") == "Because of Rayleigh scattering."
    assert local.calls == []
    assert brain.turns_by_brain == {"local": 0, "claude": 1}


async def test_a_pass_hands_over_to_claude_with_nothing_local_said():
    client = FakeClient([["Claude here."]])
    brain = Brain(client, model="m", backup=FakeProvider("PASS"), local_first=True)
    assert await collect(brain, "who wrote Hamlet?") == "Claude here."
    assert len(client.requests) == 1
    assert [m["role"] for m in brain.history] == ["user", "assistant"]


async def test_a_failing_local_brain_hands_over_to_claude():
    client = FakeClient([["Claude here."]])
    brain = Brain(client, model="m", backup=FakeProvider(error=ProviderError("down")), local_first=True)
    assert await collect(brain, "who wrote Hamlet?") == "Claude here."


async def test_a_slow_local_brain_hands_over_to_claude(monkeypatch):
    class Slow(FakeProvider):
        async def stream(self, system, messages, max_tokens=1024):
            await asyncio.sleep(5)
            yield "too late"

    monkeypatch.setattr(router, "seconds", lambda: 0.05)
    client = FakeClient([["Claude here."]])
    brain = Brain(client, model="m", backup=Slow(), local_first=True)
    assert await collect(brain, "who wrote Hamlet?") == "Claude here."


async def test_off_by_default():
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris.")
    brain = Brain(client, model="m", backup=local)
    assert await collect(brain, "what is the capital of France?") == "Claude here."
    assert local.calls == []


async def test_never_with_a_cloud_backup():
    client = FakeClient([["Claude here."]])
    cloud = FakeProvider("Paris.", kind=FREE_CLOUD, private_ok=False)
    brain = Brain(client, model="m", backup=cloud, local_first=True)
    assert not brain.local_first
    assert await collect(brain, "what is the capital of France?") == "Claude here."
    assert cloud.calls == []


async def test_guests_always_get_claude():
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris.")
    brain = Brain(client, model="m", backup=local, local_first=True)
    assert await collect(brain, "what is the capital of France?", guest=True) == "Claude here."
    assert local.calls == []


async def test_the_local_brain_sees_recent_turns():
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Shakespeare.", "Around 1600.")
    brain = Brain(client, model="m", backup=local, local_first=True)
    await collect(brain, "who wrote Hamlet?")
    await collect(brain, "and when was that?")
    messages = local.calls[1][1]
    assert messages[0]["content"].endswith("who wrote Hamlet?")
    assert messages[-1] == {"role": "user", "content": "and when was that?"}


async def test_self_check_warns_when_local_first_has_no_local_brain(monkeypatch, capsys):
    monkeypatch.setenv(router.ENV, "true")
    monkeypatch.setattr(checks, "backup_from_env",lambda: None)
    monkeypatch.setattr(checks, "local_first_enabled",router.enabled)

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(checks, "Brain", stop)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(checks, "create_client",lambda key: object())
    settings = arvex_main.Settings.from_env()
    with pytest.raises(Stop):
        await arvex_main.run_checks(settings)
    assert "ARVEX_LOCAL_FIRST is on but there's no local backup brain" in capsys.readouterr().out


async def test_turn_off_free_models_sends_everything_to_claude():
    """Review of #171: "turn off free models" (#963) stops local first too."""
    from arvex.sources import switches
    from arvex.usage import FREE

    switches().set(FREE, False)
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris.")
    brain = Brain(client, model="m", backup=local, local_first=True)
    assert await collect(brain, "what is the capital of France?") == "Claude here."
    assert local.calls == []


# ---------------------------------------------------------------- switching it by voice (#47)


async def test_set_local_first_applies_to_the_next_turn_without_a_restart():
    client = FakeClient([["Claude here."]])
    local = FakeProvider("Paris.")
    brain = Brain(client, model="m", backup=local)
    assert brain.set_local_first(True) is True
    assert await collect(brain, "what is the capital of France?") == "Paris."
    assert brain.set_local_first(False) is False
    assert await collect(brain, "what is the capital of France?") == "Claude here."


def test_set_local_first_needs_a_local_backup():
    assert Brain(FakeClient(), model="m").set_local_first(True) is False
    assert Brain(FakeClient(), model="m", backup=FakeProvider(kind=FREE_CLOUD)).set_local_first(True) is False


def test_save_writes_env_and_this_runs_setting(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-x\nARVEX_LOCAL_FIRST=\n", encoding="utf-8")
    router.save(True, env)
    assert env.read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=sk-x\nARVEX_LOCAL_FIRST=true\n"
    assert router.enabled()
    router.save(False)  # the project .env, a temp folder in tests
    assert (tmp_path / ".env").read_text(encoding="utf-8").endswith("ARVEX_LOCAL_FIRST=false\n")
    assert not router.enabled()


def test_save_failure_raises_but_still_applies_this_run(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(OSError):
        router.save(True, blocker / ".env")
    assert router.enabled()


@pytest.mark.parametrize("free_on, expected", [(True, "[ OK ] Local first"),
                                               (False, "[WARN] ARVEX_LOCAL_FIRST is on but free models are off")])
async def test_self_check_warns_when_local_first_is_on_but_free_models_are_off(monkeypatch, capsys, free_on,
                                                                               expected):
    from arvex.sources import switches
    from arvex.usage import FREE

    class Local:
        kind = "local"

        async def check(self):
            return True, "ready"

    switches().set(FREE, free_on)
    monkeypatch.setenv(router.ENV, "true")
    monkeypatch.setattr(checks, "backup_from_env",Local)
    monkeypatch.setattr(checks, "local_first_enabled",router.enabled)

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(checks, "Brain", stop)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(checks, "create_client",lambda key: object())
    with pytest.raises(Stop):
        await arvex_main.run_checks(arvex_main.Settings.from_env())
    assert expected in capsys.readouterr().out
