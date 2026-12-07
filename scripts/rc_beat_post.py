"""Posting the RC heartbeat to DILSHAN's phone server, for scripts/rc_keepwarm.py (#1121): the address check, the
POST (no proxy, no redirects) and the keep-warm switch in the reply. rc_keepwarm.py re-exports these names.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from arvex.watch.office_state import _iso
from arvex.watch.rc_warm import URL_ENV
from arvex.watch.runner_report import parse_runner

POST_TIMEOUT = 3.0
MAX_REPLY = 256
PAUSE_STATE = Path(r"C:\gitea-runner\pause\private_pause_state.json")  # private_pause.py's state on PRIVATE (#1665)
STATE_STALE = 180.0  # seconds: private_pause.py saves its state every minute, so an older file means it stopped


class Setup(Exception):
    """Something the script needs isn't right; the message is safe to print."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an error: urllib would send the Authorization header on to the new host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_beat(url: str, body: bytes, token: str) -> bytes | None:
    """POST the beat to DILSHAN. No proxy and no redirects: the token goes straight to that address, or not at all."""
    request = urllib.request.Request(f"{url.rstrip('/')}/api/rc/beat", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=POST_TIMEOUT) as reply:
            return reply.read(MAX_REPLY)
    except (OSError, ValueError, urllib.error.URLError):  # down, refused, a 4xx/5xx: DILSHAN then sees an old beat
        return None


def beat_url(value: str) -> str:
    """DILSHAN's phone server: https on its tailnet name only, so the token never goes anywhere else."""
    parsed = urlparse(value.strip())
    try:
        parsed.port  # noqa: B018 - raises on a bad port
    except ValueError:
        raise Setup(f"{URL_ENV} has a bad port") from None
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".ts.net") or parsed.path not in ("", "/"):
        raise Setup(f"{URL_ENV} must be DILSHAN's https://<name>.ts.net address")
    return value.strip()


def runner_field(now: datetime, path: Path | None = None) -> dict[str, Any] | None:
    """PRIVATE's runner pause for the beat (#1665), from private_pause.py's state file: state, reason, since. None
    when that file is missing, unreadable or older than STATE_STALE (the pause controller stopped, so its last word
    must not keep the offline alarms quiet), or doesn't pass DILSHAN's own check."""
    try:
        target = path or PAUSE_STATE
        if now.timestamp() - target.stat().st_mtime > STATE_STALE:
            return None
        st = json.loads(target.read_text(encoding="utf-8"))
        state = st.get("mode") or "running"
        since = datetime.fromtimestamp(float(st.get("since") or now.timestamp()), tz=timezone.utc)
    except (OSError, ValueError, AttributeError, TypeError, OverflowError):
        return None
    reason = None if state == "running" else st.get("reason")
    return parse_runner({"state": state, "reason": reason, "since": _iso(since)}, now)


def beat_body(beat: dict[str, Any], now: datetime, path: Path | None = None) -> bytes:
    """The beat to post, with the runner pause when there is one."""
    runner = runner_field(now, path)
    return json.dumps(beat if runner is None else {**beat, "runner": runner}).encode()


def switch_from(reply: bytes | None) -> bool | None:
    try:
        data = json.loads(reply) if reply else None
    except (ValueError, UnicodeDecodeError):
        return None
    value = data.get("keepwarm") if isinstance(data, dict) else None
    return {"on": True, "off": False}.get(value) if isinstance(value, str) else None
