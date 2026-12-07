"""The office's paid API fallback (#995): runs only on a usage-limit failure, under a daily cap only if one is set."""

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ACTION = Path(__file__).resolve().parents[1] / ".github" / "actions" / "role" / "action.yml"
WORKFLOWS = ACTION.parents[2] / "workflows"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")


def step_text(step_id: str) -> str:
    """One step of the composite action, as text (PyYAML isn't a dependency)."""
    text = ACTION.read_text(encoding="utf-8")
    start = text.index(f"      id: {step_id}\n")
    begin = text.rindex("\n    - ", 0, start)
    end = text.find("\n    - ", start)
    return text[begin:end if end != -1 else None]


def step_text_named(name: str) -> str:
    text = ACTION.read_text(encoding="utf-8")
    start = text.index(f"    - name: {name}\n")
    end = text.find("\n    - ", start + 1)
    return text[start:end if end != -1 else None]


def fallback_script() -> str:
    lines = []
    for line in step_text("fallback").split("      run: |\n", 1)[1].splitlines():
        if line.strip() and not line.startswith(" " * 8):
            break
        lines.append(line[8:])
    return "\n".join(lines) + "\n"


def run_check(tmp_path: Path, result: str, spent_cents: int, daily: str = "20", per_run: str = "2",
              subtype: str = "error", earlier: str = "", artifacts: tuple[str, ...] = ()) -> dict:
    script = fallback_script().replace("${{ inputs.role }}", "developer")
    (tmp_path / "fb.sh").write_text(script, encoding="utf-8")
    log = tmp_path / "log.json"
    read = {"type": "user", "message": {"content": [{"type": "tool_result", "content": earlier}]}}
    events = [read] if earlier else []
    events.append({"type": "result", "subtype": subtype, "is_error": True, "result": result})
    log.write_text(json.dumps(events), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [f"office-apicost-{spent_cents}c-1-1-dev-abc123", *artifacts]
    (bin_dir / "gh").write_text("#!/bin/bash\n" + "".join(f"echo '{now} {name}'\n" for name in lines)
                                + "echo '2020-01-01T00:00:00Z office-apicost-99999c-9-1-dev-abc123'\n")
    (bin_dir / "gh").chmod(0o755)
    out = tmp_path / "out"
    out.unlink(missing_ok=True)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "LOG": str(log), "DAILY": daily,
           "PER_RUN": per_run, "GITHUB_OUTPUT": str(out), "GITHUB_REPOSITORY": "a/b",
           "GITHUB_RUN_ID": "7", "GITHUB_RUN_ATTEMPT": "1", "ROLE": "developer"}
    subprocess.run(["bash", "-eo", "pipefail", str(tmp_path / "fb.sh")], env=env, check=True, capture_output=True)
    text = out.read_text() if out.exists() else ""
    result = dict(line.split("=", 1) for line in text.splitlines() if line)
    if result:
        assert re.fullmatch(r"7-1-developer-[0-9a-f]{6}", result.pop("id"))
        reserve = result.pop("reserve")
        if daily not in ("", "0"):
            cents = round(float(result["budget"]) * 100)
            assert reserve.startswith(f"office-apireserve-{cents}c-7-1-developer-"), reserve
        else:
            assert reserve == ""
    return result


def test_usage_limit_under_cap_falls_back_with_a_per_run_cap(tmp_path):
    assert run_check(tmp_path, "Claude AI usage limit reached|1730000000", 750) == {
        "go": "true", "budget": "2.00", "budget_arg": "--max-budget-usd 2.00"}


def test_other_failures_never_spend_money(tmp_path):
    assert run_check(tmp_path, "something broke", 0) == {}


def test_daily_cap_is_hard(tmp_path):
    assert run_check(tmp_path, "You've hit your weekly limit", 2000) == {}


def test_last_dollars_cap_the_run(tmp_path):
    assert run_check(tmp_path, "You've hit your weekly limit", 1950) == {
        "go": "true", "budget": "0.50", "budget_arg": "--max-budget-usd 0.50"}


