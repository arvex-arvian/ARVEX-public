"""The phone app's page and files, pairing, and Web Push sign-up. Moved out of `create_phone_app` (#1713)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable

from aiohttp import web

from .notify.webpush import clean_subscription
from .phone_guard import bearer
from .phone_limits import FACE_FILES, MAX_PUSH_BODY, PAGE_POLICY, TOO_MANY_PHONES
from .phone_state import PhoneState

log = logging.getLogger("arvex.phone")  # the logger name from before the split


def pair_routes(s: PhoneState) -> dict[str, Callable]:
    """page, manifest, service_worker, pair, push_key, push_subscribe, push_unsubscribe and face_file."""
    devices, save_lock, web_dir, vapid, need_token = s.devices, s.save_lock, s.web_dir, s.vapid, s.need_token

    async def page(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(web_dir / "index.html",
                                headers={"Cache-Control": "no-cache", "Content-Security-Policy": PAGE_POLICY})

    async def manifest(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(web_dir / "manifest.webmanifest",
                                headers={"Content-Type": "application/manifest+json", "Cache-Control": "no-cache"})

    async def service_worker(_request: web.Request) -> web.FileResponse:
        # Keeps the app's own files on the phone, so it opens and can offer "Start ARVEX" while ARVEX is closed.
        return web.FileResponse(web_dir / "sw.js",
                                headers={"Content-Type": "text/javascript", "Cache-Control": "no-cache"})

    async def pair(request: web.Request) -> web.Response:
        # JSON only: a cross-site text/plain post would skip the browser's preflight and use up the code (#1404).
        if request.content_type != "application/json":
            raise web.HTTPBadRequest(text="Send JSON")
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Send JSON") from None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="Send JSON")
        code, name = str(body.get("code", ""))[:32], str(body.get("name", ""))
        async with save_lock:
            if devices.full:
                return web.json_response({"ok": False, "error": TOO_MANY_PHONES}, status=403)
            token = devices.pair(code, name)
            if token is None:
                return web.json_response({"ok": False, "error": "That code didn't work. Ask ARVEX for a new one."},
                                         status=403)
            try:
                await asyncio.to_thread(devices.save)
            except OSError as exc:
                # A phone that isn't saved would be unpaired by the next restart: better to say so now.
                log.warning("Couldn't save the paired phone (%s)", type(exc).__name__)
                devices.unpair(token)
                return web.json_response({"ok": False, "error": "ARVEX couldn't save the pairing on the PC. "
                                          "Check the console window, then try again."}, status=500)
        log.info("Paired a phone (%d paired)", len(devices.phones))
        return web.json_response({"ok": True, "token": token}, headers={"Cache-Control": "no-store"})

    async def push_key(request: web.Request) -> web.Response:
        need_token(request)
        keys = await asyncio.to_thread(vapid.get)
        if keys is None:
            return web.json_response({"ok": False, "error": "Phone alerts aren't available on the PC."}, status=503,
                                     headers={"Cache-Control": "no-store"})
        return web.json_response({"ok": True, "key": keys.public_b64url}, headers={"Cache-Control": "no-store"})

    async def push_subscribe(request: web.Request) -> web.Response:
        need_token(request)
        if (request.content_length or 0) > MAX_PUSH_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_PUSH_BODY, actual_size=request.content_length or 0)
        raw = await request.read()
        if len(raw) > MAX_PUSH_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_PUSH_BODY, actual_size=len(raw))
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Send JSON") from None
        sub = clean_subscription(body)
        if sub is None:
            raise web.HTTPBadRequest(text="That isn't an Apple push subscription")
        async with save_lock:
            if not devices.set_push(bearer(request), sub):
                raise web.HTTPUnauthorized(text="Pair this phone first")
            try:
                await asyncio.to_thread(devices.save)
            except OSError as exc:
                log.warning("Couldn't save the push subscription (%s)", type(exc).__name__)
                devices.clear_push(bearer(request))
                return web.json_response({"ok": False, "error": "ARVEX couldn't save that on the PC."}, status=500)
        log.info("A phone turned on alerts")
        return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})

    async def push_unsubscribe(request: web.Request) -> web.Response:
        need_token(request)
        async with save_lock:
            if devices.clear_push(bearer(request)):
                try:
                    await asyncio.to_thread(devices.save)
                except OSError as exc:
                    log.warning("Couldn't save the push change (%s)", type(exc).__name__)
                    return web.json_response({"ok": False, "error": "ARVEX couldn't save that on the PC."}, status=500)
        return web.json_response({"ok": True}, headers={"Cache-Control": "no-store"})

    face_paths = {name: s.face_dir / name for name in FACE_FILES}

    async def face_file(request: web.Request) -> web.FileResponse:
        path = face_paths.get(request.match_info["name"])  # only the fixed list, never a path from the request
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    return {"page": page, "manifest": manifest, "service_worker": service_worker, "pair": pair, "push_key": push_key,
            "push_subscribe": push_subscribe, "push_unsubscribe": push_unsubscribe, "face_file": face_file}
