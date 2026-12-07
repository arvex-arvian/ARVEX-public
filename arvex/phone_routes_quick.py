"""The phone's quick actions (#115) and today's calendar from the "ARVEX context" Shortcut (#123).

Moved out of `create_phone_app` (#1713). QUICK_GAP, QUICK_TIMEOUT and CONTEXT_GAP are read from `arvex.phone` at
call time, so a patch there still applies.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable

from aiohttp import web

from .phone_guard import bearer
from .phone_keys import _hash
from .phone_limits import MAX_CONTEXT_BODY
from .phone_quick import BUSY as QUICK_BUSY
from .phone_quick import clean_quick, reply_for, to_tool_call
from .phone_state import PhoneState

log = logging.getLogger("arvex.phone")  # the logger name from before the split


def quick_reply(status: str, message: str, code: int = 200, shot: str | None = None) -> web.Response:
    body = {"status": status, "message": message}
    if shot:
        body["shot"] = shot
    return web.json_response(body, status=code, headers={"Cache-Control": "no-store"})


def quick_routes(s: PhoneState) -> dict[str, Callable]:
    """quick_options, quick_action, quick_shot and phone_context_update."""
    hub, quick, shot_store, phone_context, need_token = s.hub, s.quick, s.shot_store, s.phone_context, s.need_token
    quick_flight, quick_times, in_flight, pending_confirm, context_times = (
        s.quick_flight, s.quick_times, s.in_flight, s.pending_confirm, s.context_times)

    async def quick_options(request: web.Request) -> web.Response:
        """What the phone's Quick actions may pick from (#115): names from the PC's own allow-lists only."""
        need_token(request)
        if quick is None:
            raise web.HTTPServiceUnavailable(text="Quick actions aren't available.")
        options = await quick.options()
        options.paused = hub.paused
        return web.json_response(options.to_json(), headers={"Cache-Control": "no-store"})

    async def quick_action(request: web.Request) -> web.Response:
        """One quick action from the phone. The PC decides: the same gate as saying it, and never a yes from
        here. A CONFIRM action waits for a yes at the PC, at most QUICK_TIMEOUT."""
        from . import phone  # QUICK_GAP and QUICK_TIMEOUT are read there at call time, so a patch there applies
        need_token(request)
        if quick is None:
            raise web.HTTPServiceUnavailable(text="Quick actions aren't available.")
        token_hash = _hash(bearer(request) or "")
        try:
            raw = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Send JSON") from None
        req = clean_quick(raw, await quick.options())
        if req is None:
            raise web.HTTPBadRequest(text="That isn't one of the quick actions, or a value isn't on the list.")
        if hub.paused:
            return quick_reply(*reply_for("paused", "", False, req.kind))
        loop = asyncio.get_running_loop()
        if quick_flight or in_flight or pending_confirm \
                or loop.time() - quick_times.get(token_hash, -phone.QUICK_GAP) < phone.QUICK_GAP:
            return quick_reply("busy", QUICK_BUSY, 409)
        quick_times[token_hash] = loop.time()
        quick_flight.append(True)
        name, args = to_tool_call(req)
        try:
            outcome = await asyncio.wait_for(quick.run(name, args), phone.QUICK_TIMEOUT)
        except asyncio.TimeoutError:
            return quick_reply(*reply_for("no_answer", "", False, req.kind))
        finally:
            quick_flight.clear()
        if outcome is None:
            return quick_reply("busy", QUICK_BUSY, 409)
        status, message = reply_for(outcome.status, outcome.text, outcome.trusted, req.kind)
        shot = None
        if status == "done" and req.kind == "screenshot" and outcome.image:
            shot = shot_store.put(token_hash, outcome.image)
        log.info("Phone quick action %s: %s", req.kind, status)  # never the task text
        return quick_reply(status, message, shot=shot)

    async def quick_shot(request: web.Request) -> web.Response:
        """The screenshot this token asked for, from memory, once per minute at most. Never cached."""
        need_token(request)
        data = shot_store.get(_hash(bearer(request) or ""), request.match_info.get("shot_id", ""))
        if data is None:
            raise web.HTTPNotFound(text="That screenshot has expired.", headers={"Cache-Control": "no-store"})
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def phone_context_update(request: web.Request) -> web.Response:
        """Today's calendar and city from the "ARVEX context" Shortcut (#123), kept in memory only.

        It never opens a turn or reaches Claude. Titles and the city are never logged, and fields other
        than the city and each event's title, start, end and all_day are dropped unread.
        """
        from . import phone  # CONTEXT_GAP is read there at call time, so a patch on arvex.phone still applies
        need_token(request)
        token_hash = _hash(bearer(request) or "")
        if (request.content_length or 0) > MAX_CONTEXT_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_CONTEXT_BODY, actual_size=request.content_length or 0)
        loop = asyncio.get_running_loop()
        if loop.time() - context_times.get(token_hash, -phone.CONTEXT_GAP) < phone.CONTEXT_GAP:
            return web.json_response({"ok": False, "error": "Too soon. Try again in a few seconds."}, status=429,
                                     headers={"Cache-Control": "no-store"})
        raw = await request.read()
        if len(raw) > MAX_CONTEXT_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_CONTEXT_BODY, actual_size=len(raw))
        try:
            body = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="Send JSON") from None
        try:
            kept = phone_context.update(body)
        except ValueError as exc:  # our own short reason, never the request's text
            return web.json_response({"ok": False, "error": str(exc)}, status=400,
                                     headers={"Cache-Control": "no-store"})
        context_times[token_hash] = loop.time()
        log.info("A phone sent today's calendar (%d event(s) today)", kept)
        return web.json_response({"ok": True, "events": kept}, headers={"Cache-Control": "no-store"})

    return {"quick_options": quick_options, "quick_action": quick_action, "quick_shot": quick_shot,
            "phone_context_update": phone_context_update}
