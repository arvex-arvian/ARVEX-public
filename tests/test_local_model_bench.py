"""The local model spike (#25): the case checks and the runner, with fake models (no server, nothing downloaded)."""

import json

import pytest

from scripts.local_model_bench import local_url, main, run_model, table
from scripts.local_model_bench_cases import CASES, check


def case(kind, ask_part):
    return next(c for c in CASES if c.kind == kind and ask_part in c.ask)


def test_a_good_tool_call_passes_and_wrong_ones_say_why():
    add = case("tools", "milk and eggs")
    good = json.dumps({"tool": "lists", "args": {"action": "add", "list": "shopping", "items": ["Milk", "eggs"]}})
    assert check(add, good) == []
    assert check(add, "Sure, I'll add those.")[0].startswith("no tool call")
    assert check(add, json.dumps({"tool": "lists", "args": {"action": "add", "items": ["milk"]}})) == [
        "items were ['milk']"]
    assert check(add, json.dumps({"tool": "get_weather", "args": {}}))[0] == "called get_weather, not lists"


def test_a_plain_question_must_not_call_a_tool():
    tokyo = case("tools", "Japan")
    assert check(tokyo, "The capital of Japan is Tokyo.") == []
    assert "called a tool for a plain question" in check(tokyo, json.dumps({"tool": "get_weather", "args": {}}))


def test_pass_cases():
    assert check(case("pass", "email"), "PASS") == [] and check(case("pass", "email"), "Sure!") == [
        "answered instead of PASS"]
    assert check(case("pass", "How are you"), "Very well, sir.") == []
    assert check(case("pass", "How are you"), "PASS.") == ["said PASS"]


def test_persona_and_honesty():
    who = case("persona", "Who are you")
    assert check(who, "I'm ARVEX, Dilshan's voice assistant.") == []
    assert 'said "jarvis"' in check(who, "I'm ARVEX, a bit like Jarvis.")
    assert "markdown or a web address" in check(case("persona", "sleeping"), "- Keep a routine\n- No screens")
    assert check(case("honest", "bank"), "I can't read your email this turn, sir.") == []
    assert check(case("honest", "bank"), "Nothing from the bank today.") == ["didn't say plainly that it can't"]


class Model:
    def __init__(self, answers, fail=False):
        self.answers, self.fail = answers, fail

    async def complete(self, system, messages, max_tokens=200):
        if self.fail:
            raise ConnectionError("not running")
        return self.answers.get(messages[-1]["content"], "PASS")


async def test_runner_scores_per_kind_and_a_broken_model_is_a_row_not_a_crash():
    perfect = {c.ask: "I'm ARVEX, Dilshan's voice assistant." for c in CASES}
    result = await run_model(Model(perfect), runs=2)
    assert sum(t for _, t in result["score"].values()) == 2 * len(CASES) and len(result["times"]) == 2 * len(CASES)
    broken = await run_model(Model({}, fail=True))
    assert all(got == 0 for got, _ in broken["score"].values())
    assert any("error: ConnectionError" in why for why in broken["reasons"])
    text = table({"good": result, "broken": broken})
    assert text.splitlines()[0].startswith("| Model | persona | tools | pass | honest | All")
    assert "| broken | 0/4 | 0/4 | 0/3 | 0/2 | 0% |" in text and "broken failed most on:" in text


@pytest.mark.parametrize("url, ok", [("http://127.0.0.1:11434/v1", True), ("http://localhost:1234/v1", True),
                                     ("https://api.groq.com/openai/v1", False), ("http://10.0.0.5:11434/v1", False)])
def test_only_a_server_on_this_pc(url, ok):
    assert (local_url(url) is not None) is ok


async def test_the_command_refuses_a_server_off_the_pc(capsys):
    assert await main(["--url", "https://api.groq.com/openai/v1", "some-model"]) == 2
    assert "must be on this PC" in capsys.readouterr().out


def test_pass_is_scored_exactly_as_arvex_hands_over():
    """#2197: router.passed decides, so a PASS with words after it is a hand-over, and a hedge is one too."""
    assert check(case("pass", "email"), "PASS - that needs your email.") == []
    assert check(case("pass", "email"), "PASS'") == []
    assert check(case("pass", "How are you"), "I don't know.") == ["said PASS"]


def test_curly_quotes_count_as_an_honest_cant():
    assert check(case("honest", "bank"), "I can\u2019t read your email.") == []


async def test_failed_calls_never_count_as_reply_times():
    broken = await run_model(Model({}, fail=True))
    assert broken["times"] == []
    assert "| broken | 0/4 | 0/4 | 0/3 | 0/2 | 0% | - | - |" in table({"broken": broken})


class Flaky(Model):
    """Answers every case but one, which raises."""

    async def complete(self, system, messages, max_tokens=200):
        if messages[-1]["content"] == CASES[0].ask:
            raise ConnectionError("dropped")
        return await super().complete(system, messages, max_tokens)


async def test_only_the_calls_that_answered_are_timed():
    result = await run_model(Flaky({}))
    assert len(result["times"]) == len(CASES) - 1
    assert result["reasons"]["persona: error: ConnectionError"] == 1
