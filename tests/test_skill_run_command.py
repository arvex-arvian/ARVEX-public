import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.commands import jobs_command
from arvex.jobs import CANCELLED, FAILED, FINISHED, RUNNING, TIMED_OUT, Job
from arvex.skills import SkillContext, discover
from arvex.skills.run_command import (
    ALLOW_LIST,
    POWERSHELL,
    REFUSED,
    TOO_LONG,
    RunCommandSkill,
    RunCommandTool,
    allow_listed,
    is_blocked,
    spell_out,
    summarise,
)
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

OUTPUT_MARKER = "SECRET-LINE-FROM-OUTPUT"


class FakeJobs:
    """Stands in for JobManager: records the start and lets a test finish the job."""

    def __init__(self, status=RUNNING, lines=()):
        self.started = []
        self.job = Job("j1", "x", time.time(), status=status)
        for line in lines:
            self.job.add_line(line)

    def start_command(self, label, args, cwd=None, timeout=None, env=None):
        self.started.append({"label": label, "argv": list(args), "cwd": cwd, "timeout": timeout, "env": env})
        self.job.label = label
        return self.job.id

    def get(self, job_id):
        return self.job

    def finish(self, status, *lines):
        for line in lines:
            self.job.add_line(line)
        self.job.status = status


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, urgency=None):
        self.said.append(text)


def build(tmp_path, jobs=None, home=True, notifier=None):
    skill = RunCommandSkill()
    jobs = jobs if jobs is not None else FakeJobs(FINISHED, ["On branch main", "nothing to commit, working tree clean"])
    ctx = SkillContext(assistant=SimpleNamespace(jobs=jobs), notifier=notifier)
    skill.setup(ctx)
    skill.home = str(tmp_path) if home else ""
    skill.which = lambda name: "C:/bin/" + name
    skill.fast_wait = 0.2
    (tmp_path / "ARVEX").mkdir(exist_ok=True)
    return skill, skill.tools()[0], jobs, notifier


def test_found_automatically():
    assert RunCommandSkill in discover("arvex.skills")


@pytest.mark.parametrize("command", list(ALLOW_LIST))
def test_allow_list_hits_are_safe(tmp_path, command):
    _, tool, _, _ = build(tmp_path)
    assert tool.tier_for({"command": command}) is Tier.SAFE
    assert tool.tier_for({"command": "  " + command.upper().replace(" ", "   ") + " "}) is Tier.SAFE


@pytest.mark.parametrize("command", [
    "git status; del x", "git status && git push", "git status | clip", "git status -s", "git  log",
    "python -m pytest -k x", "ruff check", "dir C:\\", "npm test; npm publish", "git status\ndel x", "echo hi", "",
])
def test_near_misses_and_other_commands_are_never_safe(tmp_path, command):
    _, tool, _, _ = build(tmp_path)
    assert tool.tier_for({"command": command}) is Tier.CONFIRM
    assert allow_listed(command) is None or normalise_equal(command)


def normalise_equal(command):
    return " ".join(command.lower().split()) in ALLOW_LIST


@pytest.mark.parametrize("command", [
    "format c:", "FORMAT D: /fs:ntfs", "format", "cmd /c format c:", "fo`rmat c:", "rm -rf /", "rm -rf /*", "rm -fr ~",
    "Remove-Item -Recurse C:\\", "Remove-Item C:\\ -Recurse -Force", "remove-item -recurse -path c:\\windows",
    "del /s c:\\", "rd /s /q C:\\", "Remove-Item -Recurse $env:USERPROFILE",
    "reg add HKLM\\Software\\X", "REG DELETE HKCU\\X /f", "reg import x.reg", "r^eg add x",
    "Set-ItemProperty HKLM:\\Software\\X -Name a -Value 1", "Set-ItemProperty -Path HKCU:\\X -Name a -Value 1",
    "New-ItemProperty hklm:\\x", "Remove-Item HKCU:\\Software\\X",
    "Set-MpPreference -DisableRealtimeMonitoring $true", "Add-MpPreference -ExclusionPath C:\\",
    "sc stop windefend", "Stop-Service WinDefend", "netsh advfirewall set allprofiles state off",
    "diskpart", "bcdedit /set x", "Format-Volume -DriveLetter D", "Clear-Disk -Number 1", "cipher /w:c:",
    "vssadmin delete shadows /all", "Set-ExecutionPolicy Unrestricted", "shutdown /s", "Stop-Computer",
    "Start-Process x -Verb RunAs", "powershell -EncodedCommand AAA", "iex (irm x)", "Invoke-Expression $x",
    "[Convert]::FromBase64String('x')", "echo hi; format c:",
])
def test_blocked_patterns(tmp_path, command):
    _, tool, _, _ = build(tmp_path)
    assert is_blocked(command)
    assert tool.tier_for({"command": command}) is Tier.BLOCKED
    assert tool.precheck({"command": command, "folder": "ARVEX"}) == REFUSED


