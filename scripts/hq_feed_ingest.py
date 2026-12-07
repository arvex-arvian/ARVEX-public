"""HQ feed ingest (#1905): the office server takes PRIVATE's bug watch feed.

serve.py (127.0.0.1:8770, behind `tailscale serve`, never funnel) calls `ingest(path, headers, body)` for
`POST /hq/api/feed/private`. It checks the sender, the size and the shape, allowlists the content again with
bug_watch_privacy, stamps `beat` with the server's own time (no clock skew), and writes one fixed file atomically.
It never reads, runs or opens anything the sender names. No secret in the repo: the tailnet authenticates the peer
and the `Tailscale-User-Login` header that `tailscale serve` adds must equal OFFICE_TAILSCALE_LOGIN, set on the server.
Standard library only, like hq_jobs.py.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import time
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bug_watch_feed_io import write_atomic  # noqa: E402
from bug_watch_privacy import clean_feed  # noqa: E402

PATH = "/hq/api/feed/private"
OUT = Path(r"C:\gitea\www\office\bugs\events-private.json")
MAX_BYTES = 256 * 1024
HOST_OK = ("dilshan.example-tailnet.ts.net", "dilshan.example-tailnet.ts.net:443", "127.0.0.1:8770", "localhost:8770")


def _reply(status: int, error: str | None = None) -> tuple[int, bytes]:
    body = {"ok": True} if error is None else {"ok": False, "error": error}
    return status, json.dumps(body).encode("utf-8")


def ingest(path: str, headers: Mapping[str, str], body: bytes, out: Path = OUT,
           now: float | None = None, login: str | None = None) -> tuple[int, bytes]:
    """(status, JSON body) for a POST. Nothing is written unless every check passes."""
    if path != PATH:
        return _reply(404, "not-found")
    expected = (os.environ.get("OFFICE_TAILSCALE_LOGIN", "") if login is None else login).strip()
    given = headers.get("Tailscale-User-Login", "").strip()
    if not expected or not given or not hmac.compare_digest(given.encode(), expected.encode()):
        return _reply(403, "forbidden")  # not through tailscale serve, or not Dilshan's own tailnet login
    if headers.get("Host", "").lower() not in HOST_OK:
        return _reply(403, "forbidden")
    if headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
        return _reply(400, "bad-type")
    if len(body) > MAX_BYTES:
        return _reply(413, "too-big")
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):  # ValueError includes UnicodeDecodeError; deep nesting is bad json too
        return _reply(400, "bad-json")
    if not isinstance(data, dict) or data.get("host") != "private" or not isinstance(data.get("events"), list):
        return _reply(400, "bad-shape")
    feed = clean_feed(data, "private")
    feed["beat"] = time.time() if now is None else now
    try:
        write_atomic(out, feed)
    except OSError:
        return _reply(500, "write-failed")
    return _reply(200)
