"""The phone app's "Report a problem" button (#1099, #2167): the same report as "ARVEX, report a problem".

`POST /api/report` with a paired phone's token saves the last 2 minutes of ARVEX's log, with the phone's own events
in it, into data/reports/<time>/ on the PC (arvex/problem_report.py). Nothing is uploaded and no ticket is filed. A
paired phone is the owner's (only his voice at the PC pairs one), so it counts like his spoken ask. One report per
REPORT_GAP seconds per phone (keyed by its token's hash), so a double tap makes one folder. A failed save frees the
phone's slot, so a retry isn't told a report was saved.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

from aiohttp import web

from . import problem_report
from .config import PROJECT_ROOT
from .phone_guard import bearer
from .phone_keys import _hash
from .phone_state import PhoneState

log = logging.getLogger("arvex.phone")

REPORT_GAP = 60.0
TOO_SOON = "A report was saved a moment ago. Try again in a minute if it's still wrong."
FAILED = "I couldn't save the report. The PC's disk may be full."
NO_STORE = {"Cache-Control": "no-store"}


def _log_path() -> Path:
    from .console import log_file  # lazy: console pulls in the logging setup
    return log_file()


def report_routes(s: PhoneState, log_path: Callable[[], Path] = _log_path, reports_root: Path | None = None,
                  save=problem_report.save, clock: Callable[[], float] = time.monotonic) -> dict[str, Callable]:
    root = reports_root or PROJECT_ROOT / "data" / "reports"
    last: dict[str, float] = {}

    async def report(request: web.Request) -> web.Response:
        s.need_token(request)
        key = _hash(bearer(request) or "")
        now = clock()
        if now - last.get(key, -REPORT_GAP) < REPORT_GAP:
            return web.json_response({"ok": False, "message": TOO_SOON}, status=429, headers=NO_STORE)
        last[key] = now  # before the save, so a tap while it runs gets TOO_SOON rather than a second folder
        try:
            saved = await asyncio.to_thread(save, log_path(), root)
        except Exception as exc:  # a full disk or a locked file: the button still gets an answer
            last.pop(key, None)  # nothing was saved, so a retry may try again at once
            log.warning("Phone problem report not saved (%s)", type(exc).__name__)
            return web.json_response({"ok": False, "message": FAILED}, status=500, headers=NO_STORE)
        log.info("Phone problem report saved: %s (%d lines, %d phone events)", saved.folder.name, saved.lines,
                 saved.phone_events)
        return web.json_response({"ok": True, "message": problem_report.SAVED_LINE},
                                 headers=NO_STORE)

    return {"report": report}
