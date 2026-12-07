"""The work brain on the Max plan (#964), with a fake `claude`: caps, fallback, one at a time, no secrets."""

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from arvex import workbrain as wb
from arvex.autopilot.routine import RUN_TIMEOUT
from arvex.skills.brain_sources import SAID_MAX_OFF, left_line, sources_command
from arvex.sources import SourceSwitches
from arvex.usage import API, MAX, WORK, UsageLedger
from arvex.workbrain import WorkBrain, WorkBrainUnavailable, build_argv, check_system, child_env

FAKE = r'''
import json, os, sys, time
mode = os.environ.get("FAKE_MODE", "ok")
prompt = sys.stdin.read()
with open(os.environ["FAKE_OUT"], "w", encoding="utf-8") as f:
    json.dump({"argv": sys.argv[1:], "env": dict(os.environ), "stdin": prompt, "cwd": os.getcwd(),
               "pid": os.getpid()}, f)
if mode == "slow":
    time.sleep(30)
if mode == "login":
    print(json.dumps({"is_error": True, "result": "Invalid API key. Please run /login"}))
elif mode == "rate":
    print("Claude usage limit reached", file=sys.stderr); sys.exit(1)
elif mode == "garbage":
    print("not json at all")
else:
    print(json.dumps({"is_error": False, "result": "DRAFT:" + prompt, "total_cost_usd": 0.42,
                      "modelUsage": {"claude-opus-5-5": {}}}))
'''

NOW = datetime(2026, 10, 28, 10, 0).astimezone()


class Api:
    def __init__(self):
        self.calls = []

    async def __call__(self, system, user, max_tokens):
        self.calls.append((system, user, max_tokens))
        return "API:" + user, None


@pytest.fixture
def setup(tmp_path, monkeypatch):
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    out = tmp_path / "seen.json"
    environ = {"PATH": "/usr/bin:/bin", "FAKE_OUT": str(out), "FAKE_MODE": "ok",
               "CLAUDE_CODE_OAUTH_TOKEN": "tok", "ANTHROPIC_API_KEY": "sk-x", "ANTHROPIC_BASE_URL": "http://evil",
               "ARVEX_SECRET_THING": "x", "GITHUB_TOKEN": "gh"}

    def make(jobs=10, minutes=60, max_on=True, api_on=True, timeout=20.0, api=None, environ_extra=None):
        sw = SourceSwitches(None)
        sw.on.update({MAX: max_on, API: api_on})
        env = {**environ, **(environ_extra or {})}
        brain = WorkBrain(ledger=UsageLedger(tmp_path / "usage.jsonl"), switches=sw,
                          api=api if api is not None else Api(), claude_argv0=[sys.executable, str(script)],
                          jobs_per_day=jobs, minutes_per_day=minutes, timeout=timeout, clock=lambda: NOW,
                          work_dir=tmp_path / "work", environ=env)
        return brain

    return make, out, tmp_path


def ledger_lines(tmp_path):
    path = tmp_path / "usage.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


async def test_a_good_run_uses_max_on_stdin_with_no_secrets(setup):
    make, out, tmp_path = setup
    brain = make()
    assert await brain.run("write the listing", system="You write listings.") == "DRAFT:write the listing"
    seen = json.loads(out.read_text())
    assert "write the listing" not in seen["argv"] and seen["stdin"] == "write the listing"
    assert seen["argv"][:3] == ["-p", "--output-format", "json"] and "" in seen["argv"]  # --tools ""
    assert seen["argv"][-2:] == ["--system-prompt", "You write listings."]
    for name in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ARVEX_SECRET_THING",
                 "GITHUB_TOKEN"):
        assert name not in seen["env"], name
    assert seen["env"]["ARVEX_CLAUDE_JOB"] == "1" and seen["cwd"].endswith("work")
    [line] = ledger_lines(tmp_path)
    assert (line["source"], line["kind"], line["model"], line["cost_usd"]) == (MAX, WORK, "claude-opus-5-5", 0.42)
    assert brain.api.calls == []


@pytest.mark.parametrize("mode,reason", [("login", "signed out"), ("rate", "rate limited"), ("garbage", "bad json")])
async def test_a_failed_max_run_falls_back_to_the_api_and_still_counts(setup, mode, reason, caplog):
    make, _, tmp_path = setup
    brain = make(environ_extra={"FAKE_MODE": mode})
    with caplog.at_level("INFO", logger="arvex.workbrain"):
        assert await brain.run("hello") == "API:hello"
    assert f"Max not used ({reason})" in caplog.text and "hello" not in caplog.text
    assert [line["source"] for line in ledger_lines(tmp_path)] == [MAX]  # the api wrapper records its own
    if mode in ("login", "rate"):  # backed off: the next call skips Max at once
        assert await brain.run("again") == "API:again" and len(ledger_lines(tmp_path)) == 1


