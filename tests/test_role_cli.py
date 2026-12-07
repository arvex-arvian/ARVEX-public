"""Office roles on Gitea run on the Claude Code CLI (#122), with the same outputs as claude-code-action."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ACTION_DIR = Path(__file__).resolve().parents[1] / ".github" / "actions" / "role"
ACTION = ACTION_DIR / "action.yml"
SCRIPT = ACTION_DIR / "run-cli.sh"
ON_GITHUB = "github.server_url == 'https://github.com'"
ON_GITEA = "github.server_url != 'https://github.com'"

needs_bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash") or not shutil.which("jq"),
                                reason="needs bash and jq")

# What `claude -p --output-format stream-json --verbose` prints, one message per line.
INIT = {"type": "system", "subtype": "init", "session_id": "s1", "model": "claude-opus-5-5"}
TALK = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}}
VERDICT = {"verdict": "APPROVE", "notes": ["it's fine"]}


def result(subtype: str = "success", is_error: bool = False, turns: int = 3, cost: float = 1.234,
           text: str = "Done.", structured: object = None) -> dict:
    return {"type": "result", "subtype": subtype, "is_error": is_error, "num_turns": turns,
            "total_cost_usd": cost, "result": text, "structured_output": structured}


def step(step_id: str) -> str:
    """One step of the composite action, as text (PyYAML isn't a dependency)."""
    text = ACTION.read_text(encoding="utf-8")
    start = text.index(f"      id: {step_id}\n")
    begin = text.rindex("\n    - ", 0, start)
    end = text.find("\n    - ", start)
    return text[begin:end if end != -1 else None]


def step_script(step_id: str = "", name: str = "") -> str:
    """The shell of one step, found by its id or its name."""
    if name:
        text = ACTION.read_text(encoding="utf-8")
        start = text.index(f"    - name: {name}\n")
        body = text[start:text.find("\n    - ", start + 1)]
    else:
        body = step(step_id)
    lines = []
    for line in body.split("      run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith(" " * 8):
            break
        lines.append(line[8:])
    return "\n".join(lines) + "\n"


def run_cli(tmp_path: Path, messages: list, *, code: int = 0, schema: str = "", budget: str = "0",
            max_turns: str = "30", tools: str = "Read, Grep,Bash(gh pr comment:*),", noise: str = "",
            effort: str = "", script: Path = SCRIPT) -> dict:
    """Run run-cli.sh with a fake `claude` that prints `messages`; returns what it did."""
    fake = tmp_path / "claude"
    fake.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$FAKE_ARGS"\ncat > "$FAKE_STDIN"\n'
                    'cat "$FAKE_OUT"\nexit "$FAKE_CODE"\n', encoding="utf-8")
    fake.chmod(0o755)
    (tmp_path / "out.jsonl").write_text(noise + "".join(json.dumps(m) + "\n" for m in messages), encoding="utf-8")
    out = tmp_path / "github_output"
    out.unlink(missing_ok=True)
    env = {**os.environ, "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(out), "CLAUDE_BIN": str(fake),
           "FAKE_ARGS": str(tmp_path / "args"), "FAKE_STDIN": str(tmp_path / "stdin"),
           "FAKE_OUT": str(tmp_path / "out.jsonl"), "FAKE_CODE": str(code),
           "PROMPT": "You are the approver.\nDo the review.", "MODEL": "claude-opus-5-5", "TOOLS": tools,
           "MAX_TURNS": max_turns, "SCHEMA": schema, "BUDGET": budget, "LOG_NAME": "claude-execution-output.json",
           "EFFORT": effort}
    done = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    outputs: dict[str, str] = {}
    lines = iter(out.read_text(encoding="utf-8").splitlines() if out.exists() else [])
    for line in lines:
        if "<<" in line:
            key, delim = line.split("<<", 1)
            outputs[key] = "\n".join(iter(lambda: next(lines), delim))
        else:
            key, value = line.split("=", 1)
            outputs[key] = value
    return {"code": done.returncode, "stdout": done.stdout, "outputs": outputs,
            "args": (tmp_path / "args").read_text(encoding="utf-8").splitlines(),
            "stdin": (tmp_path / "stdin").read_text(encoding="utf-8")}


@needs_bash
def test_a_finished_run_gives_the_actions_outputs(tmp_path):
    schema = '{"type":"object","properties":{"verdict":{"type":"string"}}}'
    messages = [INIT, TALK, result(structured=VERDICT)]
    run = run_cli(tmp_path, messages, schema=schema)
    assert run["code"] == 0, run["stdout"]
    log = Path(run["outputs"]["execution_file"])
    assert log == tmp_path / "claude-execution-output.json"
    assert json.loads(log.read_text(encoding="utf-8")) == messages  # one JSON array, like the action's
    assert json.loads(run["outputs"]["structured_output"]) == VERDICT
    assert "\n" not in run["outputs"]["structured_output"]
    assert run["stdin"] == "You are the approver.\nDo the review."
    args = run["args"]
    assert args[:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    pairs = dict(zip(args, args[1:], strict=False))
    assert pairs["--model"] == "claude-opus-5-5" and pairs["--max-turns"] == "30"
    assert pairs["--allowedTools"] == "Read,Grep,Bash(gh pr comment:*)"
    assert pairs["--json-schema"] == schema
    assert json.loads(pairs["--settings"]) == {"includeCoAuthoredBy": False, "attribution": {"commit": "", "pr": ""}}
    # A pull request's own .claude/settings.json hooks and .mcp.json never load.
    assert pairs["--setting-sources"] == "user" and "--strict-mcp-config" in args
    assert "--max-budget-usd" not in args


@needs_bash
def test_the_effort_reaches_the_cli_and_the_log(tmp_path):
    run = run_cli(tmp_path, [INIT, result()], effort="max")
    assert run["code"] == 0
    pairs = dict(zip(run["args"], run["args"][1:], strict=False))
    assert pairs["--effort"] == "max"
    assert "Claude Code starts with model claude-opus-5-5, effort max." in run["stdout"]
    assert "Claude Code reported model: claude-opus-5-5" in run["stdout"]


@needs_bash
def test_no_effort_leaves_the_cli_on_its_own_default(tmp_path):
    run = run_cli(tmp_path, [INIT, result()])
    assert run["code"] == 0 and "--effort" not in run["args"]
    assert "effort default." in run["stdout"]


@needs_bash
def test_without_a_schema_there_is_no_structured_output(tmp_path):
    run = run_cli(tmp_path, [INIT, result()])
    assert run["code"] == 0
    assert "structured_output" not in run["outputs"] and "--json-schema" not in run["args"]


@needs_bash
def test_a_usage_limit_fails_and_the_api_fallback_still_sees_it(tmp_path):
    limit = result(subtype="success", is_error=True, text="Claude AI usage limit reached|1730000000", cost=0)
    run = run_cli(tmp_path, [INIT, limit], code=1, schema='{"type":"object"}')
    assert run["code"] == 1
    assert "structured_output" not in run["outputs"]
    log = json.loads(Path(run["outputs"]["execution_file"]).read_text(encoding="utf-8"))
    assert log[-1]["result"].startswith("Claude AI usage limit reached")
    # The fallback check reads this log exactly as it reads the action's.
    script = step_script("fallback").replace("${{ inputs.role }}", "developer")
    out = tmp_path / "fallback_output"
    env = {**os.environ, "LOG": run["outputs"]["execution_file"], "DAILY": "0", "PER_RUN": "0",
           "GITHUB_OUTPUT": str(out), "GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1", "ROLE": "developer"}
    subprocess.run(["bash", "-eo", "pipefail", "-c", script], env=env, check=True, capture_output=True)
    assert "go=true" in out.read_text(encoding="utf-8").splitlines()


@needs_bash
def test_a_success_past_max_turns_fails_like_the_action_and_the_end_check_passes_it(tmp_path):
    run = run_cli(tmp_path, [INIT, result(turns=31, structured=VERDICT)], schema='{"type":"object"}', max_turns="30")
    assert run["code"] == 1 and "exceeding the configured maximum of 30" in run["stdout"]
    assert "structured_output" not in run["outputs"]
    env = {**os.environ, "LOG": run["outputs"]["execution_file"]}
    end = subprocess.run(["bash", "-c", step_script(name="Check how ${{ inputs.role }} ended")], env=env,
                         capture_output=True, text=True)
    assert end.returncode == 0 and "counts as done" in end.stdout


@needs_bash
def test_a_schema_run_without_structured_output_fails(tmp_path):
    run = run_cli(tmp_path, [INIT, result(structured=None)], schema='{"type":"object"}')
    assert run["code"] == 1 and "did not return structured_output" in run["stdout"]
    assert "structured_output" not in run["outputs"]


@needs_bash
def test_a_crash_with_no_result_fails_but_keeps_a_readable_log(tmp_path):
    run = run_cli(tmp_path, [INIT], code=2, noise="Error: something broke\n")
    assert run["code"] == 1 and "No result message" in run["stdout"]
    assert json.loads(Path(run["outputs"]["execution_file"]).read_text(encoding="utf-8")) == [INIT]


@needs_bash
def test_an_error_result_fails(tmp_path):
    run = run_cli(tmp_path, [INIT, result(subtype="error_during_execution", is_error=True)], code=1)
    assert run["code"] == 1 and "Claude execution failed" in run["stdout"]


@needs_bash
@pytest.mark.parametrize(("budget", "expected"), [("2.00", "2.00"), ("0.00", None), ("", None)])
def test_api_cap_reaches_the_cli_only_when_set(tmp_path, budget, expected):
    run = run_cli(tmp_path, [INIT, result()], budget=budget)
    pairs = dict(zip(run["args"], run["args"][1:], strict=False))
    assert pairs.get("--max-budget-usd") == expected


@needs_bash
@pytest.mark.parametrize(("attempt", "expected"), [("2", "2"), ("", "1")])
def test_the_cost_artifact_name_is_unchanged(tmp_path, attempt, expected):
    # A runner that leaves the attempt empty (Gitea's local exec does) still gets a name the dashboard reads.
    from scripts.office_dashboard import _COST

    run = run_cli(tmp_path, [INIT, result(cost=1.234)])
    out = tmp_path / "cost_output"
    env = {**os.environ, "LOG": run["outputs"]["execution_file"], "ROLE": "code-reviewer", "RUNNER_TEMP": str(tmp_path),
           "GITHUB_OUTPUT": str(out), "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": attempt}
    subprocess.run(["bash", "-c", step_script("cost")], env=env, check=True, capture_output=True)
    name = out.read_text(encoding="utf-8").strip().removeprefix("name=")
    assert re.fullmatch(rf"office-cost-123c-42-{expected}-code-reviewer-[0-9a-f]{{6}}", name), name
    assert _COST.match(name).groups() == ("123", "code-reviewer")


def test_github_keeps_the_action_and_gitea_gets_the_cli():
    for action_step in ("claude", "claude_api"):
        assert ON_GITHUB in step(action_step).split("\n      if: ", 1)[1].splitlines()[0]
        assert "uses: anthropics/claude-code-action@" in step(action_step)
    for cli_step in ("cli", "claude_cli", "claude_cli_api"):
        assert ON_GITEA in step(cli_step).split("\n      if: ", 1)[1].splitlines()[0]
    for cli_step in ("claude_cli", "claude_cli_api"):
        assert 'bash "$GITHUB_ACTION_PATH/run-cli.sh"' in step(cli_step)
        assert "continue-on-error: true" in step(cli_step)
    # Each run uses only its own credential.
    assert "run: unset ANTHROPIC_API_KEY;" in step("claude_cli")
    assert "CLAUDE_CODE_OAUTH_TOKEN: ${{ inputs.oauth_token }}" in step("claude_cli")
    assert "run: unset CLAUDE_CODE_OAUTH_TOKEN;" in step("claude_cli_api")
    assert "ANTHROPIC_API_KEY: ${{ inputs.api_key }}" in step("claude_cli_api")
    assert "BUDGET: ${{ steps.fallback.outputs.budget }}" in step("claude_cli_api")
    assert "LOG_NAME: claude-api-execution-output.json" in step("claude_cli_api")


def test_everything_after_the_run_reads_whichever_run_happened():
    text = ACTION.read_text(encoding="utf-8")
    for name in ("claude", "claude_api"):
        for use in (f"steps.{name}.outcome", f"steps.{name}.outputs.execution_file",
                    f"steps.{name}.outputs.structured_output"):
            twin = use.replace(f"steps.{name}.", f"steps.{name.replace('claude', 'claude_cli')}.")
            assert text.count(use) == text.count(twin), use


def test_the_cli_version_is_pinned():
    assert re.search(r"\n        version=\d+\.\d+\.\d+\n", step("cli"))
    install = step("cli")
    assert 'npm install --global --prefix "$dir"' in install and '"@anthropic-ai/claude-code@$version"' in install
