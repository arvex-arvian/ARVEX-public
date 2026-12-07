"""Live jobs and logs for ARVEX HQ's JOBS tab (#1336): read only, loaded by the PC's `C:\\gitea\\dashboard\\serve.py`.

`serve.py` passes every `/hq/api/...` GET to `respond()`. Only two paths answer, and neither takes any other input:

    /hq/api/jobs            the running and waiting Gitea Actions jobs, from Gitea's database opened read only
    /hq/api/jobs/<id>/log   the last lines of one job's log, from Gitea's API on 127.0.0.1, token-like text hidden

The Gitea token is read here, on the PC, and goes only to Gitea on 127.0.0.1. It's never in a reply. HQ is on the
tailnet only (`tailscale serve`, never Funnel): don't serve these paths anywhere a stranger can reach, because a
job log is still the office's private working notes, and redaction can't promise to catch everything.

This file uses the standard library only: `serve.py` runs on a plain Python and has nothing else installed.

The code lives in hq_jobs_redact.py (the redaction rules and log lines) and hq_jobs_rows.py (the database reads and
the job shaping) (#1851). This file keeps the token, the log read, the cache and the request check, and re-exports
every name that moved, so old imports and patches (`_OPENER`, `LOG_BYTES`) keep working.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hq_jobs_redact import *  # noqa: E402, F403  (re-exported: the redaction moved there in #1851)
from hq_jobs_redact import log_lines  # noqa: E402
from hq_jobs_rows import *  # noqa: E402, F403  (re-exported: the job rows moved there in #1851)
from hq_jobs_rows import FINISHED, OWNER, REPO, read_job_rows, read_job_status, shape_jobs  # noqa: E402

GITEA_DB = Path(r"C:\gitea\data\gitea.db")
GITEA_API = "http://127.0.0.1:3000/api/v1"  # always loopback: the token must never travel further
TOKEN_FILE = Path(r"C:\gitea\secrets\bot-token.txt")

# Every Host HQ is reached by, and the only Origin that goes with it. Anything else gets 403.
HQ_HOST = "dilshan.example-tailnet.ts.net"
ORIGINS = {"127.0.0.1:8770": "http://127.0.0.1:8770", "localhost:8770": "http://localhost:8770",
           HQ_HOST: f"https://{HQ_HOST}", f"{HQ_HOST}:443": f"https://{HQ_HOST}"}

LOG_BYTES = 4 * 1024 * 1024  # the end of a log we keep while reading it; the biggest seen so far is about 210 KB
LOG_TIMEOUT_S = 8  # the whole log read, not only each socket wait
CACHE_S = 2.0  # several open pages share one read
LOG_CACHE_S = 1.0  # under the page's 2-second log refresh (#1367), so a refresh never gets the reply before last
CACHE_LOGS = 16  # job logs kept in the cache

_LOG_PATH = re.compile(r"/hq/api/jobs/([0-9]{1,12})/log")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a redirect would carry the token somewhere else: treat it as a failure


# No proxy handler either: a proxy setting on the PC must not see the token.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


class NotStarted(Exception):
    """Gitea has no log yet because the job hasn't started."""


class NoSuchJob(Exception):
    """Gitea doesn't know this job id."""


def read_log(job_id: int, api: str, token_file: Path, deadline_s: float = LOG_TIMEOUT_S) -> tuple[bytes, bool]:
    """The end of a job's log, and whether its start was cut off. Raises OSError-family errors when Gitea can't answer.

    Reads until the end or the deadline, keeping only the last LOG_BYTES, so a huge or endless reply costs no memory.
    """
    token = token_file.read_text(encoding="utf-8").strip()
    request = urllib.request.Request(f"{api}/repos/{OWNER}/{REPO}/actions/jobs/{job_id}/logs",
                                     headers={"Authorization": f"token {token}"})
    stop = time.monotonic() + deadline_s
    try:
        with _OPENER.open(request, timeout=deadline_s) as reply:
            kept, cut = b"", False
            while time.monotonic() < stop:
                chunk = reply.read(65536)
                if not chunk:
                    return kept, cut
                kept += chunk
                if len(kept) > LOG_BYTES:
                    kept, cut = kept[-LOG_BYTES:], True
            raise TimeoutError("the log took too long")
    except urllib.error.HTTPError as err:
        with err:
            detail = err.read(200)
        if err.code == 404:
            raise (NotStarted if b"not started" in detail else NoSuchJob)() from None
        raise


