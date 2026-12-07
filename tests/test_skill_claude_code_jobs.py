"""Claude Code jobs by voice (#72), against a fake `claude` script and the real JobManager."""

import asyncio
import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.commands import jobs_command
from arvex.jobs import CANCELLED, FAILED, FINISHED, RUNNING, TIMED_OUT, Job, JobManager
from arvex.skills import SkillContext, discover
from arvex.skills.claude_code_jobs import (
    NOT_SET_UP,
    RESUME_FAILED,
    SHIM,
    STARTED,
    ClaudeCodeJobsSkill,
    Output,
    build_argv,
    parse_projects,
    parse_result,
    summary_of,
)
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all
from scripts import claude_hook

from .bare_env import bare_env

FAKE = """
import json, os, sys, time
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
with open(os.environ["FAKE_CLAUDE_DUMP"], "w") as f:
    json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}, f)
while "FAKE_CLAUDE_GO" in os.environ and not os.path.exists(os.environ["FAKE_CLAUDE_GO"]):
    time.sleep(0.05)
text = ("Working on it.\\nI fixed the failing test. It was an off by one error.\\n"
        "ANTHROPIC_API_KEY=sk-abcdefgh12345678")
if mode == "hang":
    time.sleep(60)
elif mode == "fail":
    print("Error: please run /login")
    sys.exit(2)
elif mode == "plain":
    print(text)
elif mode == "max_turns":
    print(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "session_id": SESSION}))
elif "--resume" in sys.argv and mode == "no_session":
    print(json.dumps({"type": "result", "is_error": True, "result": "No conversation found"}))
    sys.exit(1)
else:
    session = os.environ.get("FAKE_CLAUDE_SESSION", SESSION)
    print("x" * int(os.environ.get("FAKE_CLAUDE_NOISE", "0")))
    print(json.dumps({"type": "result", "is_error": False, "result": text, "session_id": session}))
"""
SESSION = "123e4567-e89b-42d3-a456-426614174000"
FAKE = f"SESSION = {SESSION!r}\n" + FAKE


class Notifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, urgency=None):
        self.said.append(text)


@pytest.fixture
def env(tmp_path, monkeypatch):
    project = tmp_path / "ARVEX"
    project.mkdir()
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE)
    dump = tmp_path / "dump.json"
    monkeypatch.setenv("ARVEX_PROJECTS", f"{project};Site={tmp_path}")
    monkeypatch.setenv("FAKE_CLAUDE_DUMP", str(dump))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    for name in ("FAKE_CLAUDE_MODE", "FAKE_CLAUDE_SESSION", "FAKE_CLAUDE_NOISE", "FAKE_CLAUDE_GO"):
        monkeypatch.delenv(name, raising=False)
    jobs = JobManager()
    notifier = Notifier()
    skill = ClaudeCodeJobsSkill()
    skill.setup(SkillContext(assistant=SimpleNamespace(jobs=jobs), notifier=notifier))
    skill.claude_argv0 = [sys.executable, str(script)]
    yield SimpleNamespace(skill=skill, tool=skill.tools()[0], fresh=skill.tools()[1], jobs=jobs, notifier=notifier,
                          project=project.resolve(), dump=dump)


async def finish(env):
    await asyncio.wait_for(asyncio.gather(*env.skill._tasks), 20)
    await env.jobs.close()


ARGS = {"task": "fix the failing test", "project": "ARVEX"}


def test_found_automatically():
    assert ClaudeCodeJobsSkill in discover("arvex.skills")


# --- projects ----------------------------------------------------------------
def test_projects_parse_named_and_bare_and_skip_bad(tmp_path):
    (tmp_path / "my_app").mkdir()
    (tmp_path / "f.txt").write_text("x")
    raw = f"{tmp_path / 'my_app'}; Site = {tmp_path} ;relative/dir;{tmp_path / 'gone'};{tmp_path / 'f.txt'};;"
    assert parse_projects(raw) == {"my app": (tmp_path / "my_app").resolve(), "site": tmp_path.resolve()}


