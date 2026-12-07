"""One log line for each request the starter gets, refused ones too (#1968).

On 23 Nov a Start press from the phone left no trace in logs/starter.log, so nobody could tell where it was lost.
Each line has the method, the path (no query string, no headers, no body, so never a token), the status code and
a short outcome. A phone asks GET /api/status every 3 s while ARVEX is closed: the first answer of each kind is
a line, and repeats of it are counted into one line a minute, so the small log keeps its start and crash history.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable

from aiohttp import web

log = logging.getLogger("arvex.starter")

OUTCOME = web.RequestKey("outcome", str)  # set by a handler when the status code alone doesn't say what happened
MAX_PATH = 64
FOLD_SECONDS = 60.0
FOLDED = {("GET", "/api/status")}  # the phone's poll
OUTCOMES = {401: "refused: no token", 403: "refused: host/origin", 404: "not found", 405: "method not allowed",
            429: "rate-limited"}
_UNSAFE = re.compile(r"[^\x21-\x7e]")  # anything but printable ASCII, spaces too: a path can't fake a line


def clean(text: str, limit: int = MAX_PATH) -> str:
    text = _UNSAFE.sub("?", text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def outcome(status: int, set_by_handler: str | None) -> str:
    if set_by_handler:
        return set_by_handler
    return OUTCOMES.get(status, "ok" if status < 400 else "error")


class RequestLog:
    """Writes the lines; folds repeats of a poll's line (same status and outcome) into one a minute."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.seen: dict[str, list[float]] = {}  # a poll line: [when it was last written, repeats since]

    def note(self, method: str, path: str, status: int, what: str) -> None:
        line = f"{clean(method, 10)} {clean(path)} {status} {what}"
        if (method, path) not in FOLDED:
            log.info("%s", line)
            return
        now = self.clock()
        seen = self.seen.get(line)
        if seen is not None and now - seen[0] < FOLD_SECONDS:
            seen[1] += 1
            return
        repeats = int(seen[1]) if seen is not None else 0
        self.seen[line] = [now, 0]
        if repeats:
            log.info("%s (and %d more like it in the last %d s)", line, repeats, now - seen[0])
        else:
            log.info("%s", line)

    def flush(self) -> None:
        """The repeats not written yet, when the starter stops."""
        now = self.clock()
        for line, (since, repeats) in self.seen.items():
            if repeats:
                log.info("%s x%d in the last %d s", line, int(repeats), now - since)
        self.seen.clear()


def request_logger(requests: RequestLog):
    """The outermost middleware, so refusals by the host/origin guard and aiohttp's own 404s are logged too."""

    @web.middleware
    async def log_request(request: web.Request, handler):
        status = 500
        try:
            response = await handler(request)
            status = response.status
            return response
        except web.HTTPException as exc:
            status = exc.status
            raise
        finally:
            requests.note(request.method, request.path, status, outcome(status, request.get(OUTCOME)))

    return log_request
