import logging

import pytest

from arvex.tools import Tier
from arvex.tools.policy import ToolPolicy, load_overrides, parse_enabled

from .fakes import tool_round, tool_use
from .test_tools import Echo, collect, make, results_in


class Risky(Echo):
    def __init__(self, tier):
        super().__init__()
        self.tier = tier


def with_policy(tool, policy=None, confirm=None, **kw):
    client, brain = make([tool_round(tool_use("a", "echo", word="x")), ["Ok."]], tool)
    if policy is not None:
        brain.policy = policy
    if confirm is not None:
        brain.confirm = confirm
    return client, brain


def recorder(answer):
    asked = []

    async def confirm(tool, args, tier):
        asked.append((tool.name, tier))
        return answer

    return asked, confirm


async def test_confirm_tool_refused_by_default():
    tool = Risky(Tier.CONFIRM)
    client, brain = with_policy(tool)
    await collect(brain)
    assert tool.calls == []
    assert "not allowed" in results_in(client.requests[1])[0]["content"]


async def test_confirm_tool_runs_with_yes():
    tool = Risky(Tier.CONFIRM)
    asked, confirm = recorder(True)
    await collect(with_policy(tool, confirm=confirm)[1])
    assert tool.calls == [{"word": "x"}] and asked == [("echo", Tier.CONFIRM)]


async def test_confirm_tool_not_run_on_no_or_error():
    async def boom(tool, args, tier):
        raise RuntimeError("x")

    for confirm in (recorder(False)[1], boom):
        tool = Risky(Tier.CONFIRM)
        await collect(with_policy(tool, confirm=confirm)[1])
        assert tool.calls == []


async def test_strong_tool_needs_yes_and_gets_its_tier():
    tool = Risky(Tier.STRONG)
    asked, confirm = recorder(True)
    await collect(with_policy(tool, confirm=confirm)[1])
    assert tool.calls and asked == [("echo", Tier.STRONG)]


async def test_safe_tool_runs_without_asking():
    tool = Risky(Tier.SAFE)
    asked, confirm = recorder(False)
    await collect(with_policy(tool, confirm=confirm)[1])
    assert tool.calls and asked == []


async def test_blocked_never_runs_or_asks_even_with_override_and_yes():
    tool = Risky(Tier.BLOCKED)
    asked, confirm = recorder(True)
    policy = ToolPolicy(overrides={"echo": Tier.SAFE})
    await collect(with_policy(tool, policy, confirm)[1])
    assert tool.calls == [] and asked == []


async def test_lower_override_ignored_and_raise_works(caplog):
    policy = ToolPolicy(overrides={"echo": Tier.SAFE})
    tool = Risky(Tier.CONFIRM)
    with caplog.at_level(logging.WARNING):
        await collect(with_policy(tool, policy)[1])
    assert tool.calls == [] and "lower" in caplog.text

    raised = Risky(Tier.SAFE)
    asked, confirm = recorder(False)
    await collect(with_policy(raised, ToolPolicy(overrides={"echo": Tier.CONFIRM}), confirm)[1])
    assert raised.calls == [] and asked

    blocked = Risky(Tier.SAFE)
    asked, confirm = recorder(True)
    await collect(with_policy(blocked, ToolPolicy(overrides={"echo": Tier.BLOCKED}), confirm)[1])
    assert blocked.calls == [] and asked == []


def test_parse_enabled():
    assert parse_enabled(None) is None
    assert parse_enabled("") == frozenset()
    assert parse_enabled(" echo , other ,") == {"echo", "other"}


async def test_disabled_tool_not_offered_and_refused_if_called():
    tool = Risky(Tier.SAFE)
    client, brain = with_policy(tool, ToolPolicy(enabled=frozenset({"other"})))
    await collect(brain)
    assert "tools" not in client.requests[0]
    assert tool.calls == []
    assert "not allowed" in results_in(client.requests[1])[0]["content"]


async def test_enabled_tool_offered():
    tool = Risky(Tier.SAFE)
    client, brain = with_policy(tool, ToolPolicy(enabled=frozenset({"echo"})))
    brain.tool_set = "all"  # every tool in full; the core set's own filter is in test_brain_toolset.py (#1962)
    await collect(brain)
    assert [t["name"] for t in client.requests[0]["tools"]] == ["echo"]
    assert tool.calls


def test_overrides_file(tmp_path, caplog):
    path = tmp_path / "permissions.toml"
    path.write_text('[tools]\necho = "Confirm"\nghost = "blocked"\nother = "nope"\nthird = 5\n', "utf-8")
    with caplog.at_level(logging.WARNING):
        got = load_overrides(path, ["echo", "other", "third"])
    assert got == {"echo": Tier.CONFIRM}
    assert "ghost" in caplog.text and "other" in caplog.text


@pytest.mark.parametrize("content", [b"[tools\nbroken", b"\xff\xfe\x00", b"tools = 3"])
def test_bad_file_falls_back_to_builtin(tmp_path, content):
    path = tmp_path / "permissions.toml"
    path.write_bytes(content)
    assert load_overrides(path, ["echo"]) == {}


def test_missing_file_is_fine(tmp_path):
    assert load_overrides(tmp_path / "nope.toml", ["echo"]) == {}
    assert load_overrides(None, ["echo"]) == {}


async def test_unknown_tool_refused():
    client, brain = make([tool_round(tool_use("a", "ghost")), ["Ok."]], Risky(Tier.SAFE))
    await collect(brain)
    assert results_in(client.requests[1])[0]["is_error"]


