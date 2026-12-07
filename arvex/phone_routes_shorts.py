"""A Short's preview and options A to C (#1052), and a long video's preview (#1114), for the phone.

Moved out of `create_phone_app` (#1713). The request names a Short id, never a file. `short_busy` reads SHORT_GAP
from `arvex.phone` at call time, so a patch there still applies.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable

from aiohttp import web

from .phone_guard import bearer
from .phone_keys import _hash
from .phone_limits import (
    MAX_SHORT_BODY,
    NO_LONG,
    NO_SHORT,
    SHORT_NOTED,
    SHORT_PICKED,
    SHORT_PICKED_STALE,
    STORYBOARD_MOVED,
    STORYBOARD_OK,
)
from .phone_state import PhoneState
from .youtube import preview as short_preview
from .youtube import storyboard
from .youtube.plan import ShortFolder

log = logging.getLogger("arvex.phone")  # the logger name from before the split


async def short_body(request: web.Request, cap: int = MAX_SHORT_BODY) -> dict:
    """The JSON of a pick or a note (call `short_busy` first), or of a passkey. Raises the HTTP error."""
    if (request.content_length or 0) > cap:
        raise web.HTTPRequestEntityTooLarge(max_size=cap, actual_size=request.content_length or 0)
    raw = await request.read()
    if len(raw) > cap:
        raise web.HTTPRequestEntityTooLarge(max_size=cap, actual_size=len(raw))
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise web.HTTPBadRequest(text="Send JSON") from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Send JSON")
    return body


def short_reply(body: dict, status: int = 200) -> web.Response:
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def shorts_routes(s: PhoneState) -> dict[str, Callable]:
    """short_data, short_video, long_data, long_video, short_choice, short_changes, short_still and
    short_storyboard_ok."""
    hub, shorts_root, long_root, short_times = s.hub, s.shorts_root, s.long_root, s.short_times
    need_token = s.need_token

    def short_of(request: web.Request) -> ShortFolder:
        folder = short_preview.short_folder(shorts_root, request.match_info.get("short_id")) \
            if shorts_root is not None else None
        if folder is None:
            raise web.HTTPNotFound(text=NO_SHORT, headers={"Cache-Control": "no-store"})
        return folder

    def short_busy(request: web.Request) -> web.Response | None:
        from . import phone  # SHORT_GAP is read there at call time, so a patch on arvex.phone still applies
        if hub.paused:
            return short_reply({"ok": False, "error": "Paused at the PC."}, 409)
        token_hash = _hash(bearer(request) or "")
        now = asyncio.get_running_loop().time()
        if now - short_times.get(token_hash, -phone.SHORT_GAP) < phone.SHORT_GAP:
            return short_reply({"ok": False, "error": "One at a time, please."}, 429)
        short_times[token_hash] = now
        return None

    async def short_data(request: web.Request) -> web.Response:
        need_token(request)
        folder = short_of(request)
        return short_reply(await asyncio.to_thread(short_preview.preview, folder))

    async def short_video(request: web.Request) -> web.FileResponse:
        need_token(request)
        folder = short_of(request)
        path = await asyncio.to_thread(short_preview.video_file, folder)
        if path is None:
            raise web.HTTPNotFound(text=NO_SHORT, headers={"Cache-Control": "no-store"})
        return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": "video/mp4"})

    # --- a long video's preview (#1114): read-only. There is no POST route: approval is a spoken yes at the PC. ---

    def long_of(request: web.Request) -> ShortFolder:
        folder = short_preview.short_folder(long_root, request.match_info.get("long_id")) \
            if long_root is not None else None
        if folder is None:
            raise web.HTTPNotFound(text=NO_LONG, headers={"Cache-Control": "no-store"})
        return folder

    async def long_data(request: web.Request) -> web.Response:
        need_token(request)
        folder = long_of(request)
        return short_reply(await asyncio.to_thread(short_preview.long_preview, folder))

    async def long_video(request: web.Request) -> web.FileResponse:
        """`long.mp4`, with Range so the phone can seek. Never autoplayed: that is the page's job, not this route's."""
        need_token(request)
        folder = long_of(request)
        path = await asyncio.to_thread(short_preview.long_video_file, folder)
        if path is None:
            raise web.HTTPNotFound(text=NO_LONG, headers={"Cache-Control": "no-store"})
        return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": "video/mp4"})

    async def short_choice(request: web.Request) -> web.Response:
        """A tap on A, B or C. It can only make an approval stale, never give one: approval stays at the PC."""
        need_token(request)
        folder = short_of(request)
        if busy := short_busy(request):
            return busy
        body = await short_body(request)
        letter = body.get("choice")
        if letter not in short_preview.LETTERS:
            raise web.HTTPBadRequest(text="Pick A, B or C")
        try:
            stale = await asyncio.to_thread(short_preview.choose, folder, letter)
        except short_preview.NoOptions:
            return short_reply({"ok": False, "error": "This Short has no options to pick from."}, 409)
        except short_preview.AlreadyUploaded:
            return short_reply({"ok": False, "error": "This Short is already uploaded."}, 409)
        except OSError as exc:
            log.warning("Couldn't save a Short pick from the phone (%s)", type(exc).__name__)
            return short_reply({"ok": False, "error": "ARVEX couldn't save that on the PC."}, 500)
        log.info("A phone picked option %s for a Short", letter)
        return short_reply({"ok": True, "said": (SHORT_PICKED_STALE if stale else SHORT_PICKED).format(letter=letter)})

    async def short_changes(request: web.Request) -> web.Response:
        """A change note. Kept as data in review.json: never logged, never sent to Claude, nothing redrafted."""
        need_token(request)
        folder = short_of(request)
        if busy := short_busy(request):
            return busy
        body = await short_body(request)
        note = body.get("note")
        if not isinstance(note, str) or not note.strip() or len(note) > short_preview.NOTE_MAX:
            raise web.HTTPBadRequest(text=f"Send a note of up to {short_preview.NOTE_MAX} characters")
        try:
            await asyncio.to_thread(short_preview.ask_changes, folder, note, "phone")
        except OSError as exc:
            log.warning("Couldn't save a Short change note (%s)", type(exc).__name__)
            return short_reply({"ok": False, "error": "ARVEX couldn't save that on the PC."}, 500)
        log.info("A phone asked for changes to a Short")  # never the note
        return short_reply({"ok": True, "said": SHORT_NOTED})

    async def short_still(request: web.Request) -> web.FileResponse:
        """One storyboard still (#1064). The path is built here from the shot number, never taken from the request."""
        need_token(request)
        folder = short_of(request)
        n = int(request.match_info["n"])  # the route only takes 1 or 2 digits
        path = await asyncio.to_thread(storyboard.still_file, folder, n)
        if path is None:
            raise web.HTTPNotFound(text=NO_SHORT, headers={"Cache-Control": "no-store"})
        return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": "image/png"})

    async def short_storyboard_ok(request: web.Request) -> web.Response:
        """The OK tap on a storyboard (#1064). It holds the fingerprint the page showed, so a tap on a page that is
        out of date saves nothing (409). No clip is made and no credit is spent here."""
        need_token(request)
        folder = short_of(request)
        if busy := short_busy(request):
            return busy
        body = await short_body(request)
        expected = body.get("fingerprint")
        if not isinstance(expected, str) or not expected:
            raise web.HTTPBadRequest(text="Send the storyboard's fingerprint")
        try:
            saved = await asyncio.to_thread(storyboard.approve, folder, expected, "phone")
        except OSError as exc:
            log.warning("Couldn't save a storyboard OK from the phone (%s)", type(exc).__name__)
            return short_reply({"ok": False, "error": "ARVEX couldn't save that on the PC."}, 500)
        if not saved:
            return short_reply({"ok": False, "error": STORYBOARD_MOVED}, 409)
        log.info("A phone OK'd a Short storyboard")
        return short_reply({"ok": True, "said": STORYBOARD_OK})

    return {"short_data": short_data, "short_video": short_video, "long_data": long_data, "long_video": long_video,
            "short_choice": short_choice, "short_changes": short_changes, "short_still": short_still,
            "short_storyboard_ok": short_storyboard_ok}
