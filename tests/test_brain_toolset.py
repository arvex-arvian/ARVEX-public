"""The core tool set and `more_tools` (#1962): fewer tools for Claude to read, none lost, the same every turn."""

import json
import logging
from types import SimpleNamespace

from arvex.brain import Brain
from arvex.brain.toolset import CORE_TOOLS, MORE_TOOLS, pick, split_tools, tool_set
from arvex.tools import Tier, ToolRegistry
from arvex.tools.controls import control_tools
from arvex.tools.policy import ToolPolicy

from .fakes import FakeClient, tool_round, tool_use
from .test_tools import NOW, Echo


class Upload(Echo):
    name = "youtube_upload"
    description = "Upload a rendered video to the YouTube channel."
    tier = Tier.SAFE


class Big(Echo):
    """A rarely used tool the size of the real ones (400 to 3,400 characters each on the PC)."""

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.description = f"Does the {name} job. " + "Read every detail of this long guide first. " * 15


class Volume(Echo):
    name = "pc_volume"
    description = "Set the PC's volume."


def make(replies, *tools, policy=None):
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    client = FakeClient(replies)
    return client, Brain(client, model="claude-opus-5-5", tools=registry, web_search=False, policy=policy)


async def ask(brain, text="Turn it up and post the video"):
    return "".join([p async for p in brain.reply(text, now=NOW)])


def names(request):
    return [t["name"] for t in request.get("tools", [])]


def result_for(request, tool_use_id):
    """The tool_result for one call (the turn's message list grows after the request, so search it)."""
    return next(block for m in request["messages"] if m["role"] == "user" and isinstance(m["content"], list)
                for block in m["content"] if block.get("tool_use_id") == tool_use_id)


def breakpoints(request):
    """How many cache breakpoints a request holds (tool blocks from the SDK are objects and never hold one)."""
    blocks = [request, *request["system"], *request.get("tools", [])]
    blocks += [b for m in request["messages"] if isinstance(m["content"], list) for b in m["content"]]
    return sum(isinstance(b, dict) and "cache_control" in b for b in blocks)


def test_split_keeps_the_given_order_and_only_core_names_go_in_full():
    schemas = [{"name": n} for n in ("youtube_upload", "pc_volume", "echo", "set_timer")]
    core, deferred = split_tools(schemas)
    assert [s["name"] for s in core] == ["pc_volume", "set_timer"]
    assert [s["name"] for s in deferred] == ["youtube_upload", "echo"]


def test_every_control_tool_is_core():
    assert {t.name for t in control_tools(None)} <= CORE_TOOLS


def test_the_setting_defaults_to_core_and_all_switches_back(monkeypatch):
    monkeypatch.delenv("ARVEX_TOOL_SET", raising=False)
    assert tool_set() == "core"
    monkeypatch.setenv("ARVEX_TOOL_SET", " ALL ")
    assert tool_set() == "all"
    monkeypatch.setenv("ARVEX_TOOL_SET", "nonsense")
    assert tool_set() == "core"


async def test_rare_tools_are_named_not_sent_and_the_request_is_the_same_every_turn():
    client, brain = make([["Done."], ["Done."]], Volume(), Upload(), Echo())
    await ask(brain)
    await ask(brain, "Turn it down")
    first, second = client.requests
    assert names(first) == ["pc_volume", MORE_TOOLS]
    lookup = first["tools"][1]["description"]
    assert "youtube_upload" in lookup and "echo" in lookup
    assert first["tools"] == second["tools"]  # a stable prefix: the cached prompt is read, not written again


async def test_the_tools_block_is_much_smaller_than_every_tool_in_full():
    rare = [Big(f"rare_{n}") for n in range(10)]
    client, brain = make([["Done."], ["Done."]], Volume(), *rare)
    await ask(brain)
    brain.tool_set = "all"
    await ask(brain)
    trimmed, full = (len(json.dumps(r["tools"])) for r in client.requests)
    assert names(client.requests[1]) == ["pc_volume", *(t.name for t in rare)]  # all: as before #1962
    assert trimmed < 0.4 * full


async def test_a_rare_tool_is_loaded_for_this_turn_runs_and_is_gone_next_turn():
    upload = Upload()
    replies = [tool_round(tool_use("m1", MORE_TOOLS, names=["youtube_upload"])),
               tool_round(tool_use("u1", "youtube_upload", word="clip")), ["Uploaded."], ["Hello."]]
    client, brain = make(replies, Volume(), upload)
    assert await ask(brain) == "Uploaded."
    assert upload.calls == [{"word": "clip"}]
    loaded = result_for(client.requests[1], "m1")
    assert loaded["is_error"] is False and "youtube_upload: Upload a rendered video" in loaded["content"]
    assert names(client.requests[1]) == ["pc_volume", MORE_TOOLS, "youtube_upload"]  # loaded last
    await ask(brain, "Turn it down")
    assert names(client.requests[3]) == ["pc_volume", MORE_TOOLS]
    for request in client.requests:  # the core block is cached up to the lookup, before and after a load
        assert request["tools"][1]["cache_control"] == {"type": "ephemeral"}
        assert breakpoints(request) <= 4  # the API allows no more than 4
    assert breakpoints(client.requests[3]) == 4  # with history: system, the lookup, the history and the top level
    assert brain.last_turn_tools == []  # more_tools ran nothing, so the daily log has nothing to show


