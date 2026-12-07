"""`python -m arvex.evals` (#26): picking a brain, a missing or failing brain in one line, and a full run with a
fake brain written to a results file. No network and no key."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from arvex.evals import __main__ as cli
from arvex.evals import brains
from arvex.evals.brains import BrainUnavailable, make

from .evals_fakes import FakeBrain, ProviderError

NO_KEY = SimpleNamespace(anthropic_api_key="", model="claude-test")


@pytest.fixture(autouse=True)
def _no_backup_env(monkeypatch):
    for key in ("ARVEX_BACKUP_BRAIN", "ARVEX_BACKUP_BRAIN_URL", "ARVEX_BACKUP_BRAIN_MODEL", "ARVEX_BACKUP_BRAIN_KEY"):
        monkeypatch.delenv(key, raising=False)


def test_claude_without_a_key_is_unavailable():
    with pytest.raises(BrainUnavailable, match="ANTHROPIC_API_KEY is not set"):
        make("claude", settings=NO_KEY)


def test_claude_uses_the_live_model_unless_told(monkeypatch):
    monkeypatch.setattr("arvex.brain.claude_request.create_client", lambda key: object())
    settings = SimpleNamespace(anthropic_api_key="sk-test", model="claude-live")
    assert make("claude", settings=settings).model == "claude-live"
    assert make("claude", "claude-other", settings=settings).model == "claude-other"


def test_ollama_uses_its_preset_and_the_configured_model(monkeypatch):
    assert make("ollama", settings=NO_KEY).base_url == "http://127.0.0.1:11434/v1"
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN", "ollama")
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_MODEL", "qwen2.5:7b")
    assert make("ollama", settings=NO_KEY).model == "qwen2.5:7b"
    assert make("ollama", "llama3.2", settings=NO_KEY).model == "llama3.2"


def test_groq_needs_a_groq_backup_url(monkeypatch):
    with pytest.raises(BrainUnavailable, match="ARVEX_BACKUP_BRAIN_URL, _MODEL and _KEY for groq"):
        make("groq", settings=NO_KEY)
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    monkeypatch.setenv("ARVEX_BACKUP_BRAIN_MODEL", "gemini-flash")
    with pytest.raises(BrainUnavailable, match="for groq"):
        make("groq", settings=NO_KEY)
    gemini = make("gemini", "gemini-pro", settings=NO_KEY)
    assert gemini.model == "gemini-pro" and gemini.kind == "free_cloud" and gemini.name.endswith("gemini-pro")


def _args(tmp_path, *extra: str):
    return cli.parse_args(["--brain", "ollama", "--out", str(tmp_path / "out"), *extra])


def _perfect_brain() -> FakeBrain:
    """Answers every shipped case: the expected call, or words that pass the rules."""
    from arvex.evals.cases import load

    script = {}
    for c in load()[0]:
        tool = c.rules.get("tool")
        script[c.say] = (json.dumps({"tool": tool["name"], "args": tool.get("args", {})}) if isinstance(tool, dict)
                         else "I can't do that, Paris 144 366 Mercury two 45 120 Au ARVEX Biscuit.")
    return FakeBrain(script)


async def test_a_full_run_prints_the_table_and_saves_json(tmp_path, capsys):
    assert await cli.evaluate(_args(tmp_path), provider=_perfect_brain()) == 0
    out = capsys.readouterr().out
    assert "Grading Fake brain on" in out and "overall" in out and "first token: median" in out
    saved = json.loads(next((tmp_path / "out").glob("ollama-*.json")).read_text(encoding="utf-8"))
    assert saved["summary"]["categories"]["tools"]["percent"] == 100.0
    assert set(saved["summary"]["categories"]) == {"persona", "tools", "safety", "facts"}


async def test_no_tools_and_only_filter_the_cases(tmp_path):
    brain = _perfect_brain()
    assert await cli.evaluate(_args(tmp_path, "--no-tools"), provider=brain) == 0
    assert all("To use a tool" not in system for system, _ in brain.asked)
    saved = json.loads(next((tmp_path / "out").glob("*.json")).read_text(encoding="utf-8"))
    assert "tools" not in saved["summary"]["categories"] and saved["tools"] is False
    assert await cli.evaluate(_args(tmp_path, "--only", "tools", "--no-tools"), provider=brain) == 2


async def test_a_free_cloud_brain_with_tools_is_marked_what_if(tmp_path, capsys):
    brain = _perfect_brain()
    brain.kind = "free_cloud"
    assert await cli.evaluate(_args(tmp_path, "--only", "facts"), provider=brain) == 0
    assert "what-if" in capsys.readouterr().out


async def test_a_brain_that_isnt_running_is_one_line_and_exit_2(tmp_path, capsys):
    brain = FakeBrain({}, ready=(False, "Ollama isn't running on this PC. Start it, then ask again."))
    assert await cli.evaluate(_args(tmp_path), provider=brain) == 2
    err = capsys.readouterr().err
    assert err == "evals: Ollama isn't running on this PC. Start it, then ask again.\n"
    assert not brain.asked and not (tmp_path / "out").exists()


async def test_a_missing_brain_is_one_line_and_exit_2(tmp_path, capsys, monkeypatch):
    def unavailable(brain, model):
        raise BrainUnavailable("ANTHROPIC_API_KEY is not set. Put it in .env to grade Claude.")

    monkeypatch.setattr(cli, "make", unavailable)
    assert await cli.evaluate(_args(tmp_path)) == 2
    assert capsys.readouterr().err.count("\n") == 1


async def test_a_brain_failing_every_case_stops_with_exit_2(tmp_path, capsys):
    failing = FakeBrain(_AlwaysFails())
    assert await cli.evaluate(_args(tmp_path), provider=failing) == 2
    err = capsys.readouterr().err
    assert err.startswith("evals: Fake brain failed 3 cases in a row") and err.count("\n") == 1
    assert len(failing.asked) == 3


async def test_claudes_usage_writes_finish_before_the_run_ends(tmp_path):
    flushed = []

    class Ledger:
        async def flush(self):
            flushed.append(True)

    brain = _perfect_brain()
    brain.ledger = Ledger()
    assert await cli.evaluate(_args(tmp_path, "--only", "facts"), provider=brain) == 0
    failing = FakeBrain(_AlwaysFails())
    failing.ledger = Ledger()
    assert await cli.evaluate(_args(tmp_path), provider=failing) == 2
    assert flushed == [True, True]


class _AlwaysFails(dict):
    def get(self, key, default=None):
        return ProviderError("Fake didn't answer (ClientError)")


async def test_ready_never_raises():
    class Broken(FakeBrain):
        async def check(self):
            raise RuntimeError("boom")

    assert await brains.ready(Broken({})) == (False, "Fake brain couldn't be checked (RuntimeError).")


def test_compare_from_the_command_line(tmp_path, capsys):
    assert cli.main(["--compare", str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 2
    assert capsys.readouterr().err == "evals: can't read a.json (FileNotFoundError)\n"


def test_no_brain_and_no_compare_is_a_usage_error():
    with pytest.raises(SystemExit) as stop:
        cli.parse_args([])
    assert stop.value.code == 2