async def test_a_timeout_is_capped_by_the_minutes_left_and_falls_back(setup):
    make, _, tmp_path = setup
    brain = make(timeout=1.0, environ_extra={"FAKE_MODE": "slow"})
    assert await brain.run("hello") == "API:hello"
    assert len(ledger_lines(tmp_path)) == 1


async def test_the_jobs_cap_survives_a_restart(setup):
    make, _, tmp_path = setup
    brain = make(jobs=2)
    await brain.run("one")
    await brain.run("two")
    assert await brain.run("three") == "API:three"
    fresh = make(jobs=2)  # a restart: only the ledger remembers
    assert await fresh.left_today() is not None and (await fresh.left_today())[0] == 0
    assert await fresh.run("four") == "API:four"
    assert len(ledger_lines(tmp_path)) == 2


async def test_the_minutes_cap_and_yesterday_not_counted(setup):
    make, _, tmp_path = setup
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    await ledger.record(source=MAX, kind=WORK, model="m", seconds=3600, now=NOW - timedelta(hours=1))
    await ledger.record(source=MAX, kind=WORK, model="m", seconds=9999, now=NOW - timedelta(days=1))
    await ledger.record(source=API, kind=WORK, model="m", now=NOW)
    brain = make(minutes=60)
    assert await brain.left_today() == (9, 0)
    assert await brain.run("x") == "API:x"
    assert await make(minutes=120).left_today() == (9, 60)


async def test_off_missing_and_both_off(setup):
    make, _, _ = setup
    assert await make(max_on=False).run("x") == "API:x"
    assert await make(max_on=False).left_today() is None
    brain = make()
    brain.claude_argv0 = None
    assert await brain.run("x") == "API:x"
    brain.claude_argv0 = ["C:\\npm\\claude.cmd"]
    assert await brain.run("x") == "API:x"
    with pytest.raises(WorkBrainUnavailable, match="off"):
        await make(max_on=False, api_on=False).run("x")
    with pytest.raises(WorkBrainUnavailable, match="not started"):
        wb.set_work_brain(None)
        await wb.work_brain("x")


async def test_one_max_run_at_a_time_and_the_cap_is_checked_again_after_waiting(setup):
    make, _, tmp_path = setup
    brain = make(jobs=1)
    first, second = await asyncio.gather(brain.run("a"), brain.run("b"))
    assert sorted([first, second]) in (["API:b", "DRAFT:a"], ["API:a", "DRAFT:b"])
    assert len(ledger_lines(tmp_path)) == 1


def test_argv_env_and_system_rules():
    assert build_argv(["claude"], "")[-1] == "1"  # no --system-prompt when empty
    with pytest.raises(ValueError):
        check_system("--dangerously-skip-permissions")
    with pytest.raises(ValueError):
        check_system("x" * 9000)
    env = child_env({"PATH": "p", "ANTHROPIC_MODEL": "m", "Claude_Code_Thing": "t", "MY_PASSWORD": "pw"})
    assert env == {"PATH": "p", "ARVEX_CLAUDE_JOB": "1"}


async def test_the_voice_phrase(setup):
    make, _, _ = setup
    assert sources_command("ARVEX, how much Max plan is left today?") == "left"
    assert sources_command("how much is left on my phone plan") is None
    assert await left_line(make()) == "Ten work jobs and sixty minutes left on the Max plan today."
    assert await left_line(make(max_on=False)) == SAID_MAX_OFF
    assert await left_line(None) == SAID_MAX_OFF
    assert "used up" in await left_line(make(jobs=0))


