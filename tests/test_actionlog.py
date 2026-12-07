import asyncio
import json
import time
from datetime import date, datetime

import pytest

from arvex.actionlog import MASK, ActionLog, mask_value, summarise
from arvex.assistant import Assistant
from arvex.commands import actions_command
from arvex.tools import Tier, ToolResult
from arvex.tools.policy import ToolPolicy

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401
from .test_tool_policy import Risky, collect, recorder, with_policy

TODAY = date(2026, 10, 26)


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def entry(tool="echo", decision="allowed", day="2026-10-26", hour=9):
    return {"time": f"{day}T{hour:02d}:00:00", "tool": tool, "decision": decision}


def policy_for(tmp_path, **kw):
    path = tmp_path / "data" / "actions.jsonl"
    return path, ToolPolicy(actions=ActionLog(path), **kw)


async def test_allowed_call_is_logged_with_result(tmp_path):
    path, policy = policy_for(tmp_path)
    await collect(with_policy(Risky(Tier.SAFE), policy=policy)[1])
    [line] = lines(path)  # the folder and file were created on the first write
    assert (line["tool"], line["tier"], line["decision"], line["confirmed"], line["how"], line["ok"]) == (
        "echo", "safe", "allowed", None, "n/a", True)
    assert line["source"] == "voice" and line["result"] == "echo x" and line["inputs"] == {"word": "x"}
    assert line["time"]


async def test_confirmed_call_is_logged_as_confirmed(tmp_path):
    path, policy = policy_for(tmp_path)
    await collect(with_policy(Risky(Tier.CONFIRM), policy=policy, confirm=recorder(True)[1])[1])
    [line] = lines(path)
    assert (line["decision"], line["confirmed"], line["how"], line["tier"]) == ("allowed", True, "voice", "confirm")


async def test_declined_call_is_logged_and_does_not_run(tmp_path):
    path, policy = policy_for(tmp_path)
    tool = Risky(Tier.CONFIRM)
    await collect(with_policy(tool, policy=policy)[1])
    [line] = lines(path)
    assert tool.calls == []
    assert (line["decision"], line["confirmed"], line["ok"]) == ("declined", False, False)


async def test_blocked_and_switched_off_calls_are_logged(tmp_path):
    path, policy = policy_for(tmp_path)
    await collect(with_policy(Risky(Tier.BLOCKED), policy=policy)[1])
    path2, off = policy_for(tmp_path / "b", enabled=frozenset())
    await collect(with_policy(Risky(Tier.SAFE), policy=off)[1])
    [blocked] = lines(path)
    [switched_off] = lines(path2)
    assert (blocked["decision"], blocked["confirmed"], blocked["result"]) == ("blocked", None, "tool is blocked")
    assert switched_off["decision"] == "blocked" and switched_off["result"] == "tool is switched off"


async def test_failing_tool_is_logged_with_error_type_only(tmp_path):
    class Boom(Risky):
        async def run(self, args, ctx):
            raise RuntimeError("secret-detail")

    path, policy = policy_for(tmp_path)
    await collect(with_policy(Boom(Tier.SAFE), policy=policy)[1])
    [line] = lines(path)
    assert line["ok"] is False and line["result"] == "failed (RuntimeError)"
    assert "secret-detail" not in path.read_text(encoding="utf-8")


async def test_write_failure_never_breaks_the_call(tmp_path, caplog):
    blocker = tmp_path / "data"
    blocker.write_text("a file, so the folder cannot be made")
    policy = ToolPolicy(actions=ActionLog(blocker / "actions.jsonl"))
    tool = Risky(Tier.SAFE)
    await collect(with_policy(tool, policy=policy)[1])
    assert tool.calls == [{"word": "x"}]
    assert "Could not write the action log" in caplog.text


