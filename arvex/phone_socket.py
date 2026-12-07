"""The phone's WebSocket: the face's messages out, and what a phone may say to ARVEX in. Moved out of
`create_phone_app` (#1713). ASK_GAP is read from `arvex.phone` at call time, so a patch there still applies."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable

from aiohttp import WSMsgType, web

from . import phone_events
from .commands import stop_command
from .phone_keys import _hash
from .phone_limits import (
    ALLOWED_FROM_PHONE,
    FORWARDED,
    HELLO_SECONDS,
    LEVEL_GAP,
    MAX_ASK_CHARS,
    MAX_WS_MESSAGE,
    QUEUE_SIZE,
    RESUME_AT_PC,
)
from .phone_state import PhoneState, _close, _cut_off

log = logging.getLogger("arvex.phone")  # the logger name from before the split


def socket_routes(s: PhoneState, face_id: dict[str, Callable]) -> dict[str, Callable]:
    """websocket. `face_id` is what `face_id_routes` returns: its offer_face_id and face_id_answer."""
    hub, devices, face, sockets, watchers, recent = s.hub, s.devices, s.face, s.sockets, s.watchers, s.recent
    pending_confirm, event_limiter = s.pending_confirm, s.event_limiter
    offer_face_id, face_id_answer = face_id["offer_face_id"], face_id["face_id_answer"]

    async def websocket(request: web.Request) -> web.WebSocketResponse:
        from . import phone  # ASK_GAP is read there at call time (so a patch applies), and the closing log line
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=MAX_WS_MESSAGE)
        await ws.prepare(request)
        # The token comes in the first message, so it never sits in a URL or a log line.
        try:
            first = await ws.receive(timeout=HELLO_SECONDS)
            hello = json.loads(first.data) if first.type == WSMsgType.TEXT else None
        except (asyncio.TimeoutError, ValueError):
            hello = None
        token = str(hello.get("token", "")) if isinstance(hello, dict) and hello.get("type") == "hello" else ""
        if not devices.is_paired(token):
            await ws.close(code=4401, message=b"Pair this phone first")
            return ws
        sockets[ws] = token
        token_hash = _hash(token)

        queue: asyncio.Queue[dict] = asyncio.Queue(QUEUE_SIZE)
        level_at = 0.0
        loop = asyncio.get_running_loop()

        def forward(message: dict) -> None:
            nonlocal level_at
            kind = message.get("type")
            if kind not in FORWARDED or (kind == "hands_free" and s.asker[0] != token_hash):
                return  # the mic switch goes only to the phone that asked for it
            if kind == "level":
                if loop.time() - level_at < LEVEL_GAP:
                    return
                level_at = loop.time()
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(message)

        watchers.add(forward)
        log.info("Phone connected (%d open)", len(watchers))

        async def pump() -> None:
            while devices.is_paired(token):
                message = await queue.get()
                if not devices.is_paired(token):
                    break
                if message.get("type") == "speak":
                    message = {**message, "url": f"/api/audio/{message['id']}"}
                await ws.send_json(offer_face_id(message, token))

        sender = asyncio.create_task(pump(), name="arvex-phone-send")
        # If sending stops (a send failed, or the phone was unpaired), stop reading too.
        sender.add_done_callback(lambda _task: asyncio.ensure_future(
            _cut_off(ws) if not devices.is_paired(token) else _close(ws)))
        asked_at = -phone.ASK_GAP
        failed: BaseException | None = None  # what ended the socket from this side, for the log line (#916)
        try:
            await ws.send_json({"type": "state", "state": hub.state, "detail": hub.detail, "paused": hub.paused,
                                "face": face, "follow_up": s.follow_up_seconds})
            for message in list(recent.values()):
                await ws.send_json(message)
            if pending_confirm:
                await ws.send_json(offer_face_id(pending_confirm[0], token))  # connected mid-question
            if (setup_left := devices.passkey_setup_left()) > 0:
                await ws.send_json({"type": "passkey_setup", "seconds": round(setup_left)})
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if not devices.is_paired(token):
                    break  # unpaired while connected
                if isinstance(data, dict) and data.get("type") == "ping":
                    await ws.send_json({"type": "pong"})  # lets the page notice a dead connection quickly
                    continue
                if isinstance(data, dict) and data.get("type") == "confirm_approve":
                    # Never reaches the hub: only a checked Face ID assertion approves, through the approver (#14).
                    if (line := await face_id_answer(data, token)) is not None:
                        await ws.send_json({"type": "error", "message": line})
                    continue
                if isinstance(data, dict) and data.get("type") == "phone_event":
                    # Only into the log (#1099), never to the hub, so it can't start a turn.
                    phone_events.record(data, token_hash, devices.clock(), event_limiter)
                    continue
                if not isinstance(data, dict) or data.get("type") not in ALLOWED_FROM_PHONE:
                    continue
                message = _from_phone(data)
                if message["type"] == "ask":
                    if loop.time() - asked_at < phone.ASK_GAP:
                        await ws.send_json({"type": "error", "message": "One message at a time, please."})
                        continue
                    if stop_command(message["text"]) == "resume":
                        await ws.send_json({"type": "error", "message": RESUME_AT_PC})
                        continue
                    asked_at = loop.time()
                    s.asker[0] = token_hash
                await hub.handle_message(message)
        except (ConnectionError, RuntimeError) as exc:
            failed = exc
        except asyncio.CancelledError as exc:  # the server is shutting down
            failed = exc
            raise
        finally:
            sockets.pop(ws, None)
            watchers.discard(forward)
            if failed is None and sender.done() and not sender.cancelled():
                failed = sender.exception()  # a send failed, so the socket was closed from this side
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError, ConnectionError, RuntimeError):
                await sender
            phone.log_disconnect(ws, devices.is_paired(token), failed, len(watchers))
        return ws

    return {"websocket": websocket}


def _from_phone(data: dict) -> dict:
    """Only the fields each message needs, so a phone can't slip anything else to the assistant."""
    kind = data["type"]
    if kind == "ask":
        # "remote": not typed at this PC, so voice lock never treats it as the person at the keyboard
        return {"type": "ask", "text": str(data.get("text", ""))[:MAX_ASK_CHARS], "remote": True}
    if kind == "confirm_deny":
        return {"type": "confirm_deny", "id": str(data.get("id", ""))[:32]}
    return {"type": kind}
