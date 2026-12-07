"""#1367: live_lines.py turns the CLI's stream-json into short, safe job-log lines, and never fails the job."""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / ".github" / "actions" / "role" / "live_lines.py"
_spec = importlib.util.spec_from_file_location("live_lines", PATH)
live = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(live)


def tool(name: object, **given: object) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": given}]}}


def said(text: object) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


@pytest.mark.parametrize(("msg", "lines"), [
    (tool("Read", file_path="arvex/reply.py"), ["| Read: arvex/reply.py"]),
    (tool("Grep", pattern="def main", path="arvex"), ["| Grep: arvex"]),
    (tool("Glob", pattern="**/*.py"), ["| Glob: **/*.py"]),
    (tool("Bash", command="pytest -q\nrm -rf /", description="x"), ["| Bash: pytest -q"]),
    (tool("Write", file_path="a.py", content="print('secret body')"), ["| Write: a.py"]),
    (tool("TodoWrite", todos=[{"content": "plan"}]), ["| TodoWrite"]),
    (said("\n\nFirst line.\nSecond line."), ["| Claude: First line."]),
    (said("   "), []),
])
def test_one_line_per_tool_call_and_text(msg, lines):
    assert live.line_for(msg) == lines


@pytest.mark.parametrize("msg", [
    {"type": "user", "message": {"content": [{"type": "tool_result", "content": "file body"}]}},
    {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "private"}]}},
    {"type": "system", "subtype": "init", "model": "m"}, {"type": "result", "result": "done"},
    {"type": "assistant"}, {"type": "assistant", "message": {"content": "text"}}, {"type": "assistant", "message": [1]},
    [1, 2], "text", None, 3,
])
def test_everything_but_assistant_steps_prints_nothing(msg):
    assert live.line_for(msg) == []


def test_odd_blocks_are_skipped_not_fatal():
    msg = {"type": "assistant", "message": {"content": [None, 3, {"type": "tool_use"}, {"type": "tool_use", "name": "X",
                                                                                      "input": "s"}]}}
    assert live.line_for(msg) == ["| tool", "| X"]


def test_long_lines_are_cut_and_escapes_dropped():
    [line] = live.line_for(tool("Bash", command="echo" + " hello" * 100))
    assert len(line) == len(live.PREFIX) + live.LINE_CHARS and line.endswith("…")
    [line] = live.line_for(said("\x1b[31mred\x1b[0m\tand\x07bell ::error::x"))
    assert line == "| Claude: red and bell ::error::x"
    for brk in ("\r", " ", "\x85", "\x0b"):  # anything that could start a new log line ends this one
        assert live.line_for(said(f"one{brk}::error::x")) == ["| Claude: one"]


@pytest.mark.parametrize("secret", [
    # Split literals: the secret scanner must not see a token-shaped string in the diff.
    "sk-" + "ant-api03-FAKEfake0123456789", "gh" + "p_FAKEfake0123456789abcd", "github" + "_pat_FAKE0123456789abc",
    "ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "0123456789abcdef0123456789abcdef01",
    "Fk3jD9sLq2Wm8Zx7Pv4Tn6Rb1Yc5Ha0Ge",
])
def test_token_shapes_are_hidden(secret):
    assert secret not in live.mask(f"curl -d x={secret} {secret} ")  # gitleaks:allow (fake tokens)


@pytest.mark.parametrize(("text", "shown"), [
    ("curl -H 'Authorization: Bearer abcdefgh123'", "curl -H 'Authorization: ***"),
    ("gh auth login --with-token abc123", "gh auth login --with-token ***"),
    ("export GITEA_TOKEN=abc123 && run", "export GITEA_TOKEN=*** && run"),
    ("mysql --password=hunter2 db", "mysql --password=*** db"),
    ("git clone https://bot:pw@host/r.git", "git clone https://***@host/r.git"),
    ("pytest tests/test_role_cli_live.py -q", "pytest tests/test_role_cli_live.py -q"),
])
def test_mask_keeps_plain_commands_readable(text, shown):
    assert live.mask(text) == shown


class _Stdin:
    """Hands out lines and records what was printed before each read, to prove each line is flushed at once."""

    def __init__(self, lines: list[bytes], out: io.StringIO) -> None:
        self.lines, self.out, self.seen = lines, out, []

    def __iter__(self):
        for raw in self.lines:
            self.seen.append(self.out.getvalue())
            yield raw


class _Out(io.StringIO):
    def reconfigure(self, **kwargs: object) -> None:
        pass

    def write(self, text: str) -> int:
        self.pending = getattr(self, "pending", "") + text
        return len(text)

    def flush(self) -> None:
        super().write(getattr(self, "pending", ""))
        self.pending = ""


def test_main_flushes_each_line_and_skips_bad_ones(monkeypatch):
    out = _Out()
    rows = [b"not json\n", json.dumps(tool("Read", file_path="a.py")).encode() + b"\n", b"\xff\xfe{\n",
            json.dumps(said("hi")).encode() + b"\n", b"[]\n"]
    stdin = _Stdin(rows, out)
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": stdin})())
    monkeypatch.setattr(sys, "stdout", out)
    assert live.main() == 0
    assert stdin.seen[2] == "| Read: a.py\n"  # printed before the next line was read, not at the end
    assert out.getvalue() == "| Read: a.py\n| Claude: hi\n"


def test_main_exits_0_when_its_output_breaks(monkeypatch):
    class Broken(_Out):
        def flush(self) -> None:
            raise BrokenPipeError

        def fileno(self) -> int:
            raise OSError("no fd")

    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": [json.dumps(said("hi")).encode()]})())
    monkeypatch.setattr(sys, "stdout", Broken())
    assert live.main() == 0


def test_runs_standalone_with_isolated_python(tmp_path):
    feed = b"junk\n" + json.dumps(tool("Bash", command="ls")).encode() + b"\n"
    done = subprocess.run([sys.executable, "-I", "-u", str(PATH)], input=feed, cwd=tmp_path, capture_output=True,
                          timeout=60)
    assert (done.returncode, done.stdout.decode("utf-8").splitlines(), done.stderr) == (0, ["| Bash: ls"], b"")
