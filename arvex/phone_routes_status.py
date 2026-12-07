"""The phone app's read-only routes (state, dashboard, audio clips, opening music) and the laptop heartbeat.

Moved out of `create_phone_app` (#1713).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone

from aiohttp import web

from .phone_guard import bearer
from .phone_limits import DASHBOARD_TIMEOUT
from .phone_state import PhoneState
from .tts import is_wav
from .watch.rc_warm import BEAT_GAP, MAX_BEAT_BYTES

log = logging.getLogger("arvex.phone")  # the logger name from before the split


def status_routes(s: PhoneState) -> dict[str, Callable]:
    """check, dashboard_data, rc_beat, audio and opening_music."""
    hub, dashboard, opening, need_token = s.hub, s.dashboard, s.opening, s.need_token
    rc_inbox, rc_lock, rc_last = s.rc_inbox, s.rc_lock, s.rc_last

    async def check(request: web.Request) -> web.Response:
        """ARVEX's state, and the PC's listening values for a hands-free phone (#1970), so both ends share them."""
        need_token(request)
        vad = s.vad  # what the PC mic's segmenter is built from (ARVEX_VAD_THRESHOLD, ARVEX_SILENCE_SECONDS)
        return web.json_response({
            "ok": True, "state": hub.state, "paused": hub.paused, "follow_up_seconds": s.follow_up_seconds,
            "vad": {"threshold": vad.threshold, "min_rms": vad.min_rms,
                    "silence_ms": round(vad.silence_seconds * 1000)},
        }, headers={"Cache-Control": "no-store"})

    async def dashboard_data(request: web.Request) -> web.Response:
        """What the PC is doing, for the phone's Dashboard. Read-only: nothing here starts or changes anything."""
        need_token(request)
        if dashboard is None:
            return web.json_response({"ok": False, "error": "The dashboard isn't available."}, status=503,
                                     headers={"Cache-Control": "no-store"})
        try:
            data = await asyncio.wait_for(dashboard(), DASHBOARD_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - the page shows "PC offline" for any failure
            log.warning("The phone dashboard failed (%s)", type(exc).__name__)
            return web.json_response({"ok": False, "error": "The dashboard couldn't be read."}, status=503,
                                     headers={"Cache-Control": "no-store"})
        return web.json_response(data, headers={"Cache-Control": "no-store"})

    async def rc_beat(request: web.Request) -> web.Response:
        """PRIVATE's Remote Control heartbeat (#1121): its own token, not a phone's. Write-only: it keeps the newest
        beat and answers the voice switch, on or off, and nothing else. Without ARVEX_RC_BEAT_TOKEN it isn't here."""
        if not rc_inbox.enabled:
            raise web.HTTPNotFound()
        if not rc_inbox.token_ok(bearer(request)):
            raise web.HTTPUnauthorized(text="Wrong token")
        if (request.content_length or 0) > MAX_BEAT_BYTES:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_BEAT_BYTES, actual_size=request.content_length or 0)
        raw = b""
        while len(raw) <= MAX_BEAT_BYTES:  # a chunked body has no length: read to the end, never past the cap
            piece = await request.content.read(MAX_BEAT_BYTES + 1 - len(raw))
            if not piece:
                break
            raw += piece
        if len(raw) > MAX_BEAT_BYTES:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_BEAT_BYTES, actual_size=len(raw))
        beat = rc_inbox.accept(raw, datetime.now(timezone.utc))
        if beat is None:
            raise web.HTTPBadRequest(text="Not a heartbeat")
        async with rc_lock:
            if time.monotonic() - rc_last[0] < BEAT_GAP:
                raise web.HTTPTooManyRequests(text="Too soon")
            try:
                await asyncio.to_thread(rc_inbox.save, beat)
                reply = await asyncio.to_thread(rc_inbox.reply)
            except OSError as exc:
                log.warning("Couldn't save the laptop heartbeat (%s)", type(exc).__name__)
                return web.json_response({"ok": False}, status=500, headers={"Cache-Control": "no-store"})
            rc_last[0] = time.monotonic()  # only a saved beat uses up the gap
        return web.json_response(reply, headers={"Cache-Control": "no-store"})

    async def audio(request: web.Request) -> web.Response:
        need_token(request)
        clip = hub.clips.get(request.match_info["clip_id"])
        if clip is None:
            raise web.HTTPNotFound()
        kind = "audio/wav" if is_wav(clip) else "audio/mpeg"
        return web.Response(body=clip, content_type=kind, headers={"Cache-Control": "no-store"})

    async def opening_music(request: web.Request) -> web.Response:
        """The PC's chosen opening music, for the phone's startup; 204 when it is switched off."""
        need_token(request)
        sound = opening()
        music = await sound.audio() if sound is not None else None
        if music is None:
            return web.Response(status=204, headers={"Cache-Control": "no-store"})
        return web.Response(body=music, content_type="audio/mpeg", headers={"Cache-Control": "no-store"})

    return {"check": check, "dashboard_data": dashboard_data, "rc_beat": rc_beat, "audio": audio,
            "opening_music": opening_music}
