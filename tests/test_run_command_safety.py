"""Review fixes for run_command (#71): folder-scoped SAFE tier, a clean environment, no output in logs."""

from arvex.jobs import FINISHED, RUNNING, Job
from arvex.skills.run_command import clean_env, is_blocked, summarise
from arvex.tools import Tier, ToolContext

from .test_skill_run_command import OUTPUT_MARKER, FakeJobs, build


def test_allow_listed_outside_the_home_folder_needs_a_yes(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    _, tool, _, _ = build(home)
    assert tool.tier_for({"command": "git status", "folder": str(other)}) is Tier.CONFIRM
    assert tool.tier_for({"command": "git status", "folder": "../other"}) is Tier.CONFIRM
    assert tool.tier_for({"command": "git status", "folder": "ARVEX"}) is Tier.SAFE
    assert tool.tier_for({"command": "git status", "folder": str(home / "ARVEX")}) is Tier.SAFE


def test_no_home_folder_means_never_safe(tmp_path):
    _, tool, _, _ = build(tmp_path, home=False)
    assert tool.tier_for({"command": "git status", "folder": str(tmp_path)}) is Tier.CONFIRM


def test_clean_env_drops_secret_looking_names_only():
    env = clean_env({"ANTHROPIC_API_KEY": "a", "TWILIO_AUTH_TOKEN": "b", "DB_PASSWORD": "c", "PATH": "/bin",
                     "ARVEX_COMMAND_HOME": "/x"})
    assert env == {"PATH": "/bin", "ARVEX_COMMAND_HOME": "/x"}


async def test_commands_start_without_secrets_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("ARVEX_PLAIN_SETTING", "kept")
    _, tool, jobs, _ = build(tmp_path, FakeJobs(RUNNING))
    await tool.run({"command": "git status", "folder": "ARVEX"}, ToolContext())
    env = jobs.started[0]["env"]
    assert "ANTHROPIC_API_KEY" not in env
    assert env["ARVEX_PLAIN_SETTING"] == "kept"


def test_unicode_dashes_do_not_get_past_the_blocked_list():
    assert is_blocked("Start-Process x –Verb RunAs")
    assert is_blocked("powershell —EncodedCommand AAA")


async def test_quick_result_has_no_output_text_for_the_action_log(tmp_path):
    _, tool, _, _ = build(tmp_path, FakeJobs(FINISHED, [OUTPUT_MARKER]))
    result = await tool.run({"command": "echo hi", "folder": "ARVEX"}, ToolContext())
    assert OUTPUT_MARKER not in result.text


def test_a_secret_looking_last_line_is_never_spoken():
    job = Job("a", "x", 0, status=FINISHED)
    job.add_line("ANTHROPIC_API_KEY=sk-abcdefgh12345678")
    assert "sk-" not in summarise(job, "make", "make", 600)
