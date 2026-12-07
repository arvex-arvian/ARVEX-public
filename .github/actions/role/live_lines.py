"""One short job-log line per step while a role runs on the Claude Code CLI (#1367).

run-cli.sh keeps the CLI's stream-json in its raw file through `tee` and pipes a copy here, so the job log (HQ's JOBS
tab, Gitea) shows what the agent is doing. Only tool names with their file or command, and the first line of each text
message, are printed: never tool results, file contents or env. Token-like text is hidden, every line is cut short and
starts with "| ", so nothing in it can act as a workflow command. This can't fail the job: a bad line is skipped, and
it always exits 0. Standard library only, no files or network, so the action stays self-contained.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

PREFIX = "| "  # not a space: the runner trims leading spaces before it looks for "::"
LINE_CHARS = 120
RAW_CHARS = 1000  # cut before the patterns run, so a huge line can't stall the job
HIDDEN = "***"
TARGETS = ("file_path", "path", "pattern", "command", "url")

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
# Kept in line with scripts/hq_jobs_redact.py, which HQ's server runs as the second layer.
_KNOWN_SHAPES = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{10,}|github_pat_\w{10,}|glpat-[\w-]{10,}|xox[abeoprs]-[\w-]{8,}|AKIA[0-9A-Z]{12,}"
    r"|sk-[A-Za-z0-9_-]{8,}|eyJ[\w-]{6,512}\.[\w-]{6,}(?:\.[\w-]+)?)")
_SCHEME = re.compile(r"(?i)\b(bearer|basic|token)(\s+)[A-Za-z0-9._~+/=-]{8,}")
_HEADER = re.compile(r"(?i)\b((?:proxy-)?authorization|x-api-key|private-token|cookie)([\"']?\s*[:=]\s*)\S.*$")
_SECRET_WORD = (r"passw(?:or)?d|passphrase|pwd|secret|token|api[-_.]?key|access[-_.]?key|private[-_.]?key"
                r"|credential|auth[-_.]?key")
_KEY_VALUE = re.compile(
    rf"(?i)([\w.-]{{0,64}}(?:{_SECRET_WORD})[\w.-]{{0,64}}[\"']?\s*[:=]\s*)(?:\"[^\"]*\"?|'[^']*'?|[^\s,;&]+)")
_FLAG = re.compile(rf"(?i)(?<![\w-])(--?[\w-]{{0,32}}(?:{_SECRET_WORD}|pass)[\w-]{{0,32}}[\s=]+)[^\s-]\S*")
_URL_LOGIN = re.compile(r"(?<=://)[^/\s@]+@")
_HEX = re.compile(r"\b[0-9a-fA-F]{32,}\b")
_LONG_RUN = re.compile(r"(?=[A-Za-z0-9+_=-]*\d)(?=[A-Za-z0-9+_=-]*[a-z])(?=[A-Za-z0-9+_=-]*[A-Z])[A-Za-z0-9+_=-]{32,}")


def mask(text: str) -> str:
    """Token-like text -> ***. Names and plain commands stay readable."""
    text = _HEADER.sub(rf"\1\2{HIDDEN}", text)
    text = _KNOWN_SHAPES.sub(HIDDEN, text)
    text = _SCHEME.sub(rf"\1\2{HIDDEN}", text)
    text = _KEY_VALUE.sub(rf"\1{HIDDEN}", text)
    text = _FLAG.sub(rf"\1{HIDDEN}", text)
    text = _URL_LOGIN.sub(f"{HIDDEN}@", text)
    text = _HEX.sub(HIDDEN, text)
    return _LONG_RUN.sub(HIDDEN, text)


def _clean(text: str) -> str:
    """The first non-empty line, without escapes or control characters, masked and cut to LINE_CHARS."""
    first = next((part for part in str(text).splitlines() if part.strip()), "")
    first = _CONTROL.sub(" ", _ANSI.sub("", first[:RAW_CHARS])).strip()
    first = mask(first)
    return first if len(first) <= LINE_CHARS else first[:LINE_CHARS - 1] + "…"


def line_for(msg: Any) -> list[str]:
    """The job-log lines for one stream-json message; [] prints nothing. Only assistant messages are read."""
    if not isinstance(msg, dict) or msg.get("type") != "assistant" or not isinstance(msg.get("message"), dict):
        return []
    content = msg["message"].get("content")
    lines = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            name = _clean(block.get("name") or "tool")[:40]
            given = block.get("input") if isinstance(block.get("input"), dict) else {}
            target = next((given[key] for key in TARGETS if isinstance(given.get(key), str) and given[key].strip()), "")
            lines.append(PREFIX + _clean(f"{name}: {target}" if target else name))
        elif block.get("type") == "text" and _clean(block.get("text") or ""):
            lines.append(PREFIX + _clean("Claude: " + str(block.get("text")).strip()))
    return lines


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows Python may default to cp1252
        for raw in sys.stdin.buffer:
            try:
                lines = line_for(json.loads(raw.decode("utf-8", errors="replace")))
            except Exception:  # noqa: BLE001 - a line that isn't stream-json is skipped, never fatal
                continue
            for line in lines:
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
    except Exception:  # noqa: BLE001 - a broken stdout or anything else: stop quietly, run-cli.sh drains the rest
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # no "Broken pipe" at exit
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