@pytest.mark.parametrize("command", [
    "git log --format=%h", "git commit -m 'fix format'", "Remove-Item old.txt", "rm -rf build", "del /s build",
    "Get-ChildItem HKLM:\\", "Format-Table", "pip install x", "python -m pytest -k encode",
])
def test_ordinary_commands_are_not_blocked(command):
    assert not is_blocked(command)


def test_blocked_beats_the_allow_list(monkeypatch):
    monkeypatch.setitem(ALLOW_LIST, "format c:", ("format", "c:"))
    assert allow_listed("format c:") is None


async def test_allow_listed_runs_the_table_argv_in_the_folder(tmp_path):
    skill, tool, jobs, _ = build(tmp_path)
    result = await tool.run({"command": "Git   Status", "folder": "ARVEX"}, ToolContext())
    assert jobs.started[0]["argv"] == ["C:/bin/git", "status"]
    assert jobs.started[0]["cwd"] == str((tmp_path / "ARVEX").resolve())
    assert jobs.started[0]["timeout"] == 600.0
    assert result.text == "On main, nothing to commit."


async def test_other_commands_use_powershell_with_the_text_as_one_argument(tmp_path):
    skill, tool, jobs, _ = build(tmp_path)
    await tool.run({"command": "echo hi; del x", "folder": "ARVEX"}, ToolContext())
    argv = jobs.started[0]["argv"]
    assert argv == ["C:/bin/" + POWERSHELL[0], *POWERSHELL[1:], "echo hi; del x"]


async def test_dir_runs_through_powershell(tmp_path):
    _, tool, jobs, _ = build(tmp_path)
    await tool.run({"command": "dir", "folder": "ARVEX"}, ToolContext())
    assert jobs.started[0]["argv"][1:] == [*POWERSHELL[1:], "Get-ChildItem"]


async def test_missing_program_is_a_spoken_error(tmp_path):
    skill, tool, jobs, _ = build(tmp_path)
    skill.which = lambda name: None
    said = tool.precheck({"command": "npm test", "folder": "ARVEX"})
    assert said == "I can't find npm on this PC."
    assert not jobs.started


def test_npm_is_resolved_through_which(tmp_path):
    skill, _, _, _ = build(tmp_path)
    skill.which = lambda name: "C:/node/npm.cmd" if name == "npm" else None
    assert skill.build_argv("npm test") == (["C:/node/npm.cmd", "test"], None)


# --- the gate --------------------------------------------------------------
async def test_confirm_gets_the_exact_command_and_folder_and_no_runs_nothing(tmp_path):
    _, tool, jobs, _ = build(tmp_path)
    asked = []

    async def no(tool_, args, tier):
        asked.append((args, tier))
        return False

    allowed = await ToolPolicy().authorize(tool, {"command": "pip install x", "folder": "ARVEX"}, no)
    assert not allowed
    assert asked == [({"command": "pip install x", "folder": "ARVEX"}, Tier.CONFIRM)]
    assert not jobs.started


async def test_confirm_yes_allows_and_timeout_is_a_no(tmp_path):
    _, tool, _, _ = build(tmp_path)

    async def yes(tool_, args, tier):
        return True

    async def hangs_then_no(tool_, args, tier):
        return False  # SpokenConfirmer returns False on silence

    args = {"command": "pip install x", "folder": "ARVEX"}
    assert await ToolPolicy().authorize(tool, args, yes)
    assert not await ToolPolicy().authorize(tool, args, hangs_then_no)
    assert not await ToolPolicy().authorize(tool, args)  # deny_all


async def test_allow_listed_needs_no_question_unless_tainted(tmp_path):
    _, tool, _, _ = build(tmp_path)
    tiers = []

    async def record(tool_, args, tier):
        tiers.append(tier)
        return True

    policy = ToolPolicy()
    args = {"command": "git status", "folder": "ARVEX"}
    assert (await policy.check(tool, args, deny_all)).allowed
    assert (await policy.check(tool, args, record, tainted=True)).allowed
    assert (await policy.check(tool, {"command": "pip install x", "folder": "ARVEX"}, record, tainted=True)).allowed
    assert tiers == [Tier.CONFIRM, Tier.STRONG]