class Feed:
    """The two replies, each cached for a moment. Runs on serve.py's threads, so the caches sit behind one lock."""

    def __init__(self, db_path: Path = GITEA_DB, api: str = GITEA_API, token_file: Path = TOKEN_FILE,
                 clock: Callable[[], float] = time.time) -> None:
        self.db_path, self.api, self.token_file, self.clock = db_path, api, token_file, clock
        self._lock = threading.Lock()
        self._jobs: tuple[float, tuple[int, dict[str, Any]]] | None = None
        self._logs: OrderedDict[int, tuple[float, tuple[int, dict[str, Any]]]] = OrderedDict()

    def jobs(self) -> tuple[int, dict[str, Any]]:
        now = self.clock()
        with self._lock:
            if self._jobs and now - self._jobs[0] < CACHE_S:
                return self._jobs[1]
        try:
            reply = 200, {**shape_jobs(read_job_rows(self.db_path), now), "at": int(now)}
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
            reply = 503, {"ok": False, "error": "jobs-unreadable"}  # never the exception text: it may hold a path
        with self._lock:
            self._jobs = now, reply
        return reply

    def log(self, job_id: int) -> tuple[int, dict[str, Any]]:
        now = self.clock()
        with self._lock:
            hit = self._logs.get(job_id)
            if hit and now - hit[0] < LOG_CACHE_S:
                return hit[1]
        reply = self._read(job_id, now)
        with self._lock:
            self._logs[job_id] = now, reply
            self._logs.move_to_end(job_id)
            while len(self._logs) > CACHE_LOGS:
                self._logs.popitem(last=False)
        return reply

    def _finished(self, job_id: int) -> bool:
        """Only Gitea's own status says a job finished: a job can leave the page's capped list and still be running."""
        try:
            return read_job_status(self.db_path, job_id) in FINISHED
        except (sqlite3.Error, OSError, ValueError):
            return False  # unknown: the page keeps watching

    def _read(self, job_id: int, now: float) -> tuple[int, dict[str, Any]]:
        done = self._finished(job_id)  # asked before the log, so the last read of a finished job is all of it
        try:
            raw, cut = read_log(job_id, self.api, self.token_file)
        except NotStarted:
            return 200, {"ok": True, "id": job_id, "lines": [], "started": False, "done": done, "at": int(now)}
        except NoSuchJob:
            return 404, {"ok": False, "error": "no-such-job"}
        except (OSError, http.client.HTTPException, ValueError):  # URLError, HTTPError and timeouts are OSError
            return 502, {"ok": False, "error": "gitea-unreachable"}
        return 200, {"ok": True, "id": job_id, "lines": log_lines(raw, cut), "started": True, "done": done,
                     "at": int(now)}


def allowed_request(host: str | None, origin: str | None, fetch_site: str | None) -> bool:
    """Only HQ's own page, on this PC or over the tailnet: a web page in a browser here can't read these replies."""
    expected = ORIGINS.get((host or "").lower())
    if expected is None or (origin is not None and origin.lower() != expected):
        return False
    return fetch_site != "cross-site"


FEED = Feed()


def respond(path: str, headers: Mapping[str, str], feed: Feed | None = None) -> tuple[int, bytes]:
    """The status and JSON body for a GET of `path`, which serve.py passes in exactly as the browser sent it."""
    feed = feed or FEED
    if not allowed_request(headers.get("Host"), headers.get("Origin"), headers.get("Sec-Fetch-Site")):
        status, body = 403, {"ok": False, "error": "forbidden"}
    elif path == "/hq/api/jobs":
        status, body = feed.jobs()
    elif match := _LOG_PATH.fullmatch(path):
        status, body = feed.log(int(match[1]))
    else:
        status, body = 404, {"ok": False, "error": "not-found"}
    return status, json.dumps(body).encode("utf-8")