def test_each_deferred_tool_is_found_by_its_own_name_or_by_words():
    deferred = [{"name": "youtube_upload", "description": "Upload a video."},
                {"name": "email_send", "description": "Send an email."}]
    for schema in deferred:
        assert pick(deferred, [schema["name"]]) == [schema]
    assert pick(deferred, ["send an email"]) == [deferred[1]]
    assert pick(deferred, ["upload", "email_send"]) == deferred  # registry order, never the asked order


def test_bad_lookups_load_nothing():
    deferred = [{"name": "youtube_upload", "description": "Upload a video."}]
    for bad in (None, "youtube_upload", [3, None], ["nothing like it"], [""]):
        assert pick(deferred, bad) == []


async def test_a_rare_tool_called_without_a_lookup_runs_and_is_sent_with_the_next_call():
    upload = Upload()
    replies = [tool_round(tool_use("u1", "youtube_upload", word="clip"), tool_use("v1", "pc_volume", word="up")),
               ["Uploaded."]]
    client, brain = make(replies, Volume(), upload, Big("pc_volume_guide"))
    assert await ask(brain) == "Uploaded."
    assert upload.calls == [{"word": "clip"}]
    # the call in the messages has its tool; a core name loads nothing else, though "pc volume" is in another's name
    assert names(client.requests[1]) == ["pc_volume", MORE_TOOLS, "youtube_upload"]


async def test_a_lookup_that_matches_nothing_is_an_error_result_not_a_crash():
    replies = [tool_round(tool_use("m1", MORE_TOOLS, names=["fly to the moon"])), ["I can't do that."]]
    client, brain = make(replies, Volume(), Upload())
    assert await ask(brain) == "I can't do that."
    result = result_for(client.requests[1], "m1")
    assert result["is_error"] is True and "No tool matched" in result["content"]
    assert names(client.requests[1]) == ["pc_volume", MORE_TOOLS]

    replies = [tool_round(tool_use("m2", MORE_TOOLS, wrong="shape")), ["Sorry."]]
    client, brain = make(replies, Volume(), Upload())
    assert await ask(brain) == "Sorry."
    assert result_for(client.requests[1], "m2")["is_error"] is True


async def test_a_disabled_tool_is_neither_named_nor_loadable():
    upload = Upload()
    replies = [tool_round(tool_use("m1", MORE_TOOLS, names=["youtube_upload"])), ["No."]]
    enabled = ToolPolicy(enabled=frozenset({"pc_volume", "echo"}))
    client, brain = make(replies, Volume(), upload, Echo(), policy=enabled)
    await ask(brain)
    assert "youtube_upload" not in client.requests[0]["tools"][1]["description"]
    assert result_for(client.requests[1], "m1")["is_error"] is True
    assert names(client.requests[1]) == ["pc_volume", MORE_TOOLS]


async def test_a_guest_turn_never_gets_the_lookup():
    replies = [tool_round(tool_use("m1", MORE_TOOLS, names=["youtube_upload"])), ["Sorry."]]
    client, brain = make(replies, Volume(), Upload())
    assert "".join([p async for p in brain.reply("Post it", now=NOW, guest=True)]) == "Sorry."
    assert MORE_TOOLS not in names(client.requests[0])
    result = result_for(client.requests[1], "m1")
    assert result["is_error"] is True and result["content"] == "Error: not allowed"  # refused as any guest call
    assert MORE_TOOLS not in names(client.requests[1])


async def test_all_tools_core_means_no_lookup():
    client, brain = make([["Done."]], Volume())
    await ask(brain)
    assert names(client.requests[0]) == ["pc_volume"]


def test_the_usage_line_shows_the_whole_prompt(caplog):
    brain = Brain(None, model="claude-opus-5-5")
    usage = SimpleNamespace(cache_read_input_tokens=9000, cache_creation_input_tokens=400, input_tokens=12,
                            output_tokens=5)
    with caplog.at_level(logging.INFO, logger="arvex.brain"):
        brain._log_usage(SimpleNamespace(usage=usage, model="claude-opus-5-5"))
    assert "Claude read 9000 tokens from the cache, wrote 400 to it, 12 new, prompt 9412" in caplog.text