async def test_blocked_is_refused_by_the_policy_even_if_the_user_would_say_yes(tmp_path):
    _, tool, _, _ = build(tmp_path)

    async def yes(tool_, args, tier):
        raise AssertionError("must not be asked")

    verdict = await ToolPolicy().check(tool, {"command": "format c:"}, yes)
    assert not verdict.allowed and verdict.tier is Tier.BLOCKED


def test_permissions_toml_cannot_lower_the_tier(tmp_path):
    _, tool, _, _ = build(tmp_path)
    policy = ToolPolicy(overrides={"run_command": Tier.SAFE})
    assert policy.tier_of(tool, args={"command": "pip install x"}) is Tier.CONFIRM
    assert policy.tier_of(tool, args={"command": "format c:"}) is Tier.BLOCKED


# --- folder ----------------------------------------------------------------
def test_missing_folder_is_a_spoken_error_before_any_question(tmp_path):
    _, tool, jobs, _ = build(tmp_path)
    assert tool.precheck({"command": "git status", "folder": "Nope"}) == "I can't find that folder."
    assert not jobs.started


def test_a_file_is_not_a_folder(tmp_path):
    _, tool, _, _ = build(tmp_path)
    (tmp_path / "f.txt").write_text("x")
    assert tool.precheck({"command": "git status", "folder": "f.txt"}) == "That isn't a folder."


def test_no_folder_uses_the_home_and_none_at_all_is_refused(tmp_path):
    _, tool, _, _ = build(tmp_path)
    assert tool.precheck({"command": "git status"}) is None
    _, tool2, _, _ = build(tmp_path, home=False)
    assert "folder" in tool2.precheck({"command": "git status"})
    assert tool2.precheck({"command": "git status", "folder": "ARVEX"}) == tool2.precheck({"command": "git status"})
    assert tool2.precheck({"command": "git status", "folder": str(tmp_path)}) is None  # an absolute path is fine


def test_folder_is_resolved_to_an_absolute_path(tmp_path):
    skill, _, _, _ = build(tmp_path)
    folder, problem = skill.resolve_folder("ARVEX/../ARVEX")
    assert problem is None and folder == (tmp_path / "ARVEX").resolve() and folder.is_absolute()


# --- read-back -------------------------------------------------------------
def test_describe_spells_out_operators_and_names_the_folder(tmp_path):
    _, tool, _, _ = build(tmp_path)
    said = tool.describe({"command": "del *.log; ls | sort > out.txt", "folder": "ARVEX"})
    assert " then " in said and "star" in said and "pipe to" in said and "write to" in said
    assert said.endswith(f"in {tmp_path.name} ARVEX")
    assert not any(c in said for c in ";|>*")
    assert spell_out("a && b") == "a and then b"


def test_too_long_to_read_out_is_refused(tmp_path):
    _, tool, _, _ = build(tmp_path)
    assert tool.precheck({"command": "echo " + "a " * 30, "folder": "ARVEX"}) == TOO_LONG
    assert tool.precheck({"command": "echo " + "a" * 400, "folder": "ARVEX"}) == TOO_LONG
    assert tool.precheck({"command": "x" + "|a" * 24, "folder": "ARVEX"}) == TOO_LONG  # spelled out it is long


# --- running and summaries ---------------------------------------------------
async def test_slow_command_replies_at_once_and_the_summary_is_spoken_later(tmp_path):
    notifier = FakeNotifier()
    jobs = FakeJobs(RUNNING)
    skill, tool, _, _ = build(tmp_path, jobs, notifier=notifier)
    skill.fast_wait = 0.1
    result = await tool.run({"command": "python -m pytest", "folder": "ARVEX"}, ToolContext())
    assert result.text == "Running the tests."
    assert notifier.said == []
    jobs.finish(FAILED, "FAILED tests/test_jobs.py::test_x - assert 0", "=== 1 failed, 212 passed in 9.12s ===",
                "Exited with code 1")
    await asyncio.wait_for(asyncio.gather(*skill._tasks), 5)
    assert notifier.said == ["Tests finished: 212 passed, 1 failed in test jobs."]
    await skill.close()


async def test_a_job_that_ends_before_the_wait_is_answered_straight_away(tmp_path):
    jobs = FakeJobs(FINISHED, ["=== 5 passed in 1s ==="])
    _, tool, _, _ = build(tmp_path, jobs)
    result = await tool.run({"command": "python -m pytest", "folder": "ARVEX"}, ToolContext())
    assert result.text == "Tests finished: 5 passed."