@pytest.mark.parametrize("value", ["", None])
async def test_unset_or_empty_projects_say_not_set_up_and_start_nothing(env, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ARVEX_PROJECTS")
    else:
        monkeypatch.setenv("ARVEX_PROJECTS", value)
    env.skill.setup(env.skill.ctx)
    assert env.tool.precheck(ARGS) == NOT_SET_UP
    assert (await env.tool.run(ARGS, ToolContext())).ok is False
    assert env.jobs.list() == []


async def test_unknown_project_lists_the_known_names(env):
    args = {"task": "x", "project": "Nope"}
    assert env.tool.precheck(args) == "I don't know that project. I know arvex, site."
    assert (await env.tool.run(args, ToolContext())).ok is False
    assert env.jobs.list() == []


@pytest.mark.parametrize("args", [
    {"task": "", "project": "ARVEX"}, {"task": "--help", "project": "ARVEX"},
    {"task": "-p evil", "project": "ARVEX"}, {"task": "word " * 60, "project": "ARVEX"},
    {"task": "a" * 301, "project": "ARVEX"}, {"task": 5, "project": "ARVEX"}, {"task": "x", "project": None},
])
def test_odd_tasks_are_refused_before_asking(env, args):
    assert env.tool.precheck(args)


def test_claude_missing_is_one_sentence(env):
    env.skill.claude_argv0 = None
    assert env.tool.precheck(ARGS) == "I can't find Claude Code on this PC."


@pytest.mark.parametrize("shim", ["C:/npm/claude.cmd", "C:/npm/CLAUDE.BAT"])
def test_cmd_shim_is_refused(env, shim):
    env.skill.claude_argv0 = [shim]
    assert env.tool.precheck(ARGS) == SHIM
    assert env.tool.describe(ARGS) is None


# --- the gate ----------------------------------------------------------------
def test_read_back_names_project_and_task(env):
    assert env.tool.describe(ARGS) == "Ask Claude Code, in arvex, to: fix the failing test"


async def test_confirm_then_strong_after_outside_text_and_no_starts_nothing(env):
    tiers = []

    async def no(tool, args, tier):
        tiers.append(tier)
        return False

    policy = ToolPolicy()
    assert not (await policy.check(env.tool, ARGS, no)).allowed
    assert not (await policy.check(env.tool, ARGS, no, tainted=True)).allowed
    assert tiers == [Tier.CONFIRM, Tier.STRONG]
    assert not (await policy.check(env.tool, ARGS, deny_all)).allowed
    assert env.jobs.list() == []


def test_permissions_toml_cannot_lower_the_tier(env):
    assert ToolPolicy(overrides={"claude_code_task": Tier.SAFE}).tier_of(env.tool, args=ARGS) is Tier.CONFIRM


# --- running -----------------------------------------------------------------
async def test_start_runs_the_exact_argv_in_the_project_without_secrets(env):
    result = await env.tool.run(ARGS, ToolContext())
    assert result.text == STARTED and result.ok
    await finish(env)
    seen = json.loads(env.dump.read_text())
    argv = seen["argv"]
    assert argv[:2] == ["-p", "fix the failing test"]
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert "--dangerously-skip-permissions" not in argv and "bypassPermissions" not in argv
    denied = argv[argv.index("--disallowedTools") + 1]
    assert "Bash(git push:*)" in denied and "WebFetch" in denied
    assert os.path.samefile(seen["cwd"], env.project)
    assert "ANTHROPIC_API_KEY" not in seen["env"]
    assert seen["env"]["ARVEX_CLAUDE_JOB"] == "1"
    assert env.jobs.list()[0].label == "Claude Code job in arvex"


async def test_finish_speaks_the_last_two_sentences_and_no_secret_line(env):
    await env.tool.run(ARGS, ToolContext())
    await finish(env)
    assert env.notifier.said == ["Claude Code finished in arvex: I fixed the failing test. It was an off by one error."]


async def test_failure_says_it_couldnt_finish_and_hints_at_login(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "fail")
    await env.tool.run(ARGS, ToolContext())
    await finish(env)
    assert env.jobs.list()[0].status == FAILED
    assert env.notifier.said == [
        "Claude Code couldn't finish in arvex. Claude Code isn't signed in. Run claude once and log in."]


async def test_timeout_says_it_couldnt_finish(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    env.skill.timeout = 0.5
    await env.tool.run(ARGS, ToolContext())
    await finish(env)
    assert env.jobs.list()[0].status == TIMED_OUT
    assert env.notifier.said == ["Claude Code couldn't finish in arvex."]


async def test_cancel_by_voice_stops_it_and_says_nothing_more(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    await env.tool.run(ARGS, ToolContext())
    assert jobs_command("cancel the Claude Code job") == ("cancel", "claude code")
    assert await env.jobs.cancel_by_name("claude code") == "Cancelled the Claude Code job in arvex."
    await finish(env)
    assert env.jobs.list()[0].status == CANCELLED
    assert env.notifier.said == []


async def test_a_second_job_in_one_project_is_refused_but_another_project_is_fine(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    await env.tool.run(ARGS, ToolContext())
    assert env.tool.precheck(ARGS) == "A Claude Code job is already running in arvex."
    assert (await env.tool.run(ARGS, ToolContext())).ok is False
    assert env.tool.precheck({"task": "x", "project": "site"}) is None
    await env.jobs.cancel_all()
    await finish(env)
    assert env.tool.precheck(ARGS) is None


async def test_cancelled_turn_starts_nothing(env):
    ctx = ToolContext()
    ctx.cancelled.set()
    assert (await env.tool.run(ARGS, ctx)).text == "Stopped."
    assert env.jobs.list() == []


async def test_a_failing_notifier_does_not_raise(env):
    async def boom(text, urgency=None):
        raise RuntimeError("no")

    env.notifier.notify = boom
    await env.tool.run(ARGS, ToolContext())
    await finish(env)


async def test_action_log_has_the_fixed_sentence_never_the_output(env, tmp_path):
    log_path = tmp_path / "actions.jsonl"
    policy = ToolPolicy(actions=ActionLog(log_path))

    async def yes(tool, args, tier):
        return True

    verdict = await policy.check(env.tool, ARGS, yes)
    result = await env.tool.run(ARGS, ToolContext())
    await policy.finish(env.tool, ARGS, verdict, result.ok, result.text)
    await finish(env)
    raw = log_path.read_text()
    assert "off by one" not in raw
    assert json.loads(raw.splitlines()[-1])["tier"] == "confirm"


# --- sessions (#273) ---------------------------------------------------------
async def run_one(env, args=ARGS):
    """Start a job, wait for it to end and return the argv the fake claude got."""
    assert (await env.tool.run(args, ToolContext())).ok
    await asyncio.wait_for(asyncio.gather(*env.skill._tasks), 20)
    return json.loads(env.dump.read_text())["argv"]


async def test_start_asks_for_json_and_keeps_the_session_id(env):
    argv = await run_one(env)
    assert argv[argv.index("--output-format") + 1] == "json" and "--resume" not in argv
    assert env.skill.kept_session("arvex") == SESSION and env.skill.kept_session("site") is None
    assert env.notifier.said == ["Claude Code finished in arvex: I fixed the failing test. It was an off by one error."]
    await env.jobs.close()


async def test_follow_up_resumes_the_same_session_with_the_same_permissions(env):
    first = await run_one(env)
    follow = {"task": "also make it the default", "project": "ARVEX"}
    assert env.tool.describe(follow) == "Carry on with Claude Code in arvex: also make it the default"
    argv = await run_one(env, follow)
    assert argv[:4] == ["--resume", SESSION, "-p", "also make it the default"]
    assert argv[4:] == first[2:]  # same output format, permission mode, allow and deny lists
    assert "--dangerously-skip-permissions" not in argv and "bypassPermissions" not in argv
    assert env.skill.kept_session("arvex") == SESSION
    await env.jobs.close()


async def test_a_follow_up_still_needs_a_yes(env):
    await run_one(env)
    tiers = []

    async def no(tool, args, tier):
        tiers.append(tier)
        return False

    assert not (await ToolPolicy().check(env.tool, ARGS, no)).allowed
    assert tiers == [Tier.CONFIRM] and len(env.jobs.list()) == 1
    await env.jobs.close()


async def test_start_fresh_drops_the_session_and_the_next_task_is_new(env):
    await run_one(env)
    assert env.fresh.tier is Tier.SAFE
    result = await env.fresh.run({"project": "ARVEX"}, ToolContext())
    assert result.ok and result.text == "Okay, next time is a fresh start in arvex."
    assert env.tool.describe(ARGS) == "Ask Claude Code, in arvex, to: fix the failing test"
    assert "--resume" not in await run_one(env)
    await env.jobs.close()


async def test_start_fresh_while_running_does_not_keep_that_jobs_session(env, monkeypatch):
    go = env.dump.with_name("go")
    monkeypatch.setenv("FAKE_CLAUDE_GO", str(go))
    await env.tool.run(ARGS, ToolContext())
    await env.fresh.run({"project": "ARVEX"}, ToolContext())
    go.write_text("")
    await finish(env)
    assert env.jobs.list()[0].status == FINISHED
    assert env.skill.kept_session("arvex") is None


async def until_ended(env):
    """Wait for every job to end, without waking the skill's (slowed) watchers."""
    for _ in range(400):
        if all(job.status != RUNNING for job in env.jobs.list()):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("a job didn't end")


async def test_start_fresh_after_the_job_ends_but_before_its_watcher_wakes(env, monkeypatch):
    monkeypatch.setattr("arvex.skills.claude_code_jobs.POLL_START", 1.5)
    await env.tool.run(ARGS, ToolContext())
    await until_ended(env)
    watcher = list(env.skill._tasks)
    await env.fresh.run({"project": "ARVEX"}, ToolContext())
    await asyncio.wait_for(asyncio.gather(*watcher), 20)  # it wakes after the fresh start and must not keep the id
    assert env.notifier.said == ["Claude Code finished in arvex: I fixed the failing test. It was an off by one error."]
    assert env.skill.kept_session("arvex") is None
    assert "--resume" not in await run_one(env)
    await env.jobs.close()


async def test_read_back_and_run_agree_when_the_job_ended_before_its_watcher_woke(env, monkeypatch):
    monkeypatch.setattr("arvex.skills.claude_code_jobs.POLL_START", 30.0)
    await env.tool.run(ARGS, ToolContext())
    await until_ended(env)
    assert env.tool.describe(ARGS) == "Carry on with Claude Code in arvex: fix the failing test"
    await env.tool.run(ARGS, ToolContext())
    await until_ended(env)
    assert json.loads(env.dump.read_text())["argv"][:2] == ["--resume", SESSION]
    await env.skill.close()
    await env.jobs.close()


async def test_a_summary_settled_early_is_still_spoken_once(env, monkeypatch):
    monkeypatch.setattr("arvex.skills.claude_code_jobs.POLL_START", 1.5)
    await env.tool.run(ARGS, ToolContext())
    await until_ended(env)
    assert env.skill.kept_session("arvex") == SESSION  # settles it before the watcher wakes
    await finish(env)
    assert env.notifier.said == ["Claude Code finished in arvex: I fixed the failing test. It was an off by one error."]


async def test_a_json_result_without_text_says_the_fixed_line_and_keeps_the_session(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "max_turns")
    await run_one(env)
    assert env.notifier.said == ["Claude Code finished in arvex."]
    assert env.skill.kept_session("arvex") == SESSION
    await env.jobs.close()


async def test_output_past_the_cap_says_the_fixed_line_not_raw_json(env, monkeypatch):
    monkeypatch.setattr("arvex.skills.claude_code_jobs.MAX_RESULT_CHARS", 100)
    await run_one(env)
    assert env.notifier.said == ["Claude Code finished in arvex."]
    await env.jobs.close()


async def test_start_fresh_for_an_unknown_project_says_so(env):
    result = await env.fresh.run({"project": "Nope"}, ToolContext())
    assert not result.ok and result.text == "I don't know that project. I know arvex, site."


@pytest.mark.parametrize("bad", ["--dangerously-skip-permissions", "../../etc", "123e4567-e89b-42d3-a456-42661417400",
                                 SESSION + "\n", SESSION + " -p x", "", 42])
async def test_a_session_id_that_isnt_a_plain_uuid_is_thrown_away(env, monkeypatch, bad):
    monkeypatch.setenv("FAKE_CLAUDE_SESSION", str(bad))
    await run_one(env)
    assert env.skill.kept_session("arvex") is None
    assert "--resume" not in await run_one(env)
    await env.jobs.close()


def test_build_argv_ignores_a_session_that_isnt_a_uuid():
    assert "--resume" not in build_argv(["claude"], "x", "--help")
    assert build_argv(["claude"], "x", SESSION)[1:3] == ["--resume", SESSION]


async def test_a_failed_resume_drops_the_id_and_is_not_retried(env, monkeypatch):
    await run_one(env)
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "no_session")
    argv = await run_one(env)
    assert argv[0] == "--resume"
    assert env.notifier.said[-1] == RESUME_FAILED
    assert len(env.jobs.list()) == 2  # nothing started again on its own
    assert env.skill.kept_session("arvex") is None
    assert env.tool.describe(ARGS).startswith("Ask Claude Code")
    await env.jobs.close()


async def test_the_kill_switch_stops_a_resume_silently_and_keeps_the_session(env, monkeypatch):
    await run_one(env)
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    await env.tool.run(ARGS, ToolContext())
    assert await env.jobs.cancel_all() == 1  # what the kill switch calls
    await asyncio.wait_for(asyncio.gather(*env.skill._tasks), 20)
    assert env.jobs.list()[0].status == CANCELLED and len(env.notifier.said) == 1
    assert env.skill.kept_session("arvex") == SESSION
    await env.jobs.close()


async def test_a_timed_out_resume_keeps_the_session(env, monkeypatch):
    await run_one(env)
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "hang")
    env.skill.timeout = 0.5
    await run_one(env)
    assert env.notifier.said[-1] == "Claude Code couldn't finish in arvex."
    assert env.skill.kept_session("arvex") == SESSION
    await env.jobs.close()


async def test_a_failed_resume_keeps_the_sign_in_hint(env, monkeypatch):
    await run_one(env)
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "fail")
    await run_one(env)
    assert env.notifier.said[-1] == RESUME_FAILED + " Claude Code isn't signed in. Run claude once and log in."
    assert env.skill.kept_session("arvex") is None
    await env.jobs.close()


async def test_output_that_isnt_json_falls_back_to_the_tail(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "plain")
    await run_one(env)
    assert env.notifier.said == ["Claude Code finished in arvex: I fixed the failing test. It was an off by one error."]
    assert env.skill.kept_session("arvex") is None
    await env.jobs.close()


async def test_a_long_json_line_is_read_whole_not_from_the_cut_tail(env, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_NOISE", "9000")  # more than one read and far past the tail's line cut
    await run_one(env)
    assert env.skill.kept_session("arvex") == SESSION
    await env.jobs.close()


def _output(*parts):
    out = Output()
    for part in parts:
        out.add(part)
    return out


def test_output_over_the_cap_gives_no_result(monkeypatch):
    line = json.dumps({"result": "Done.", "session_id": SESSION})
    assert _output(line[:10], line[10:] + "\n").result()["session_id"] == SESSION
    monkeypatch.setattr("arvex.skills.claude_code_jobs.MAX_RESULT_CHARS", 20)
    assert _output(line).result() is None
    assert parse_result("") is None and parse_result("[1]") is None and parse_result("{") is None


def test_summary_uses_the_json_result_and_still_filters_secrets():
    said = summary_of(make(FINISHED, "tail line."), "p", "**Done** it.\ntoken=abcdefgh12345678")
    assert said == "Claude Code finished in p: Done it."


# --- summaries ---------------------------------------------------------------
def make(status, *lines):
    job = Job("a", "x", 0, status=status)
    for line in lines:
        job.add_line(line)
    return job


def test_summary_is_capped_in_sentences_and_words():
    said = summary_of(make(FINISHED, "One. Two. Three.", " ".join(["word"] * 80) + "."), "p")
    assert said.startswith("Claude Code finished in p: ")
    body = said.split(": ", 1)[1]
    assert len(body.split()) <= 40 and "One" not in body and said.endswith(".")


def test_summary_with_nothing_usable():
    assert summary_of(make(FINISHED, "token=abcdefgh12345678"), "p") == "Claude Code finished in p."
    assert summary_of(make(FAILED, "boom", "Exited with code 1"), "p") == "Claude Code couldn't finish in p."
    assert summary_of(make(CANCELLED), "p") is None


def test_summary_strips_markdown():
    assert summary_of(make(FINISHED, "**Fixed** the `bug`."), "p") == "Claude Code finished in p: Fixed the bug."


# --- the hook ----------------------------------------------------------------
HOOK_INPUT = json.dumps({"hook_event_name": "Stop", "cwd": "/a/b"})


def test_hook_script_stays_silent_for_our_own_jobs(tmp_path):
    base = bare_env(ARVEX_CLAUDE_HOOK_TOKEN="x", ARVEX_PORT="1")
    for extra in ({}, {"ARVEX_CLAUDE_JOB": "1"}):
        done = subprocess.run([sys.executable, "-I", claude_hook.__file__], input=HOOK_INPUT,
                              env={**base, **extra}, cwd=tmp_path, capture_output=True, text=True, timeout=20)
        assert done.returncode == 0 and done.stdout == ""


def test_hook_main_skips_sending_for_our_jobs_only(monkeypatch):
    sent = []
    monkeypatch.setattr(claude_hook, "send", lambda *a: sent.append(a))
    monkeypatch.setattr(claude_hook, "find_token", lambda: "t")
    monkeypatch.setenv("ARVEX_CLAUDE_JOB", "1")
    monkeypatch.setattr(sys, "stdin", io.StringIO(HOOK_INPUT))
    assert claude_hook.main() == 0 and sent == []
    monkeypatch.delenv("ARVEX_CLAUDE_JOB")
    monkeypatch.setattr(sys, "stdin", io.StringIO(HOOK_INPUT))
    assert claude_hook.main() == 0 and len(sent) == 1
