"""The face server's private pages and feeds on this PC: banners, usage, glitches, memories, the daily log and the
live levels for HQ. Moved from server.py (#1729); `create_app` there registers them.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
from datetime import date
from pathlib import Path

from aiohttp import web

from . import glitches, usage
from .hub import UIHub
from .levels import LevelFeed
from .memory import MAX_FACTS, MemoryStore
from .server_guard import GUARD_HEADER, check_origin, is_allowed_levels_origin
from .youtube import banners

log = logging.getLogger("arvex.server")  # one logger name for the face server, as before

MAX_LEVELS_MESSAGE = 1024  # /levels is read-only: anything a watcher sends is dropped


def glitches_html(day: date, rows: list[glitches.Glitch]) -> str:
    """The /bugs page: a plain table, every value escaped, no script."""
    def cell(value: object) -> str:
        return f"<td>{html.escape(str(value))}</td>"

    lines = []
    for g in rows:
        when = g.at[11:19] if len(g.at) >= 19 else g.at
        detail = ", ".join(f"{k} {v}" for k, v in g.detail.items())
        lines.append(f"<tr>{cell(when)}{cell(g.kind)}{cell(detail)}</tr>")
    table = ("<table><tr><th>Time</th><th>Kind</th><th>Detail</th></tr>" + "".join(lines) + "</table>"
             if lines else "<p>No glitches.</p>")
    title = f"ARVEX glitches {html.escape(day.isoformat())}"
    return (f"<!doctype html><html><head><meta charset=\"utf-8\"><title>{title}</title>"
            "<style>body{font-family:sans-serif;background:#0b1020;color:#cfe}td,th{padding:4px 10px;"
            "text-align:left;border-bottom:1px solid #234}</style></head>"
            f"<body><h1>{title}</h1><p>{len(rows)} found, newest first.</p>{table}</body></html>")


def page_handlers(hub: UIHub, web_dir: Path, banner_root: Path, memory: MemoryStore | None,
                  levels: LevelFeed | None) -> tuple:
    """The handlers, in the order `create_app` unpacks them. Each checks the Origin itself, as before."""

    async def levels_feed(request: web.Request) -> web.WebSocketResponse:
        """HQ's live mic and echo chart (#923): numbers only, read-only, and never a face (not in `hub.clients`)."""
        if not is_allowed_levels_origin(request.headers.get("Origin"), request.host):
            log.warning("Refused a live levels connection from origin %r", request.headers.get("Origin"))
            raise web.HTTPForbidden(text="Origin not allowed")
        # HQ's always-open theme socket (#1239): the same route and origin rule, the theme only, never level frames
        feed = levels.theme if request.query.get("only") == "theme" else levels
        if feed.full:
            raise web.HTTPServiceUnavailable(text="Too many live level watchers")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_LEVELS_MESSAGE)
        await ws.prepare(request)
        transport = request.transport

        def drop() -> None:  # a watcher that stopped reading: close the connection without waiting on it
            if transport is not None:
                transport.abort()

        if not feed.add(ws, drop):  # filled up while this one was connecting
            await ws.close()
            return ws
        try:
            if feed is levels.theme:  # the theme on screen now; no await since `add`, so no change can slip between
                try:
                    await ws.send_str(json.dumps(levels.theme.last))
                except (ConnectionError, RuntimeError):  # gone already
                    return ws
            async for _msg in ws:  # read and dropped: the feed only sends
                pass
        finally:
            await feed.remove(ws)
        return ws

    async def banner_page(request: web.Request) -> web.Response:
        """The channel banner options (#1061): only on this PC (the middleware checks the Host) and same-origin."""
        check_origin(request)
        body = await asyncio.to_thread(banners.preview_html, banner_root)
        return web.Response(text=body, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def banner_image(request: web.Request) -> web.StreamResponse:
        """One banner option. The channel and letter are looked up in fixed tables, and the file must sit under
        `data/private/banners/`: no part of the request becomes a path."""
        check_origin(request)
        path = await asyncio.to_thread(banners.banner_file, request.match_info["channel"],
                                       request.match_info["letter"], banner_root)
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": "image/jpeg"})

    async def usage_page(request: web.Request) -> web.FileResponse:
        """The private usage page (#966): only on this PC (the middleware checks the Host) and same-origin."""
        check_origin(request)
        return web.FileResponse(web_dir / "usage.html", headers={"Cache-Control": "no-store"})

    async def usage_json(request: web.Request) -> web.Response:
        check_origin(request)
        try:
            body = await asyncio.to_thread(usage.breakdown, usage.ledger)
        except Exception as exc:
            log.warning("Couldn't read the usage ledger for the page (%s)", type(exc).__name__)
            raise web.HTTPServiceUnavailable(text="Usage numbers can't be read just now") from None
        return web.json_response(body, headers={"Cache-Control": "no-store"})

    def glitch_day(request: web.Request) -> date:
        raw = request.query.get("day")
        if raw is None:
            return date.today()
        try:
            return date.fromisoformat(raw)
        except ValueError:
            raise web.HTTPBadRequest(text="day must be YYYY-MM-DD") from None

    async def read_glitches(day: date) -> list[glitches.Glitch]:
        try:
            return await asyncio.to_thread(glitches.GlitchLog().day, day)
        except Exception as exc:
            log.warning("Couldn't read the glitch list for the page (%s)", type(exc).__name__)
            raise web.HTTPServiceUnavailable(text="The glitch list can't be read just now") from None

    async def bugs_page(request: web.Request) -> web.Response:
        """Today's glitches (#921), newest first: only on this PC (the middleware checks the Host), read-only."""
        check_origin(request)
        day = glitch_day(request)
        body = glitches_html(day, await read_glitches(day))
        return web.Response(text=body, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def glitches_json(request: web.Request) -> web.Response:
        check_origin(request)
        day = glitch_day(request)
        rows = [{"at": g.at, "kind": g.kind, "detail": g.detail} for g in await read_glitches(day)]
        return web.json_response({"day": day.isoformat(), "glitches": rows}, headers={"Cache-Control": "no-store"})

    async def list_memories(request: web.Request) -> web.Response:
        check_origin(request)
        facts = await memory.recent(MAX_FACTS)
        body = {"facts": [{"id": f.id, "text": f.text, "created_at": f.created_at} for f in facts]}
        return web.json_response(body, headers={"Cache-Control": "no-store"})

    async def daylog_last(request: web.Request) -> web.Response:
        """The last daily log search (#1120), for the memory page. Read-only: deleting stays voice-only."""
        check_origin(request)
        entries = hub.daylog_last
        return web.json_response({"entries": list(entries or [])}, headers={"Cache-Control": "no-store"})

    async def delete_memory(request: web.Request) -> web.Response:
        check_origin(request)
        # Without an Origin (not a browser page) the custom header is the proof it is the face itself.
        if request.headers.get("Origin") is None and request.headers.get(GUARD_HEADER) != "1":
            raise web.HTTPForbidden(text=f"Missing {GUARD_HEADER} header")
        try:
            fact_id = int(request.match_info["fact_id"])
        except ValueError:
            raise web.HTTPBadRequest(text="Bad memory id") from None
        deleted = await memory.delete(fact_id)
        if deleted:
            log.info("Deleted a memory from the memory page")
        return web.json_response({"deleted": deleted}, headers={"Cache-Control": "no-store"})

    return (levels_feed, banner_page, banner_image, usage_page, usage_json, bugs_page, glitches_json,
            list_memories, daylog_last, delete_memory)
