"""ARVEX link (#2000), DILSHAN's side of the lease: renew PRIVATE's lease while ARVEX runs here, then close it once.

`arvex_link.py keepalive` runs this; PRIVATE's server (arvex_link.py) closes its ARVEX when the renewals stop.
"""
from __future__ import annotations

import subprocess
import time

from arvex_link_wire import NO_WINDOW, RUNNING_SCRIPT, log

RENEW_S = 60.0  # DILSHAN's keepalive renews this often while its ARVEX runs
FIRST_S = 120.0  # DILSHAN's keepalive waits this long for its ARVEX to start before watching it
UNSURE_MAX = 5  # this many unsure checks in a row count as "stopped", so a broken check can't hold PRIVATE open


def _send(send, verb: str) -> dict | None:
    """One request from the keepalive; a missing tailnet address (sleep, a Tailscale reconnect) is no answer."""
    try:
        return send(verb)
    except OSError as exc:
        log(f"keepalive: {verb} failed ({type(exc).__name__})")
        return None


def keepalive(running, send, sleep=time.sleep, every: float = RENEW_S, first_s: float = FIRST_S,
              poll: float = 2.0) -> str:
    """DILSHAN: renew PRIVATE's lease while `running()` says this PC's ARVEX is up; when it isn't, close PRIVATE once.
    It first waits up to `first_s` for this PC's ARVEX to start, so starting before it never closes PRIVATE.
    `running()` answers True, False or None (unsure); unsure counts as running, but UNSURE_MAX in a row as stopped.
    A renewal that gets no answer or fails is simply tried again next time: PRIVATE closes by itself if they keep
    failing."""
    for _ in range(max(1, int(first_s / poll))):
        if running() is not False:
            break
        sleep(poll)
    unsure = 0
    while True:
        up = running()
        unsure = unsure + 1 if up is None else 0
        if up is False or unsure >= UNSURE_MAX:
            break
        _send(send, "renew")
        sleep(every)
    got = _send(send, "close")
    return got["said"] if got else "no answer"


def running_here(powershell=None) -> bool | None:
    """This PC's ARVEX is running (RUNNING_SCRIPT): True, False, or None when the check itself failed."""
    run = powershell or (lambda script: subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
        timeout=20, creationflags=NO_WINDOW).stdout.strip())
    try:
        out = run(RUNNING_SCRIPT)
    except (OSError, subprocess.SubprocessError):
        return None
    return int(out) > 0 if out.isdigit() else None