def test_text_the_run_read_never_counts_as_a_usage_limit(tmp_path):
    # The run read the docs (which talk about usage limits), then ran out of turns: no paid rerun.
    docs = "the office pauses after a usage limit; limit reached means wait"
    assert run_check(tmp_path, "", 0, subtype="error_max_turns", earlier=docs) == {}
    assert run_check(tmp_path, "Claude AI usage limit reached", 0, subtype="error_max_turns") == {}
    assert run_check(tmp_path, "API Error: 500", 0, earlier=docs) == {}


def test_daily_cap_alone_gives_each_run_a_quarter_of_whats_left(tmp_path):
    # Spend is counted when runs end, so runs starting together can't each take the whole rest.
    assert run_check(tmp_path, "You've hit your weekly limit", 0, per_run="0") == {
        "go": "true", "budget": "5.00", "budget_arg": "--max-budget-usd 5.00"}


def test_runs_still_going_count_at_their_reserved_budget(tmp_path):
    # Run A reserved $10 and hasn't finished; run B reserved $5 and finished at $1: $1 + $1.50 + $10 spent.
    going = ("office-apireserve-1000c-5-1-qa-aaaaaa", "office-apireserve-500c-6-1-dev-bbbbbb",
             "office-apicost-100c-6-1-dev-bbbbbb")
    assert run_check(tmp_path, "You've hit your weekly limit", 150, per_run="0", artifacts=going) == {
        "go": "true", "budget": "1.88", "budget_arg": "--max-budget-usd 1.88"}


def test_a_rate_limit_is_not_the_usage_limit(tmp_path):
    assert run_check(tmp_path, "API Error: Rate limit reached for requests", 0) == {}


def test_cleanup_keeps_the_roles_inputs(tmp_path):
    # Triage, ideas and lessons write their board snapshots into .office/ before the role runs.
    assert "git clean -qfd -e .office" in step_text_named("Clean up after the Max run")
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    (repo / "kept.txt").write_text("a", encoding="utf-8")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    (repo / ".office").mkdir()
    (repo / ".office" / "board.md").write_text("board", encoding="utf-8")
    (repo / "half-done.py").write_text("x", encoding="utf-8")
    (repo / "kept.txt").write_text("edited", encoding="utf-8")
    run = step_text_named("Clean up after the Max run").split("run: ", 1)[1].strip()
    subprocess.run(["bash", "-c", run], cwd=repo, check=True)
    assert (repo / ".office" / "board.md").exists() and not (repo / "half-done.py").exists()
    assert (repo / "kept.txt").read_text(encoding="utf-8") == "a"


def test_no_cap_unless_one_is_set(tmp_path):
    # Dilshan's rule (28 Oct): no limits unless he asks. 0 means no cap, and spend isn't even read.
    assert run_check(tmp_path, "You've hit your weekly limit", 99999, daily="0", per_run="0") == {
        "go": "true", "budget": "0.00", "budget_arg": ""}


def test_caps_default_to_none():
    inputs = ACTION.read_text(encoding="utf-8").split("\noutputs:", 1)[0]
    for name in ("api_daily_usd", "api_run_usd"):
        assert re.search(rf'\n  {name}:\n    description: [^\n]*\n    default: "0"\n', inputs), name
    for wf in WORKFLOWS.glob("*.yml"):
        text = wf.read_text(encoding="utf-8")
        assert text.count("api_key: ${{ vars.OFFICE_API_FALLBACK") == text.count(
            "api_daily_usd: ${{ vars.OFFICE_API_DAILY_USD || '0' }}"), wf.name


def test_fallback_is_off_unless_the_variable_says_on():
    for wf in WORKFLOWS.glob("*.yml"):
        for line in wf.read_text(encoding="utf-8").splitlines():
            if "ANTHROPIC_API_KEY" in line and "api_key:" in line:
                assert "vars.OFFICE_API_FALLBACK == 'on' && secrets.ANTHROPIC_API_KEY" in line, wf.name
    api = step_text("claude_api")
    go = "      if: always() && steps.fallback.outputs.go == 'true' && github.server_url"
    assert f"{go} == 'https://github.com'\n" in api
    cli = step_text("claude_cli_api")
    assert f"{go} != 'https://github.com'\n" in cli
    assert "BUDGET: ${{ steps.fallback.outputs.budget }}" in cli
    assert "${{ steps.fallback.outputs.budget_arg }}" in api.split("claude_args: |", 1)[1]