async def test_the_api_wrapper_records_api_work(tmp_path):
    ledger = UsageLedger(tmp_path / "u.jsonl")

    async def create(**kw):
        return SimpleNamespace(content=[SimpleNamespace(type="text", text="hi")],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    text, _ = await wb.api_generate(client, "claude-sonnet-5-5", ledger)("sys", "user", 100)
    assert text == "hi"
    [line] = ledger_lines_at(tmp_path / "u.jsonl")
    assert (line["source"], line["kind"]) == (API, WORK)


def ledger_lines_at(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


# ---------------------------------------------------------------- the web mode (#975)


class ApiWeb:
    def __init__(self, reply="API-WEB", delay=0.0):
        self.calls = []
        self.reply = reply
        self.delay = delay

    async def __call__(self, system, user, max_tokens, limits):
        self.calls.append((system, user, max_tokens, limits))
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.reply


class Cap:
    def __init__(self, state):
        self._state = state

    async def state(self):
        return self._state


def test_the_web_argv_has_only_the_web_read_tools():
    limits = wb.WebLimits()
    argv = wb.build_web_argv(["claude"], "You scan.", limits)
    assert argv[argv.index("--tools") + 1] == "WebSearch,WebFetch"
    assert argv[argv.index("--allowedTools") + 1] == ("WebSearch,WebFetch(domain:fiverr.com),"
                                                      "WebFetch(domain:www.upwork.com),WebFetch(domain:gumroad.com),"
                                                      "WebFetch(domain:www.producthunt.com)")
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert {"Bash", "Edit", "Write", "NotebookEdit", "Read", "Glob", "Grep", "Task"} <= set(denied)
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert argv[argv.index("--max-turns") + 1] == "15" and argv[-2:] == ["--system-prompt", "You scan."]
    assert "--dangerously-skip-permissions" not in argv
    plain = build_argv(["claude"], "s")  # run() stays text-only
    assert plain[plain.index("--tools") + 1] == "" and plain[plain.index("--max-turns") + 1] == "1"


async def test_a_web_run_uses_max_with_the_web_argv_and_the_prompt_on_stdin(setup):
    make, out, tmp_path = setup
    brain = make()
    brain.api_web = ApiWeb()
    assert await brain.run_web("scan the market", system="You scan.") == "DRAFT:scan the market"
    seen = json.loads(out.read_text())
    assert seen["stdin"] == "scan the market" and "scan the market" not in seen["argv"]
    assert seen["argv"][seen["argv"].index("--tools") + 1] == "WebSearch,WebFetch"
    assert "ANTHROPIC_API_KEY" not in seen["env"]
    assert [line["source"] for line in ledger_lines(tmp_path)] == [MAX] and brain.api_web.calls == []


async def test_a_web_run_falls_back_to_the_api_web_tools(setup, caplog):
    make, _, _ = setup
    brain = make(max_on=False)
    brain.api_web = ApiWeb()
    with caplog.at_level("INFO", logger="arvex.workbrain"):
        assert await brain.run_web("scan", system="You scan.") == "API-WEB"
    assert "Max not used for a web run (off)" in caplog.text
    [(system, user, _, limits)] = brain.api_web.calls
    assert (system, user, limits) == ("You scan.", "scan", wb.WebLimits())
    assert brain.api.calls == []  # never the text-only API call


async def test_a_web_run_with_neither_is_unavailable(setup):
    make, _, _ = setup
    with pytest.raises(WorkBrainUnavailable, match="off"):
        await make(max_on=False).run_web("scan", system="You scan.")  # no API web path
    brain = make(max_on=False, api_on=False)
    brain.api_web = ApiWeb()
    with pytest.raises(WorkBrainUnavailable, match="off"):
        await brain.run_web("scan", system="You scan.")
    assert brain.api_web.calls == []
    with pytest.raises(ValueError):
        await brain.run_web("scan", system="")


async def test_a_web_run_respects_the_monthly_spend_cap(setup):
    make, _, _ = setup
    brain = make(max_on=False)
    brain.api_web = ApiWeb()
    brain.spend_cap = Cap("over")
    with pytest.raises(WorkBrainUnavailable, match="spend cap"):
        await brain.run_web("scan", system="You scan.")
    assert brain.api_web.calls == []
    brain.spend_cap = Cap("warn")
    assert await brain.run_web("scan", system="You scan.") == "API-WEB"


async def test_a_web_run_on_the_api_has_a_timeout(setup):
    make, _, _ = setup
    brain = make(max_on=False)
    brain.api_web = ApiWeb(delay=5)
    with pytest.raises(WorkBrainUnavailable, match="timeout"):
        await brain.run_web("scan", system="You scan.", limits=wb.WebLimits(timeout=0.05))


async def test_a_hung_max_web_run_still_leaves_the_api_time_inside_the_routine(setup):
    make, _, _ = setup
    brain = make(timeout=60.0, environ_extra={"FAKE_MODE": "slow"})  # Max hangs for 30 s
    brain.api_web = ApiWeb(delay=0.2)
    limits = wb.WebLimits(max_timeout=0.5, timeout=3.0)
    # The routine's wait_for(job.run(), RUN_TIMEOUT), scaled down like the limits.
    assert await asyncio.wait_for(brain.run_web("scan", system="You scan.", limits=limits), 4.0) == "API-WEB"


async def test_the_api_gets_only_what_max_left_of_the_web_run(setup):
    make, _, _ = setup
    brain = make(timeout=60.0, environ_extra={"FAKE_MODE": "slow"})
    brain.api_web = ApiWeb(delay=0.5)  # would fit in a fresh 1 s, not in the 0.2 s or less Max left
    limits = wb.WebLimits(max_timeout=0.8, timeout=1.0)
    with pytest.raises(WorkBrainUnavailable, match="timeout"):
        await brain.run_web("scan", system="You scan.", limits=limits)


def test_the_web_budget_fits_inside_the_routine_with_room_for_the_api():
    limits = wb.WEB_LIMITS
    assert limits.timeout < RUN_TIMEOUT
    assert limits.timeout - (wb.LOCK_WAIT + limits.max_timeout) >= 180  # a late Max failure leaves the API 3+ min


async def test_cancelling_a_web_run_stops_claude(setup):
    make, out, _ = setup
    brain = make(timeout=60.0, environ_extra={"FAKE_MODE": "slow"})
    task = asyncio.create_task(brain.run_web("scan", system="You scan."))
    for _ in range(200):  # until the fake has started and written its pid
        await asyncio.sleep(0.05)
        if out.exists() and out.stat().st_size:
            break
    pid = json.loads(out.read_text())["pid"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(OSError):  # Windows raises plain OSError (WinError 87) for a gone process
        os.kill(pid, 0)  # stopped and reaped, not left running in the background
    assert brain._proc is None and not brain._lock.locked()


async def test_the_api_web_wrapper_caps_the_tools_and_counts_searches(tmp_path):
    ledger = UsageLedger(tmp_path / "u.jsonl")
    seen = []
    replies = [
        SimpleNamespace(stop_reason="pause_turn", content=[SimpleNamespace(type="text", text="part one ")],
                        usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                                              server_tool_use=SimpleNamespace(web_search_requests=3))),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="server_tool_use"),
                                                         SimpleNamespace(type="text", text="part two")],
                        usage=SimpleNamespace(input_tokens=10, output_tokens=5)),
    ]

    async def create(**kw):
        seen.append(kw)
        return replies[len(seen) - 1]

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    text = await wb.api_web_generate(client, "claude-sonnet-5-5", ledger)("sys", "user", 100, wb.WebLimits())
    assert text == "part one part two" and len(seen) == 2
    search, fetch = seen[0]["tools"]
    assert (search["name"], search["max_uses"], search["allowed_domains"]) == (
        "web_search", 5, ["fiverr.com", "www.upwork.com", "gumroad.com", "www.producthunt.com"])
    assert (fetch["name"], fetch["max_uses"], fetch["max_content_tokens"]) == ("web_fetch", 8, 8000)
    assert fetch["allowed_domains"] == search["allowed_domains"] and seen[0]["system"] == "sys"
    assert seen[1]["messages"][-1]["role"] == "assistant"  # a paused turn is continued
    lines = ledger_lines_at(tmp_path / "u.jsonl")
    assert all((x["source"], x["kind"]) == (API, WORK) for x in lines)
    assert any(x["cost_usd"] == pytest.approx(0.03) for x in lines)  # 3 searches at $10 per 1,000


@pytest.mark.parametrize("error", [TypeError("unexpected keyword betas"),
                                   type("BadRequest", (Exception,), {"status_code": 400})("no tools")])
async def test_the_api_web_wrapper_says_no_web_when_the_tools_are_refused(tmp_path, error):
    async def create(**kw):
        raise error

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    with pytest.raises(WorkBrainUnavailable, match="no web"):
        await wb.api_web_generate(client, "m", UsageLedger(tmp_path / "u.jsonl"))("s", "u", 10, wb.WebLimits())


@pytest.mark.parametrize("error", [ConnectionError("down"),
                                   type("RateLimited", (Exception,), {"status_code": 429})("slow down"),
                                   type("Overloaded", (Exception,), {"status_code": 529})("busy")])
async def test_the_api_web_wrapper_passes_other_errors_on(tmp_path, error):
    """A rate limit, overload or network drop is a normal failed run (the routine counts it), not "no web"."""
    async def create(**kw):
        raise error

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    with pytest.raises(type(error)):
        await wb.api_web_generate(client, "m", UsageLedger(tmp_path / "u.jsonl"))("s", "u", 10, wb.WebLimits())
