"""Sort a failed office job into a Gitea timeout/refused call, Docker being down, or a real failure (#1903, #1986).

On 21 Nov, 12 of 24 failed jobs were Gitea answering too slowly at 12 slots (context deadline exceeded, artifact
upload request timeout, ECONNREFUSED). The burn guard counted them as real failures, and they cost retries. Only
Gitea's own phrases count as a timeout: a bare "timed out" is left out, because a role job that prints "test timed
out" or a Claude API timeout is a real failure that burns usage. Out of turns and no branch pushed always win.

The log is read from Gitea's log folder (finished logs are .zst files). If it cannot be read, the job is real: that
is what the guard did before this.

#1986: a job that failed because Docker was down or went away under it (the daemon not answering, a container
that could not be made or vanished, no network left) says nothing about the work either. It is "docker": the burn
guard counts it apart and does not re-run it (docker_guard re-runs check jobs only after a pause of its own, so these
stay failed until the PR moves or a fresh round runs). Only the runner's own last RUNNER_LINES lines are read for it,
so a job whose output merely mentions Docker (a test, a build step) still counts as a real failure.
"""
from __future__ import annotations

import os
import re

LOG_DIR = r"C:\gitea\data\actions_log"
TAIL_BYTES = 16 * 1024
MAX_READ = 256 * 1024 * 1024  # a .zst log is decoded up to this many bytes; past it the job stays real
MAX_RETRIES = 3              # per job; after that a timeout counts as a real failure
BACKOFF = (120, 240, 480)    # seconds after the job stopped: 2, 4, 8 minutes

TIMEOUT = re.compile(r"context deadline exceeded|Client\.Timeout exceeded", re.IGNORECASE)
# a refused call or request timeout is Gitea's only when the same line names Gitea's port or artifact service:
# a test that hits a closed local port (ECONNREFUSED 127.0.0.1:5432) is a real failure
REFUSED = re.compile(r"ECONNREFUSED|connect: connection refused|Request timeout", re.IGNORECASE)
GITEA_LINE = re.compile(r":3000\b|/twirp/|ArtifactService", re.IGNORECASE)
DOCKER = re.compile(
    r"Cannot connect to the Docker daemon|error during connect:.{0,120}docker|docker_engine|dockerDesktopLinuxEngine"
    r"|Error response from daemon: (No such container|container [0-9a-f]+ is not running|Conflict)"
    r"|failed to (create|start) (task )?container|could not find an available, non-overlapping IPv4 address pool"
    r"|no address pool left|docker daemon is not running",
    re.IGNORECASE)
RUNNER_LINES = 8  # the runner's own lines at the end of a job log: where a Docker failure shows
# A test runner's summary repeats what a failing test printed ("FAILED tests/x.py::t - Cannot connect to the Docker
# daemon"), so its lines never count as the runner's own.
TEST_SUMMARY = re.compile(r"^\s*(?:FAILED|ERROR|E\s|=+ |_+ |\S+\.py:\d+)")
REAL = re.compile(
    r"error_max_turns|max(imum)? (number of )?turns|out of turns|no branch (was )?pushed|pushed no branch",
    re.IGNORECASE)


def classify(tail: str | None) -> str:
    """"timeout", "docker" or "real". No text (unreadable log) is real."""
    if not tail or REAL.search(tail):
        return "real"
    last = [ln for ln in tail.strip().splitlines()[-RUNNER_LINES:] if not TEST_SUMMARY.match(ln)]
    if DOCKER.search("\n".join(last)):
        return "docker"
    if TIMEOUT.search(tail):
        return "timeout"
    return "timeout" if any(REFUSED.search(ln) and GITEA_LINE.search(ln) for ln in tail.splitlines()) else "real"


def read_tail(filename: str, log_dir: str = LOG_DIR) -> str | None:
    """The end of one job's log, or None. The name comes from the DB; it may not leave the log folder."""
    if not filename:
        return None
    root = os.path.realpath(log_dir)
    path = os.path.realpath(os.path.join(root, filename))
    if os.path.commonpath([root, path]) != root:
        return None
    for candidate in (path + ".zst", path):
        if os.path.isfile(candidate):
            try:
                return _tail(candidate)
            except Exception:  # noqa: BLE001 - an unreadable log is a real failure, as before
                return None
    return None


def _opener(path: str):
    if not path.endswith(".zst"):
        return open(path, "rb")
    try:
        from compression import zstd  # Python 3.14
        return zstd.open(path, "rb")
    except ImportError:
        import zstandard
        return zstandard.ZstdDecompressor().stream_reader(open(path, "rb"))


def _tail(path: str) -> str | None:
    if not path.endswith(".zst"):  # plain file: jump to the end, however big
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
            return f.read(TAIL_BYTES).decode("utf-8", "replace")
    kept, read = b"", 0
    with _opener(path) as f:
        while read < MAX_READ:
            chunk = f.read(64 * 1024)
            if not chunk:
                break
            read += len(chunk)
            kept = (kept + chunk)[-TAIL_BYTES:]
        else:
            return None  # too long to reach the end: real, as before
    return kept.decode("utf-8", "replace")


def retry_due(job_stopped: int, retries: int, now: float) -> bool:
    """A timed-out job is re-run 2, 4, then 8 minutes after it stopped, three times at most."""
    return retries < MAX_RETRIES and now >= job_stopped + BACKOFF[retries]