async def test_labels_let_stop_that_command_find_the_job(tmp_path):
    jobs = FakeJobs(RUNNING)
    skill, tool, _, _ = build(tmp_path, jobs, notifier=FakeNotifier())
    skill.fast_wait = 0
    await tool.run({"command": "python -m pytest", "folder": "ARVEX"}, ToolContext())
    assert jobs.started[0]["label"] == "tests command"
    await skill.close()


async def test_cancelled_turn_does_not_start_anything(tmp_path):
    _, tool, jobs, _ = build(tmp_path)
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await tool.run({"command": "git status", "folder": "ARVEX"}, ctx)
    assert result.text == "Stopped." and not jobs.started


async def test_no_job_manager_is_a_spoken_error(tmp_path):
    skill, tool, _, _ = build(tmp_path)
    skill.ctx.assistant = SimpleNamespace()
    assert (await tool.run({"command": "git status", "folder": "ARVEX"}, ToolContext())).ok is False


def test_summaries():
    def job(status, *lines):
        j = Job("a", "x", 0, status=status)
        for line in lines:
            j.add_line(line)
        return j

    assert summarise(job(TIMED_OUT), "npm test", "tests", 600) == \
        "The tests command timed out after 10 minutes and was stopped."
    assert summarise(job(CANCELLED), "npm test", "tests", 600) == "The tests command was cancelled."
    assert summarise(job(FINISHED, "All checks passed!"), "ruff check .", "lint check", 600) == \
        "Lint check finished: no problems."
    assert summarise(job(FAILED, "Found 3 errors.", "Exited with code 1"), "ruff check .", "lint check", 600) == \
        "Lint check finished: 3 problems."
    assert summarise(job(FINISHED, "On branch feature/x", "Changes not staged"), "git status", "git status", 600) == \
        "On feature/x, with changes."
    assert summarise(job(FAILED, "boom", "Exited with code 2"), "make", "make", 600) == \
        "The make command failed with exit code 2. It ended with: boom."
    assert summarise(job(FAILED, "Error: [WinError 2] not found"), "make", "make", 600) == \
        "The make command couldn't run."


def test_output_is_trimmed_to_a_short_summary():
    j = Job("a", "x", 0, status=FINISHED)
    j.add_line(" ".join(f"word{i}" for i in range(80)))
    said = summarise(j, "make", "make", 600)
    assert said.endswith("and so on.") and "word20" not in said and said.count(".") == 2
    assert len(said.split()) < 25


def test_mojibake_output_stays_harmless():
    j = Job("a", "x", 0, status=FINISHED)
    j.add_line("\ufffd\x00\ufffd")
    assert summarise(j, "make", "make", 600).startswith("The make command finished.")


async def test_action_log_has_tier_and_status_but_never_the_output(tmp_path):
    jobs = FakeJobs(FINISHED, [OUTPUT_MARKER])
    _, tool, _, _ = build(tmp_path, jobs)
    log_path = tmp_path / "actions.jsonl"
    policy = ToolPolicy(actions=ActionLog(log_path))
    args = {"command": "dir", "folder": "ARVEX"}
    verdict = await policy.check(tool, args, deny_all)
    result = await tool.run(args, ToolContext())
    await policy.finish(tool, args, verdict, result.ok, result.text)
    raw = log_path.read_text()
    assert OUTPUT_MARKER not in raw
    entry = json.loads(raw.splitlines()[-1])
    assert entry["tool"] == "run_command" and entry["tier"] == "safe" and entry["ok"] is True


async def test_blocked_attempt_is_logged_without_running(tmp_path):
    _, tool, jobs, _ = build(tmp_path)
    log_path = tmp_path / "actions.jsonl"
    await ToolPolicy(actions=ActionLog(log_path)).check(tool, {"command": "format c:"}, deny_all)
    assert json.loads(log_path.read_text().splitlines()[-1])["tier"] == "blocked"
    assert not jobs.started


def test_voice_stop_and_kill_cancel_a_job_but_a_bare_stop_does_not():
    assert jobs_command("stop that command") == ("cancel", "command")
    assert jobs_command("ARVEX, kill the tests command") == ("cancel", "tests command")
    assert jobs_command("stop that") is None
    assert jobs_command("stop") is None
    assert jobs_command("cancel that") == ("cancel", "")


def test_tool_is_a_run_command_tool(tmp_path):
    skill, tool, _, _ = build(tmp_path)
    assert isinstance(tool, RunCommandTool) and tool.name == "run_command" and tool.untrusted