async def test_refusal_log_has_no_arguments(caplog):
    tool = Risky(Tier.CONFIRM)
    client, brain = make([tool_round(tool_use("a", "echo", word="secret-text")), ["Ok."]], tool)
    with caplog.at_level(logging.DEBUG):
        await collect(brain)
    assert "echo" in caplog.text and "secret-text" not in caplog.text


def test_build_assistant_applies_overrides_to_registered_tools(monkeypatch, tmp_path):
    from arvex import config, main
    from arvex.hub import UIHub

    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    path = tmp_path / "permissions.toml"
    path.write_text('[tools]\nget_weather = "blocked"\n', "utf-8")
    monkeypatch.setenv("ARVEX_PERMISSIONS_FILE", str(path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    settings = config.Settings.from_env()
    assistant = main.build_assistant(settings, UIHub(), use_mic=False, use_wake=False)
    tool = assistant.brain.tools.get("get_weather")
    assert tool is not None
    assert assistant.brain.policy.tier_of(tool) is Tier.BLOCKED


# ---------------------------------------------------------------- #172: local and free models, same gate


@pytest.mark.parametrize("tier, claude, local", [
    (Tier.SAFE, Tier.SAFE, Tier.SAFE),
    (Tier.CONFIRM, Tier.CONFIRM, Tier.STRONG),
    (Tier.STRONG, Tier.STRONG, Tier.STRONG),
    (Tier.BLOCKED, Tier.BLOCKED, Tier.BLOCKED),
])
def test_a_local_brain_needs_one_more_step_for_risky_tools(tier, claude, local):
    policy = ToolPolicy()
    tool = Risky(tier)
    assert policy.tier_of(tool) is claude
    assert policy.tier_of(tool, proposer="local") is local
    assert policy.tier_of(tool, proposer="free_cloud") is local


async def test_a_local_brain_goes_through_switches_blocks_and_confirms():
    policy = ToolPolicy()
    asked, confirm = recorder(True)
    verdict = await policy.check(Risky(Tier.CONFIRM), {"word": "x"}, confirm, proposer="local")
    assert verdict.allowed and asked == [("echo", Tier.STRONG)]  # asked, at the stricter tier
    asked.clear()
    verdict = await policy.check(Risky(Tier.CONFIRM), {"word": "x"}, recorder(False)[1], proposer="local")
    assert not verdict.allowed
    blocked = await policy.check(Risky(Tier.BLOCKED), {"word": "x"}, confirm, proposer="local")
    assert not blocked.allowed and asked == []
    safe_only = await policy.check(Risky(Tier.CONFIRM), {"word": "x"}, confirm, safe_only=True, proposer="local")
    assert not safe_only.allowed and asked == []


async def test_tainted_and_local_stack_but_never_past_strong():
    policy = ToolPolicy()
    assert policy.tier_of(Risky(Tier.SAFE), tainted=True, proposer="local") is Tier.CONFIRM
    assert policy.tier_of(Risky(Tier.CONFIRM), tainted=True, proposer="local") is Tier.STRONG


async def test_the_brain_passes_who_proposed_the_call(monkeypatch):
    tool = Risky(Tier.CONFIRM)
    _, brain = with_policy(tool)
    seen = []
    real = brain.policy.check

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("proposer"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(brain.policy, "check", spy)
    await brain._authorize(tool, {"word": "x"}, proposer="local")
    await brain._authorize(tool, {"word": "x"})
    assert seen == ["local", "claude"]


# ---------------------------------------------------------------- #1008: the proposer reaches every gate call


class Asks(Risky):
    """A tool that asks for its own confirmation while it runs, like a browser key press."""

    def __init__(self, tier=Tier.SAFE, untrusted=False):
        super().__init__(tier)
        self.untrusted = untrusted
        self.answers = []

    async def run(self, args, ctx):
        self.answers.append(await ctx.confirm(Tier.CONFIRM, {"describe": "press a key"}))
        return await super().run(args, ctx)


def spy_on_proposer(brain):
    seen = []
    real = brain.policy.check

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("proposer"))
        return await real(*args, **kwargs)

    brain.policy.check = spy
    return seen


async def test_run_tool_passes_the_proposer_to_the_main_gate():
    _, brain = with_policy(Risky(Tier.CONFIRM))
    asked, brain.confirm = recorder(True)
    seen = spy_on_proposer(brain)
    out = await brain.run_tool("echo", {"word": "x"}, proposer="local")
    assert out.status == "done" and seen == ["local"] and asked == [("echo", Tier.STRONG)]
    asked.clear()
    await brain.run_tool("echo", {"word": "x"})
    assert seen[-1] == "claude" and asked == [("echo", Tier.CONFIRM)]


async def test_a_confirmation_inside_a_tool_keeps_the_proposer():
    tool = Asks()
    _, brain = with_policy(tool)
    asked, brain.confirm = recorder(True)
    seen = spy_on_proposer(brain)
    await brain.run_tool("echo", {"word": "x"}, proposer="local")
    assert seen == ["local", "local"] and tool.answers == [True]
    assert asked == [("echo", Tier.STRONG)]  # the SAFE call needs no yes; the raised one is bumped


async def test_an_untrusted_tool_asks_its_inner_question_one_tier_higher():
    tiers = {}
    for untrusted in (False, True):
        _, brain = with_policy(Asks(untrusted=untrusted))
        asked, brain.confirm = recorder(True)
        await brain.run_tool("echo", {"word": "x"})  # an untainted turn
        tiers[untrusted] = [t for _, t in asked]
    assert tiers == {False: [Tier.CONFIRM], True: [Tier.STRONG]}
