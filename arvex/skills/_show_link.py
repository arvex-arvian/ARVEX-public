"""The route check of the room show (#1719): the leader (PRIVATE) and the follower (DILSHAN) must hold the same
`screens.json` route (`route_sha256`: its screens and shows only) and the same runner version before the follower
may play. Pure functions: no network here.

The messages ride the signed show link (`_show_wire.py`, `_show_udp.py`, part C2). A follower refuses `show_play`
unless it has just accepted a hello with a matching hash, so DILSHAN never plays an old route.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

SHA_RE = re.compile(r"[0-9a-f]{64}")
RUNNER = "c2.1"  # the sand runner's version: both PCs must draw the same timeline (joined play, part C2)


@dataclass(frozen=True)
class PeerCheck:
    ok: bool
    reason: str  # a short plain phrase for the log and the push; never a path or message text
    push: bool = field(default=True, compare=False)  # False: known and expected (no link yet), log it only


def route_sha256(cfg: dict[str, Any]) -> str:
    """sha256 of the route's `screens` and `shows` only, as canonical JSON, so the private fields a PC fills in
    (follower and WLED addresses) never make two copies of the same route look different."""
    part = {"screens": cfg.get("screens"), "shows": cfg.get("shows")}
    text = json.dumps(part, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hello(sha256: str, runner: str) -> dict[str, str]:
    return {"type": "show_hello", "sha256": sha256, "runner": runner}


def compare_route(local_sha: str, local_runner: str, reply: Any) -> PeerCheck:
    """Judge the follower's `show_hello_ok` against ours. Anything odd is "not ok", so the leader plays solo."""
    if not isinstance(reply, dict) or reply.get("type") != "show_hello_ok":
        return PeerCheck(False, "follower unreachable")
    sha, runner = reply.get("sha256"), reply.get("runner")
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha) or not isinstance(runner, str):
        return PeerCheck(False, "follower unreachable")
    if sha != local_sha:
        return PeerCheck(False, "route mismatch on DILSHAN")
    if runner != local_runner:
        return PeerCheck(False, "runner version mismatch on DILSHAN")
    return PeerCheck(True, "")


def follower_may_play(accepted_sha: str | None, local_sha: str | None) -> bool:
    """The follower's rule for `show_play`: only right after a hello whose hash matches its own file."""
    return accepted_sha is not None and accepted_sha == local_sha
