"""Claude Code `UserPromptSubmit` hook for the Remote Control timing (#1121): one local line per prompt taken.

Appends `rc_timing laptop=<NAME> accepted_at=<time>` to data/rc_timing.log, so the time from sending a prompt on the
phone to the laptop's session taking it can be read off. The hook JSON on stdin (the prompt is in it) is read and thrown
away unparsed, so Claude Code never blocks writing it. It sends nothing anywhere, prints nothing (a UserPromptSubmit
hook's output would reach the session) and always exits 0.

Run with `--event done` as a `Stop` hook (#1835), it appends `rc_timing laptop=<NAME> done_at=<time>` when a reply is
finished, so keep-warm can tell an idle session from one still answering. Exit 0 with no output never blocks or steers
the session. Any other argument is the `accepted` line.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "rc_timing.log"
MAX_LOG_BYTES = 256 * 1024
_NAME = re.compile(r"[A-Za-z0-9-]{1,15}")  # a Windows computer name; anything else is written as "unknown"


def line(computer: str | None, now: datetime, event: str = "accepted") -> str:
    name = (computer or "").strip().upper()
    name = name if _NAME.fullmatch(name) else "unknown"
    field = "done_at" if event == "done" else "accepted_at"
    return f"rc_timing laptop={name} {field}={now.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')}"


def event_from(argv: list[str]) -> str:
    """`done` only for exactly `--event done`; anything else is `accepted`, so a wrong argument can't fail the hook."""
    return "done" if argv == ["--event", "done"] else "accepted"


def append(path: Path, text: str) -> None:
    if path.is_file() and path.stat().st_size > MAX_LOG_BYTES:
        os.replace(path, path.with_name(path.name + ".1"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log:
        log.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdin.buffer.read()  # drained, never parsed or kept
    except BaseException:  # noqa: BLE001 - no stdin is fine
        pass
    try:
        event = event_from(sys.argv[1:] if argv is None else argv)
        append(LOG, line(os.environ.get("COMPUTERNAME"), datetime.now(timezone.utc), event))
    except BaseException:  # noqa: BLE001 - nothing may escape: Claude Code must never notice a failure here
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
