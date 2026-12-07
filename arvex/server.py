"""Local web server that hosts the holographic face and talks to it over a WebSocket.

Split by #1729: the Host and Origin guard in `server_guard.py`, the private pages and feeds in `server_pages.py`,
the Claude Code hook in `server_hook.py`. `create_app` still registers every route here, in the same order.
Every name that moved is imported back here, so `from arvex.server import X` keeps working.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

from . import __version__
from .config import PROJECT_ROOT
from .hub import UIHub
from .levels import LevelFeed
from .memory import MemoryStore
from .server_guard import (  # noqa: F401
    GUARD_HEADER,
    HQ_ORIGINS,
    LOOPBACK_NAMES,
    ORIGIN_EXEMPT,
    ORIGIN_RULES,
    _parse_host,
    check_origin,
    is_allowed_levels_origin,
    is_allowed_origin,
    is_loopback_host,
    loopback_only,
)
from .server_hook import HOOK_EVENTS, HOOK_TOKEN_HEADER, MAX_HOOK_BODY, MAX_HOOK_PROJECT, hook_handlers  # noqa: F401
from .server_pages import MAX_LEVELS_MESSAGE, glitches_html, page_handlers  # noqa: F401
from .shop.listing import IMAGES as SHOP_IMAGES
from .tts import is_wav
from .vault.redact import REDACTOR
from .voiceid import VoiceIdError, audio_from_wav

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
HUB_KEY = web.AppKey("hub", UIHub)
MEMORY_KEY = web.AppKey("memory", MemoryStore)
MAX_WS_MESSAGE = 64 * 1024
MAX_ENROL_UPLOAD = 50 * 1024 * 1024  # a dropped voice recording; the WebSocket is too small for it
BAD_ENROL_UPLOAD = "I couldn't read that recording. Save it as a 16-bit WAV and try again."


def create_app(hub: UIHub, web_dir: Path = WEB_DIR, face: str = "contour",
               memory: MemoryStore | None = None, banner_root: Path = PROJECT_ROOT,
               levels: LevelFeed | None = None) -> web.Application:
    app = web.Application(middlewares=[loopback_only])
    app[HUB_KEY] = hub
    if memory is not None:
        app[MEMORY_KEY] = memory
    # Changes on every start, so a face tab left open across an update knows to reload itself.
    # Random, not the clock: Windows' clock can give two quick starts the same time.
    build = f"{__version__}-{uuid.uuid4().hex[:12]}"

    async def no_cache_static(request: web.Request, response: web.StreamResponse) -> None:
        if request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"  # always check for a newer face after an update

    app.on_response_prepare.append(no_cache_static)

    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(web_dir / "index.html", headers={"Cache-Control": "no-cache"})

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "state": hub.state, "clients": len(hub.clients), "sand": hub.sand,
                                  **({"hold": True} if hub.sand_hold else {}),
                                  "notes": hub.notes or {"active": False},
                                  **({"shop": hub.shop_view} if hub.shop_view else {}),
                                  **({"tv": REDACTOR.scrub_obj(hub.tv)} if hub.tv else {})})

    async def shop_image(request: web.Request) -> web.StreamResponse:
        """One listing image on the side screen. The name picks a file from a fixed list; no part of the
        request becomes a path, and the folder is the one ARVEX itself chose when it showed the images."""
        folder, root = hub.shop_dir, hub.shop_root
        filename = SHOP_IMAGES.get(request.match_info["name"])
        if hub.shop_view is None or folder is None or root is None or filename is None:
            raise web.HTTPNotFound()
        try:
            path = (folder / filename).resolve()
            ok = path.is_relative_to(root.resolve()) and path.is_file()
        except OSError:
            ok = False
        if not ok:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": "image/png"})

    async def audio(request: web.Request) -> web.Response:
        clip = hub.clips.get(request.match_info["clip_id"])
        if clip is None:
            raise web.HTTPNotFound()
        kind = "audio/wav" if is_wav(clip) else "audio/mpeg"  # the backup voice makes WAV
        return web.Response(body=clip, content_type=kind, headers={"Cache-Control": "no-store"})

    async def websocket(request: web.Request) -> web.WebSocketResponse:
        if not is_allowed_origin(request.headers.get("Origin"), request.host):
            log.warning("Refused a face connection from origin %r", request.headers.get("Origin"))
            raise web.HTTPForbidden(text="Origin not allowed")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_WS_MESSAGE)
        await ws.prepare(request)
        hub.add_client(ws)
        log.info("Face connected (%d open)", len(hub.clients))
        await ws.send_json({"type": "state", "state": hub.state, "detail": hub.detail, "build": build, "face": face,
                             "paused": hub.paused, "notes": hub.notes or {"active": False},
                             "guide": hub.guide, **({"air": hub.air} if hub.air else {}),  # Air Control's pill
                             **({"call": hub.call_shown} if hub.call_shown else {}),  # a reload mid-call (#1358)
                             **({"enrol": hub.enrol} if hub.enrol else {})})
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    await hub.handle_message(data)
        finally:
            hub.remove_client(ws)
            log.info("Face disconnected (%d open)", len(hub.clients))
        return ws

    (levels_feed, banner_page, banner_image, usage_page, usage_json, bugs_page, glitches_json,
     list_memories, daylog_last, delete_memory) = page_handlers(hub, web_dir, banner_root, memory, levels)

    async def enrol_upload(request: web.Request) -> web.Response:
        """A WAV dropped on the voice enrolment screen. Read in memory only, never written or logged."""
        check_origin(request)
        if request.headers.get(GUARD_HEADER) != "1":
            raise web.HTTPForbidden(text=f"Missing {GUARD_HEADER} header")
        slot = hub.enrol_upload
        if slot is None:
            raise web.HTTPConflict(text="Say learn my voice first.")
        if (request.content_length or 0) > MAX_ENROL_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_ENROL_UPLOAD, actual_size=request.content_length or 0)
        body = bytearray()
        async for chunk in request.content.iter_chunked(1 << 20):  # the app-wide size limit doesn't apply here
            body += chunk
            if len(body) > MAX_ENROL_UPLOAD:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_ENROL_UPLOAD, actual_size=len(body))
        try:
            audio = await asyncio.to_thread(audio_from_wav, io.BytesIO(bytes(body)))
        except VoiceIdError as exc:
            # A fixed answer: the exception's own text stays in the log, never in the response (CodeQL).
            log.info("Enrol upload refused: %s", exc)
            raise web.HTTPBadRequest(text=BAD_ENROL_UPLOAD) from None
        if not await slot(audio):
            raise web.HTTPConflict(text="I'm not ready for a recording right now.")
        return web.json_response({"accepted": True}, status=202, headers={"Cache-Control": "no-store"})

    claude_hook, cancel_hooks = hook_handlers(hub)

    app.on_cleanup.append(cancel_hooks)
    if levels is not None:
        async def close_levels(_app: web.Application) -> None:
            await levels.close()

        app.on_cleanup.append(close_levels)
        app.router.add_get("/levels", levels_feed)
    app.router.add_get("/", index)
    app.router.add_post("/api/claude-code/hook", claude_hook)
    app.router.add_post("/api/voice/enrol", enrol_upload)
    if memory is not None:  # forget-all has no endpoint on purpose: it stays voice-only
        app.router.add_get("/api/memories", list_memories)
        app.router.add_delete("/api/memories/{fact_id}", delete_memory)
    app.router.add_get("/api/daylog/last", daylog_last)  # no delete route on purpose: deleting the log is by voice
    app.router.add_get("/health", health)
    app.router.add_get("/usage", usage_page)
    app.router.add_get("/api/usage", usage_json)
    app.router.add_get("/bugs", bugs_page)
    app.router.add_get("/api/glitches", glitches_json)
    app.router.add_get("/shop/listing/{name}", shop_image)
    app.router.add_get("/banners", banner_page)
    app.router.add_get("/banners/{channel}/{letter}", banner_image)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/audio/{clip_id}", audio)
    app.router.add_static("/static/", web_dir, show_index=False)
    return app