async def test_slow_write_does_not_hold_up_the_call(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.actionlog.WRITE_TIMEOUT", 0.05)
    log = ActionLog(tmp_path / "a.jsonl")
    log._write = lambda entry: time.sleep(0.3)
    start = asyncio.get_running_loop().time()
    await log.record(source="voice", tool="t", args={}, tier="safe", decision="allowed", confirmed=None,
                     how="n/a", ok=True, result="", trusted=True)
    assert asyncio.get_running_loop().time() - start < 0.25


def test_secret_key_names_are_masked():
    masked = mask_value({"api_key": "abc", "Password": "hunter2", "access_token": "t", "authorization": "x",
                         "city": "London"})
    assert masked == {"api_key": MASK, "Password": MASK, "access_token": MASK, "authorization": MASK,
                      "city": "London"}


def test_message_email_and_note_bodies_are_masked():
    masked = mask_value({"body": "dinner at 8", "subject": "Salary", "to": "a@b.com", "from": "Boss",
                         "note": "private", "items": ["milk", "eggs"], "message": "hi", "action": "add"})
    assert masked == {"body": MASK, "subject": MASK, "to": MASK, "from": MASK, "note": MASK,
                      "items": MASK, "message": MASK, "action": "add"}


# Built at run time: a real-looking token written out in the repo trips GitHub's secret scanning.
TELEGRAM_SHAPE = "1234567" + ":AAHdq" + "x" * 30


def test_token_patterns_and_addresses_are_masked_in_free_text():
    text = ("call with sk-ant-api03-abcdefghijkl and Bearer abc.def and ghp_abcdefghij1234 "
            "and " + TELEGRAM_SHAPE + " and bob@example.com")
    out = mask_value({"query": text})["query"]
    for leaked in ("sk-ant", "abc.def", "ghp_", "AAHdq", "bob@", "example.com"):
        assert leaked not in out


def test_long_values_and_big_lists_are_cut():
    out = mask_value({"query": "word " * 100, "ids": list(range(50))})
    assert len(out["query"]) <= 83 and len(out["ids"]) == 10


async def test_result_of_outside_text_is_never_stored(tmp_path):
    class Mail(Risky):
        untrusted = True

        async def run(self, args, ctx):
            return ToolResult("Subject: Salary from boss@corp.com")

    path, policy = policy_for(tmp_path)
    await collect(with_policy(Mail(Tier.SAFE), policy=policy)[1])
    text = path.read_text(encoding="utf-8")
    assert "Salary" not in text and "corp.com" not in text


async def test_long_result_is_cut_to_200_chars(tmp_path):
    class Big(Risky):
        async def run(self, args, ctx):
            return ToolResult("y" * 1000)

    path, policy = policy_for(tmp_path)
    await collect(with_policy(Big(Tier.SAFE), policy=policy)[1])
    assert len(lines(path)[0]["result"]) <= 200


# --- summary --------------------------------------------------------------

def test_summary_when_empty():
    assert summarise([], TODAY) == "Nothing yet today."


def test_summary_few_actions_in_plain_words():
    out = summarise([entry("get_weather"), entry("set_face"), entry("set_face")], TODAY)
    assert out.startswith("I took 3 actions today.")
    assert "changed my face 2 times" in out and "checked the weather" in out


def test_summary_many_actions_lists_five_and_counts_the_rest():
    tools = ["set_face", "set_voice", "lists", "get_weather", "console", "sleep", "remember"]
    out = summarise([entry(t) for t in tools], TODAY)
    assert out.startswith("I took 7 actions today.") and "2 other things" in out
    assert out.count(",") == 4  # five items, then "and 2 other things"


def test_summary_only_counts_today():
    out = summarise([entry("set_face", day="2026-10-25"), entry("lists", day="2026-10-27"), entry("lists")], TODAY)
    assert out.startswith("I took 1 action today.") and "face" not in out
    assert summarise([entry(day="2026-10-25")], TODAY) == "Nothing yet today."


def test_summary_mentions_declined_calls():
    out = summarise([entry("set_face"), entry("console", decision="declined")], TODAY)
    assert "1 request was declined or blocked" in out
    assert summarise([entry("console", decision="blocked")], TODAY) == "1 request was declined or blocked."


def test_summary_skips_corrupt_lines(tmp_path):
    path = tmp_path / "actions.jsonl"
    good = json.dumps(entry("get_weather"))
    path.write_text(f"{good}\n{{not json\n[1, 2]\n{good[:20]}\n" + json.dumps({"tool": "x"}) + f"\n{good}\n",
                    encoding="utf-8")
    log = ActionLog(path)
    assert len(log.read()) == 2
    assert asyncio.run(log.summary_today(TODAY)).startswith("I took 2 actions today.")


def test_summary_with_no_file_or_bad_time(tmp_path):
    assert asyncio.run(ActionLog(tmp_path / "missing.jsonl").summary_today(TODAY)) == "Nothing yet today."
    assert summarise([{"time": "yesterday-ish", "tool": "x", "decision": "allowed"}], TODAY) == "Nothing yet today."


def test_summary_uses_the_local_clock_for_today(tmp_path):
    now = datetime.now().astimezone()
    log = ActionLog(tmp_path / "a.jsonl")
    log._write(log.build(source="voice", tool="get_weather", args={}, tier="safe", decision="allowed",
                         confirmed=None, how="n/a", ok=True, result="ok", trusted=True, now=now))
    assert asyncio.run(log.summary_today(now.date())).startswith("I took 1 action today.")


@pytest.mark.parametrize("text", ["What did you do today?", "what have you done?", "Arvex, what did you do",
                                  "hey ARVEX what have you done today"])
def test_actions_command_matches(text):
    assert actions_command(text)


@pytest.mark.parametrize("text", ["what did you do with my file", "what did I do today", "what time is it",
                                  "what have you done about the weather in London today please check it"])
def test_actions_command_ignores_other_questions(text):
    assert not actions_command(text)


async def test_asking_what_did_you_do_reads_the_log_without_claude(running, tmp_path):  # noqa: F811
    log = ActionLog(tmp_path / "actions.jsonl")
    hub, brain, synth = RecordingHub(), FakeBrain("never used"), FakeSynth()
    assistant = running(Assistant(hub, brain, synth, follow_up_seconds=0, actions=log))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("What did you do today?")
    await wait_for(lambda: bool(synth.texts))
    assert synth.texts == ["Nothing yet today."] and brain.prompts == []


def test_lists_tool_result_is_never_stored():
    # Its result names the list items, so the tool must stay untrusted (result stored as [masked]).
    from arvex.actionlog import mask_result
    from arvex.tools.lists import ListsTool

    assert ListsTool.untrusted is True
    assert mask_result("Added milk to the shopping list.", trusted=not ListsTool.untrusted) == MASK
