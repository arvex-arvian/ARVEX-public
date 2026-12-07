"""#1367: run-cli.sh shows one live line per step while the CLI runs; the raw file and exit code stay the CLI's."""

import json
import shutil
from pathlib import Path

import pytest

from tests.test_role_cli import ACTION_DIR, INIT, TALK, needs_bash, result, run_cli

pytestmark = needs_bash

# Split literals: the secret scanner must not see a token-shaped string in the diff.
FAKE_SK = "sk-" "ant-api03-FAKEfake0123456789abcdefFAKE"
FAKE_GHP = "gh" "p_FAKEfake0123456789abcdefFAKEfake01"


def tool(name: str, **given: str) -> dict:
    block = {"type": "tool_use", "id": "t1", "name": name, "input": given}
    return {"type": "assistant", "message": {"content": [block]}}


def said(text: str) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


RESULT_BODY = {"type": "user", "message": {"content": [
    {"type": "tool_result", "tool_use_id": "t1", "content": "FILE BODY line one\nANTHROPIC_API_KEY=real"}]}}
STEPS = [INIT, tool("Read", file_path="arvex/reply.py"), RESULT_BODY, tool("Bash", command="pytest -q\necho second"),
         TALK, said("::error::not a command\n::set-output name=x::y"), tool("Bash", command=f"curl -H 'x: {FAKE_SK}'"),
         said(f"pushing with {FAKE_GHP}"), tool("TodoWrite", todos="[...]")]


def live(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if line.startswith("| ")]


def test_each_step_shows_one_short_prefixed_line_in_order(tmp_path):
    run = run_cli(tmp_path, [*STEPS, result()])
    assert run["code"] == 0, run["stdout"]
    assert live(run["stdout"])[:5] == ["| Read: arvex/reply.py", "| Bash: pytest -q", "| Claude: Done.",
                                       "| Claude: ::error::not a command", "| Bash: curl -H 'x: ***'"]
    assert live(run["stdout"])[5:] == ["| Claude: pushing with ***", "| TodoWrite"]
    # The live lines come before the run's summary, as the CLI's steps happen.
    assert run["stdout"].index("| Read:") < run["stdout"].index("Claude Code exited with 0")


def test_nothing_in_a_step_becomes_a_workflow_command_or_leaks(tmp_path):
    run = run_cli(tmp_path, [*STEPS, result()])
    for line in run["stdout"].splitlines():
        assert not line.strip().startswith(("::", "##[")), line
    for secret in (FAKE_SK, FAKE_GHP, "FILE BODY", "ANTHROPIC_API_KEY", "echo second", "set-output"):
        assert secret not in run["stdout"], secret


@pytest.mark.parametrize("code", [0, 1])
def test_the_raw_file_and_exit_code_are_the_clis_own(tmp_path, code):
    end = result() if code == 0 else result(subtype="error_during_execution", is_error=True)
    run = run_cli(tmp_path, [*STEPS, end], code=code, noise="not json é\r\n{\"half\":\n")
    assert (tmp_path / "claude-execution-output.jsonl").read_bytes() == (tmp_path / "out.jsonl").read_bytes()
    assert run["code"] == code, run["stdout"]
    assert f"Claude Code exited with {code};" in run["stdout"]
    assert json.loads(Path(run["outputs"]["execution_file"]).read_text(encoding="utf-8")) == [*STEPS, end]


def _action_with(tmp_path: Path, formatter: str) -> Path:
    """A copy of the action whose live_lines.py is `formatter`, so a dying formatter can be tried."""
    action = tmp_path / "action"
    action.mkdir()
    shutil.copy(ACTION_DIR / "run-cli.sh", action / "run-cli.sh")
    (action / "live_lines.py").write_text(formatter, encoding="utf-8")
    return action / "run-cli.sh"


KILLED = "import os, signal, sys\nsys.stdin.buffer.readline()\nos.kill(os.getpid(), signal.SIGKILL)\n"
QUITS = "import sys\nsys.exit(3)\n"
STOPS_EARLY = "import sys\nprint('| first', flush=True)\nsys.stdin.buffer.readline()\n"


@pytest.mark.parametrize("formatter", [KILLED, QUITS, STOPS_EARLY], ids=["killed", "exits-3", "stops-reading"])
@pytest.mark.parametrize("code", [0, 1])
def test_a_dying_formatter_changes_nothing_else(tmp_path, formatter, code):
    # Far more than a pipe's buffer, so an undrained pipe would stall the CLI or kill it with SIGPIPE.
    many = [said(f"step {n} " + "x" * 200) for n in range(2000)]
    end = result() if code == 0 else result(subtype="error_during_execution", is_error=True)
    run = run_cli(tmp_path, [INIT, *many, end], code=code, script=_action_with(tmp_path, formatter))
    assert (tmp_path / "claude-execution-output.jsonl").read_bytes() == (tmp_path / "out.jsonl").read_bytes()
    assert run["code"] == code and f"Claude Code exited with {code};" in run["stdout"]
    assert len(json.loads(Path(run["outputs"]["execution_file"]).read_text(encoding="utf-8"))) == len(many) + 2
