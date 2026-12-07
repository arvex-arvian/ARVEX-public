import datetime as dt

from arvex.brain import REFUSAL_REPLY, Brain

from .fakes import FakeClient, FakeStream

NOW = dt.datetime(2026, 10, 25, 9, 30)


async def collect(brain, text):
    return "".join([part async for part in brain.reply(text, now=NOW)])


async def test_streams_reply_and_keeps_history():
    client = FakeClient([["Good ", "morning, sir."], ["Arvian, of course."]])
    brain = Brain(client, model="claude-opus-5-5", effort="low", user_name="Dilshan")

    assert await collect(brain, "Hello") == "Good morning, sir."
    assert await collect(brain, "Who are you named after?") == "Arvian, of course."

    second = client.requests[1]
    assert second["model"] == "claude-opus-5-5"
    assert second["output_config"] == {"effort": "low"}
    assert second["fallbacks"] == "default"
    assert second["betas"] == ["server-side-fallback-2026-07-01"]
    assert "Dilshan" in second["system"][0]["text"] and "Arvian" in second["system"][0]["text"]
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert second["messages"][0]["content"] == "[Sunday 25 October 2026, 09:30] Hello"
    assert second["messages"][1]["content"][0]["text"] == "Good morning, sir."  # with the cache breakpoint


async def test_no_fallbacks_for_models_without_them():
    client = FakeClient([["Hi."]])
    brain = Brain(client, model="claude-haiku-4-5", effort="")
    await collect(brain, "Hi")
    request = client.requests[0]
    assert "fallbacks" not in request and "betas" not in request and "output_config" not in request


async def test_refusal_is_spoken_but_not_remembered():
    client = FakeClient([FakeStream([], stop_reason="refusal")])
    brain = Brain(client, model="claude-opus-5-5")
    assert await collect(brain, "something declined") == REFUSAL_REPLY
    assert brain.history == []


async def test_failed_turn_is_not_added_to_history():
    client = FakeClient([FakeStream(["Partial"], error=RuntimeError("network"))])
    brain = Brain(client, model="claude-opus-5-5")
    try:
        await collect(brain, "Hello")
    except RuntimeError:
        pass
    assert brain.history == []


async def test_history_is_trimmed_and_starts_with_user():
    client = FakeClient([[f"Reply {n}."] for n in range(5)])
    brain = Brain(client, model="claude-opus-5-5", max_history_turns=2)
    for n in range(5):
        await collect(brain, f"Message {n}")
    assert len(brain.history) == 4
    assert brain.history[0]["role"] == "user"
    assert brain.history[0]["content"].endswith("Message 3")
    brain.reset()
    assert brain.history == []


def test_requests_cache_the_tools_system_and_history():
    from arvex.brain import _cache_history

    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."}]
    sent = [*history, {"role": "user", "content": "[notes] what now"}]
    cached = _cache_history(sent, len(history))
    assert cached[1]["content"] == [{"type": "text", "text": "Hello.", "cache_control": {"type": "ephemeral"}}]
    assert cached[2] is sent[2] and history[1]["content"] == "Hello."  # this turn and the stored history untouched
    assert _cache_history(sent[2:], 0) == sent[2:]  # first turn: only the system prompt and top-level cache


async def test_each_request_marks_the_cache_breakpoints():
    from arvex.brain import _cache_history

    client = FakeClient([["One."], ["Two."]])
    brain = Brain(client, model="claude-opus-5-5")
    await collect(brain, "Hello")
    await collect(brain, "Again")
    first, second = client.requests
    assert first["cache_control"] == {"type": "ephemeral"}  # top-level: the newest block, for tool rounds
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert isinstance(first["messages"][0]["content"], str)  # no history yet, so no history breakpoint
    assert second["messages"][1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert isinstance(second["messages"][2]["content"], str)  # this turn's notes stay after the breakpoint
    blocks = [{"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}]
    cached = _cache_history(blocks, 1)
    assert "cache_control" not in cached[0]["content"][0] and cached[0]["content"][1]["cache_control"]
    assert "cache_control" not in blocks[0]["content"][1]


async def pieces(brain, text):
    return [part async for part in brain.reply(text, now=NOW)]


async def test_reply_cut_off_at_max_tokens_ends_on_a_whole_word():
    stream = FakeStream(["The weather is fine. Tomorrow ", "will be wa"], stop_reason="max_tokens")
    brain = Brain(FakeClient([stream]), model="claude-opus-5-5")
    assert "".join(await pieces(brain, "Weather?")) == "The weather is fine. Tomorrow will be "  # never "wa"
    assert brain.history[-1]["content"] == "The weather is fine."  # stored up to the last full sentence


async def test_reply_cut_off_with_no_full_sentence_is_stored_to_the_last_word():
    stream = FakeStream(["Well, the answer depe"], stop_reason="max_tokens")
    brain = Brain(FakeClient([stream]), model="claude-opus-5-5")
    assert await collect(brain, "Why?") == "Well, the answer "
    assert brain.history[-1]["content"] == "Well, the answer"


async def test_complete_reply_is_unchanged_and_only_whole_words_go_out_early():
    brain = Brain(FakeClient([["Good mor", "ning, sir", ". All", " well."]]), model="claude-opus-5-5")
    said = await pieces(brain, "Hello")
    assert "".join(said) == "Good morning, sir. All well."
    assert all(not p[-1:].isalnum() for p in said[:-1])  # a partial word waits for the next piece
    assert brain.history[-1]["content"] == "Good morning, sir. All well."
