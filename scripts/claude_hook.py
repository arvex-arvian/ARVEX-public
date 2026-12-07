"""Claude Code hook for ARVEX (#65): tells ARVEX a session stopped or needs an answer.

Claude Code runs this with the hook JSON on stdin. Only the event name and the folder name are sent,
to 127.0.0.1. Never the message, the last reply or the transcript. Standard library only, so it starts
fast, and it always exits 0 with no output, so it can never block or break Claude Code (ARVEX may be off).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
TOKEN_ENV = "ARVEX_CLAUDE_HOOK_TOKEN"
PORT_ENV = "ARVEX_PORT"
DEFAULT_PORT = 8765
MAX_STDIN = 64 * 1024
MAX_PROJECT = 80
JOB_ENV = "ARVEX_CLAUDE_JOB"  # set on Claude Code jobs ARVEX started itself (#72); ARVEX announces those
EVENTS = {"Stop": "stop", "Notification": "notification"}


def env_file_value(env_file: Path, name: str) -> str:
    """`NAME=value` from a .env file ('' if missing)."""
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() == name:
            return value.strip().strip("'\"")
    return ""


def find_setting(name: str, root: Path = ROOT) -> str:
    return os.environ.get(name, "").strip() or env_file_value(root / ".env", name)


def find_token(root: Path = ROOT) -> str:
    """The environment, then .env, then data/claude_hook_token (the same order as the skill)."""
    token = find_setting(TOKEN_ENV, root)
    if token:
        return token
    try:
        return (root / "data" / "claude_hook_token").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def find_port(root: Path = ROOT) -> int:
    try:
        return int(find_setting(PORT_ENV, root) or DEFAULT_PORT)
    except ValueError:
        return DEFAULT_PORT


def build_payload(raw: str) -> dict | None:
    """{"event", "project"} from the hook JSON, or None for anything else. Reads nothing more."""
    data = json.loads(raw)
    event = EVENTS.get(data.get("hook_event_name")) if isinstance(data, dict) else None
    cwd = data.get("cwd") if event else None
    if not isinstance(cwd, str):
        return None
    project = PureWindowsPath(cwd).name[:MAX_PROJECT]  # also splits a Windows path on Linux
    return {"event": event, "project": project} if project else None


def send(payload: dict, token: str, port: int) -> None:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/claude-code/hook",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-ARVEX-Hook-Token": token},
        method="POST",
    )
    # No proxy: this must reach 127.0.0.1 even when Windows or the environment sets one for everything else.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    opener.open(request, timeout=2).close()


def main() -> int:
    try:
        if os.environ.get(JOB_ENV) == "1":
            return 0
        payload = build_payload(sys.stdin.read(MAX_STDIN))
        token = find_token()
        if payload and token:
            send(payload, token, find_port())
    except BaseException:  # noqa: BLE001 - nothing may escape: Claude Code must never notice a failure here
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
