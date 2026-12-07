"""The PreToolUse guard that refuses heredocs and `&&` chains (#1377). Offline, starts no shell."""

from __future__ import annotations

import io
import json
import sys

import pytest

from scripts import command_guard
from scripts.command_guard import REASON, blocked_pattern


def run(monkeypatch, capsys, raw: str | bytes) -> tuple[int, str, str]:
    data = raw if isinstance(raw, bytes) else raw.encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))
    code = command_guard.main()
    out = capsys.readouterr()
    return code, out.out, out.err


def call(command: str, tool: str = "Bash") -> str:
    return json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}})


@pytest.mark.parametrize(
    "command",
    [
        "cat > notes.txt <<'EOF'\nhello\nEOF",
        "python - <<EOF\nprint(1)\nEOF",
        'git commit -m "$(cat <<\'EOF\'\nFix the thing\nEOF\n)"',  # a heredoc inside "$(...)" is still a heredoc
        "cd repo && git status",
        "ruff check . && python -m pytest",
        "(cd repo && ls)",
        "echo 'one' && echo \"two\"",
    ],
)
def test_heredocs_and_and_chains_are_blocked(monkeypatch, capsys, command):
    code, out, err = run(monkeypatch, capsys, call(command))
    assert (code, out, err.strip()) == (2, "", REASON)


def test_powershell_and_chain_is_blocked(monkeypatch, capsys):
    code, _, err = run(monkeypatch, capsys, call("cd C:\\repo && git status", tool="PowerShell"))
    assert (code, err.strip()) == (2, REASON)


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "ruff check .",
        'git commit -m "Run lint && tests; cat <<EOF stays text"',
        "git commit -m 'a && b << c'",
        'echo "she said \\"a && b\\""',
        "echo a \\&\\& b",
        "ls 2>&1 | head",
        "cmd1; cmd2 || cmd3",  # out of scope: only && and << are blocked
        "ls  # a && b in a comment",
        # how a reviewer with no Write tool posts: multi-line text in one quoted --body
        'gh pr comment 1 --body "### qa\nDilshan\'s: ruff && pytest pass.\n# not a comment\n`a << b`"',
        "",
    ],
)
def test_single_commands_and_quoted_text_pass_silently(monkeypatch, capsys, command):
    assert run(monkeypatch, capsys, call(command)) == (0, "", "")


def test_powershell_backtick_escapes_a_quote(monkeypatch, capsys):
    assert run(monkeypatch, capsys, call('Write-Host "say `"a && b`" now"', tool="PowerShell")) == (0, "", "")
    assert blocked_pattern('Write-Host "x`"" && dir', "`") == "&&"


@pytest.mark.parametrize("tool", ["Read", "Write", "Edit", "Grep"])
def test_other_tools_pass_even_with_the_patterns(monkeypatch, capsys, tool):
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": "a && b", "content": "x <<EOF"}})
    assert run(monkeypatch, capsys, raw) == (0, "", "")


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[1, 2]",
        json.dumps({"tool_name": "Bash"}),
        json.dumps({"tool_name": "Bash", "tool_input": "a && b"}),
        json.dumps({"tool_name": "Bash", "tool_input": {"command": ["a", "&&", "b"]}}),
        b"\xff\xfe broken bytes",
    ],
)
def test_bad_input_fails_open(monkeypatch, capsys, raw):
    assert run(monkeypatch, capsys, raw) == (0, "", "")


def test_an_internal_error_fails_open(monkeypatch, capsys):
    def boom(raw):
        raise RuntimeError("guard bug")

    monkeypatch.setattr(command_guard, "check", boom)
    assert run(monkeypatch, capsys, call("a && b")) == (0, "", "")


def test_non_ascii_command_is_still_checked(monkeypatch, capsys):
    code, _, _ = run(monkeypatch, capsys, call("echo 'Dilshan’s café' && ls"))
    assert code == 2
