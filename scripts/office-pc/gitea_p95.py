"""Gitea speed number (#1903): about 20 timed reads of one fixed Gitea API call, then p95 and PASS/FAIL against 5 s.

Run it by hand: `python gitea_p95.py` (the office PC reads the robot's token from C:\\gitea\\secrets\\bot-token.txt,
or pass --token-file). Exit 0 on PASS, 1 on FAIL (p95 over 5 s, or Gitea unreachable), 2 when the token can't be read.
Read-only: one GET to the same path the speed guard uses. The token is sent as a header and never printed; failures
show only a count, never the request or its headers. A failed sample counts as the timeout (30 s), so a dead or
refusing Gitea fails the run instead of crashing it.
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys
import time
import urllib.request

API = "http://127.0.0.1:3000/api/v1"
PATH = "/repos/arvex/ARVEX/issues?type=issues&limit=1"
TOKEN_FILE = pathlib.Path(r"C:\gitea\secrets\bot-token.txt")
LIMIT = 5.0  # seconds; p95 over this fails, exactly this passes
SAMPLES = 20
TIMEOUT = 30.0


def p95(seconds: list[float]) -> float:
    """Nearest-rank 95th percentile: the smallest value that at least 95% of the samples are at or under."""
    if not seconds:
        raise ValueError("no samples")
    ordered = sorted(seconds)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def verdict(value: float, limit: float = LIMIT) -> bool:
    return value <= limit


def sample(read, clock=time.monotonic) -> tuple[float, bool]:
    """(seconds, ok). An error or timeout is (TIMEOUT, False): the slowest reading there is, never a crash."""
    start = clock()
    try:
        read()
    except Exception:  # noqa: BLE001 - any failure to answer is a slow Gitea
        return TIMEOUT, False
    return min(clock() - start, TIMEOUT), True


def measure(read, n: int = SAMPLES, clock=time.monotonic) -> tuple[list[float], int]:
    got = [sample(read, clock) for _ in range(n)]
    return [s for s, _ in got], sum(1 for _, ok in got if not ok)


def report(seconds: list[float], failed: int, limit: float = LIMIT) -> tuple[str, bool]:
    if failed == len(seconds):
        return f"FAIL: Gitea did not answer ({failed} of {len(seconds)} reads failed or timed out)", False
    value = p95(seconds)
    ok = verdict(value, limit)
    text = (f"{'PASS' if ok else 'FAIL'}: Gitea API p95 {value:.2f} s (limit {limit:g} s), "
            f"{len(seconds)} reads, median {sorted(seconds)[len(seconds) // 2]:.2f} s, max {max(seconds):.2f} s")
    if failed:
        text += f", {failed} failed or timed out"
    return text, ok


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is a failed read: never follow it, so the token header can't be sent to another host."""

    def redirect_request(self, *args, **kwargs):
        return None


def make_read(token: str, api: str = API, opener=None):
    opener = opener or urllib.request.build_opener(_NoRedirect)

    def read() -> None:
        req = urllib.request.Request(api + PATH, method="GET", headers={"Authorization": f"token {token}"})
        with opener.open(req, timeout=TIMEOUT) as r:
            json.loads(r.read())
    return read


def main(argv: list[str] | None = None, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--token-file", type=pathlib.Path, default=TOKEN_FILE)
    ap.add_argument("--samples", type=int, default=SAMPLES)
    args = ap.parse_args(argv)
    try:
        token = args.token_file.read_text(encoding="utf-8-sig").strip()
    except OSError:
        out(f"FAIL: cannot read the token file {args.token_file}")
        return 2
    if not token:
        out(f"FAIL: the token file {args.token_file} is empty")
        return 2
    seconds, failed = measure(make_read(token), max(1, args.samples))
    text, ok = report(seconds, failed)
    out(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
