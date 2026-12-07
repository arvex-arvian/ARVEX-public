"""Claude Code `PreToolUse` hook (#1377): refuses shell calls with a heredoc or an `&&` chain.

Those two raise "Quoted text in this command can't be checked" Allow pop-ups on Dilshan's phone, and a written rule
alone did not hold. A `Bash` or `PowerShell` call whose command has `<<` or `&&` outside quotes is blocked with exit 2
and a one-line reason on stderr, which Claude Code hands back to the agent. `&&` or `<<` inside a quoted string (a
commit message) is fine, but a heredoc inside `"$(...)"` is still a heredoc. Everything else exits 0 with no output.

It fails open: bad or empty JSON, or any error in here, exits 0, so a guard bug never stops the office. Standard
library only, so it starts fast.
"""

from __future__ import annotations

import json
import sys

SHELLS = {"Bash": "\\", "PowerShell": "`"}  # tool name -> its escape character
PATTERNS = ("&&", "<<")
REASON = "Split this into one command per call, or write a script file and run it."
MAX_STDIN = 1024 * 1024


def blocked_pattern(command: str, escape: str = "\\") -> str | None:
    """`&&` or `<<` if the command has it outside quotes, else None.

    A stack of contexts: "" (top level) and "(" (inside `$(...)` or a subshell) are unquoted; "'" and '"' are quoted.
    """
    stack = [""]
    i, n = 0, len(command)
    while i < n:
        c, top = command[i], stack[-1]
        if top == "'":
            if c == "'":
                stack.pop()
            i += 1
            continue
        if c == escape:
            i += 2
            continue
        if top == '"':
            if c == '"':
                stack.pop()
            elif command.startswith("$(", i):
                stack.append("(")
                i += 1
            i += 1
            continue
        if c in "'\"":
            stack.append(c)
        elif c == "#" and (i == 0 or command[i - 1].isspace()):
            end = command.find("\n", i)  # a comment runs to the end of the line
            i = n if end < 0 else end
            continue
        elif command.startswith(PATTERNS, i):
            return command[i : i + 2]
        elif c == "(":
            stack.append("(")
        elif c == ")" and top == "(":
            stack.pop()
        i += 1
    return None


def check(raw: str) -> str | None:
    """The reason to block this hook call, or None to let it through."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        return None
    escape = SHELLS.get(data.get("tool_name"))
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if escape and isinstance(tool_input, dict) else None
    if not isinstance(command, str) or blocked_pattern(command, escape) is None:
        return None
    return REASON


def main() -> int:
    try:
        # Bytes, not text: Windows would decode stdin as cp1252 and fail open on any non-ASCII command.
        reason = check(sys.stdin.buffer.read(MAX_STDIN).decode("utf-8", errors="replace"))
        if reason:
            print(reason, file=sys.stderr)
            return 2
    except BaseException:  # noqa: BLE001 - fail open: a guard bug must never stop the office
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
