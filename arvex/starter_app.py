"""The starter's web app: `POST /api/start`, `GET /api/status` and the phone address `/` (#807, #930, #1579).
Moved out of `starter.py` (#1730)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path

from aiohttp import web

from .phone import (
    PAGE_POLICY,
    PHONE_WEB_DIR,
    PHONES_FILE,
    PhoneDevices,
    _hash,
    bearer,
    is_allowed_host,
    is_allowed_phone_origin,
)
from .starter_log import OUTCOME, RequestLog, request_logger

log = logging.getLogger("arvex.starter")  # the name its lines had before the split

START_GAP = 120.0  # seconds after a start in which another press doesn't start a second ARVEX
REQUESTS_PER_MINUTE = 10  # per kind: refused tries have their own count, so they can't lock out a paired phone
STATUS_PER_MINUTE = 30  # per phone, which asks every 3 s while offline (20 a minute). Never blocks a start
# The phone app's paths that `tailscale serve` sends straight to ARVEX's phone server (scripts/install-starter.bat
# lists the same ones; a test keeps the two and phone.py's routes in step). `/` comes here, `/starter` too.
PHONE_PATHS = ("/api", "/static", "/face", "/sw.js", "/manifest.webmanifest")
STOPPED_FILES = {"/stopped.js": "text/javascript", "/stopped.css": "text/css"}

Launch = Callable[[], None]
IsRunning = Callable[[], Awaitable[bool]]
IsStarting = Callable[[], Awaitable[bool]]
BUSY = web.AppKey("busy", Callable[[], bool])  # a phone start in progress (#1968)


async def _never_starting() -> bool:
    return False


def create_starter_app(launch: Launch, is_running: IsRunning, phones_file: Path = PHONES_FILE,
                       host_name: str = "", clock: Callable[[], float] = time.monotonic,
                       is_starting: IsStarting = _never_starting, phone_up: IsRunning = _never_starting,
                       web_dir: Path = PHONE_WEB_DIR, version: str | None = None) -> web.Application:
    @web.middleware
    async def guard(request: web.Request, handler):
        if not is_allowed_host(request.host, host_name):
            raise web.HTTPForbidden(text="Use ARVEX's Tailscale address")
        if not is_allowed_phone_origin(request.headers.get("Origin"), host_name):
            raise web.HTTPForbidden(text="Origin not allowed")
        response = await handler(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    requests = RequestLog(clock)  # every request gets a line in logs/starter.log (#1968)
    app = web.Application(middlewares=[request_logger(requests), guard], client_max_size=1024)
    refused: deque[float] = deque()  # requests without a paired token in the last minute
    accepted: deque[float] = deque()
    asked: dict[str, deque[float]] = {}  # status requests in the last minute, per paired phone (by token hash)
    started_at: float | None = None
    lock = asyncio.Lock()

    def busy() -> bool:  # the starter doesn't restart itself now (#1968)
        return lock.locked() or (started_at is not None and clock() - started_at < START_GAP)

    async def flush(_app: web.Application) -> None:
        requests.flush()

    app[BUSY] = busy
    app.on_cleanup.append(flush)

    async def refusal(request: web.Request, kind: str) -> web.Response | None:
        """None for a paired phone; otherwise the 401 to send back, or a 429 after too many refused tries."""
        now = clock()
        while refused and now - refused[0] > 60:
            refused.popleft()
        token = bearer(request)
        if not token and len(refused) >= REQUESTS_PER_MINUTE:
            return _too_many()
        # Read fresh each time: a phone unpaired at the PC can't use the starter a moment later.
        devices = PhoneDevices(phones_file)
        await asyncio.to_thread(devices.load)
        if not devices.is_paired(token):
            if len(refused) >= REQUESTS_PER_MINUTE:
                return _too_many()
            refused.append(now)
            log.warning("Refused a %s request without a paired phone's token", kind)
            return web.json_response({"ok": False, "error": "Pair this phone first"}, status=401)
        return None

    def over_limit(times: deque[float], limit: int) -> bool:
        """Whether `times` already holds `limit` requests from the last minute. If not, this one is counted."""
        now = clock()
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= limit:
            return True
        times.append(now)
        return False

    async def start(request: web.Request) -> web.Response:
        nonlocal started_at
        refused_response = await refusal(request, "start")
        if refused_response is not None:
            return refused_response
        if over_limit(accepted, REQUESTS_PER_MINUTE):  # one count for all phones
            return _too_many()
        async with lock:
            if await is_running():
                request[OUTCOME] = "already running"
                return web.json_response({"ok": True, "running": True})
            if started_at is not None and clock() - started_at < START_GAP:
                request[OUTCOME] = "starting"
                return web.json_response({"ok": True, "starting": True})
            try:
                await asyncio.to_thread(launch)
            except OSError as exc:
                request[OUTCOME] = "launch failed"
                log.error("Couldn't start ARVEX (%s)", type(exc).__name__)
                return web.json_response({"ok": False, "error": "The PC couldn't start ARVEX. "
                                          "Check scripts\\run.bat works at the PC."}, status=500)
            started_at = clock()
        log.info("Started ARVEX for a paired phone")
        request[OUTCOME] = "started"
        return web.json_response({"ok": True, "started": True})

    async def status(request: web.Request) -> web.Response:
        refused_response = await refusal(request, "status")
        if refused_response is not None:
            return refused_response
        # Each phone has its own count, so two phones polling at once never run each other out.
        now = clock()
        for key in [key for key, times in asked.items() if not times or now - times[-1] > 60]:
            del asked[key]  # a phone that stopped asking, or was forgotten, keeps no count
        if over_limit(asked.setdefault(_hash(bearer(request) or ""), deque()), STATUS_PER_MINUTE):
            return _too_many()
        if await is_running():
            state = "running"
        elif (started_at is not None and clock() - started_at < START_GAP) or await is_starting():
            state = "starting"
        else:
            state = "closed"
        request[OUTCOME] = state
        return web.json_response({"ok": True, "status": state, "version": version})

    async def page(request: web.Request) -> web.FileResponse:
        if await phone_up():  # the same page and headers as phone.py's own `/`
            return web.FileResponse(web_dir / "index.html",
                                    headers={"Cache-Control": "no-cache", "Content-Security-Policy": PAGE_POLICY})
        # 503 and a marker header, so the phone's service worker shows this page and never keeps it.
        request[OUTCOME] = "stopped page"
        return web.FileResponse(web_dir / "stopped.html", status=503,
                                headers={"Cache-Control": "no-store", "Content-Security-Policy": PAGE_POLICY,
                                         "X-Arvex-Stopped": "1"})

    def stopped_file(path: str, kind: str):
        async def serve(_request: web.Request) -> web.FileResponse:
            return web.FileResponse(web_dir / path.lstrip("/"),
                                    headers={"Content-Type": kind, "Cache-Control": "no-cache"})
        return serve

    # `tailscale serve --set-path /starter` takes /starter off the path before it gets here.
    app.router.add_post("/api/start", start)
    app.router.add_get("/api/status", status)
    # The phone address `/` (scripts/install-starter.bat). Fixed paths only: nothing from a request names a file.
    app.router.add_get("/", page)
    for path, kind in STOPPED_FILES.items():
        app.router.add_get(path, stopped_file(path, kind))
    return app


def _too_many() -> web.Response:
    return web.json_response({"ok": False, "error": "Too many tries. Wait a minute."}, status=429)
