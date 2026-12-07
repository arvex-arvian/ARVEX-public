"""Face ID on the phone (#14): register one passkey per phone while "set up Face ID on my phone" is open, and
approve a CONFIRM question with a checked assertion. Moved out of `create_phone_app` (#1713)."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable

from aiohttp import web

from .passkey import (
    CHALLENGE_BYTES,
    USER_HANDLE_BYTES,
    PasskeyError,
    creation_options,
    from_b64url,
    request_options,
    verify_assertion,
    verify_registration,
)
from .phone_guard import bearer
from .phone_keys import _hash
from .phone_limits import (
    ALREADY_ANSWERED,
    APPROVE_AT_PC,
    FACE_ID_FAILED,
    MAX_PASSKEY_BODY,
    NEEDS_HOST,
    SETUP_CLOSED,
    VOICE_LOCKED,
)
from .phone_routes_shorts import short_body
from .phone_state import PhoneState

log = logging.getLogger("arvex.phone")  # the logger name from before the split


def passkey_reply(body: dict, status: int = 200) -> web.Response:
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def face_id_routes(s: PhoneState) -> dict[str, Callable]:
    """passkey_options and passkey_register (routes), offer_face_id and face_id_answer (for the socket)."""
    devices, save_lock, approver, need_token = s.devices, s.save_lock, s.approver, s.need_token
    rp_id, origin, pending_confirm = s.rp_id, s.origin, s.pending_confirm
    approve_challenges, setup_challenges = s.approve_challenges, s.setup_challenges

    def setup_refusal() -> web.Response | None:
        if not rp_id:
            return passkey_reply({"ok": False, "error": NEEDS_HOST}, 409)
        if devices.passkey_setup_left() <= 0:
            return passkey_reply({"ok": False, "error": SETUP_CLOSED}, 409)
        return None

    async def passkey_options(request: web.Request) -> web.Response:
        need_token(request)
        if refused := setup_refusal():
            return refused
        token = bearer(request)
        challenge = secrets.token_bytes(CHALLENGE_BYTES)
        handle = devices.user_handle(token) or secrets.token_bytes(USER_HANDLE_BYTES)
        setup_challenges[_hash(token or "")] = (challenge, handle)
        return passkey_reply({"ok": True, "options": creation_options(rp_id, handle, challenge)})

    async def passkey_register(request: web.Request) -> web.Response:
        need_token(request)
        if refused := setup_refusal():
            return refused
        token = bearer(request)
        body = await short_body(request, MAX_PASSKEY_BODY)
        made = setup_challenges.pop(_hash(token or ""), None)  # one try per options call, pass or fail
        if made is None:
            return passkey_reply({"ok": False, "error": SETUP_CLOSED}, 409)
        challenge, handle = made
        try:
            alg = body.get("alg")
            pk = verify_registration(rp_id=rp_id, origin=origin, challenge=challenge,
                                     client_data=from_b64url(body.get("client_data")),
                                     auth_data=from_b64url(body.get("auth_data")),
                                     spki=from_b64url(body.get("spki")), cred_id=from_b64url(body.get("cred_id")),
                                     alg=alg if isinstance(alg, int) else 0)
        except PasskeyError as exc:
            log.warning("Face ID setup refused (%s)", exc.reason)  # the reason code only, never the data
            return passkey_reply({"ok": False, "error": "Face ID setup failed. Try again."}, 400)
        async with save_lock:
            old, old_handle = devices.passkey(token), devices.user_handle(token)
            if not devices.set_passkey(token, pk, handle):
                raise web.HTTPUnauthorized(text="Pair this phone first")
            try:
                await asyncio.to_thread(devices.save)
            except OSError as exc:
                log.warning("Couldn't save the Face ID passkey (%s)", type(exc).__name__)
                if old is not None and old_handle is not None:
                    devices.set_passkey(token, old, old_handle)
                else:
                    devices.clear_passkey(token)
                return passkey_reply({"ok": False, "error": "ARVEX couldn't save that on the PC."}, 500)
            devices.close_passkey_setup()  # one passkey per spoken yes: no other phone can register after this
        log.info("%s %s its Face ID passkey", devices.phone_name(token), "replaced" if old is not None else "set up")
        return passkey_reply({"ok": True})

    def offer_face_id(message: dict, token: str) -> dict:
        """A `confirm` for this phone, with what Face ID needs when this phone may approve it: CONFIRM tier, the
        question still open, a passkey, Face ID set up on the PC and voice lock off. One challenge per question
        and phone, made once: a used one is never offered again."""
        if message.get("type") != "confirm" or message.get("tier") != "confirm" or approver is None or not rp_id:
            return message
        if not pending_confirm or pending_confirm[0].get("id") != message.get("id"):
            return message  # already answered: a late copy in the queue gets no challenge
        pk = devices.passkey(token)
        if pk is None or not approver.allowed():
            return message
        key = (str(message.get("id")), _hash(token))
        if key not in approve_challenges:
            approve_challenges[key] = secrets.token_bytes(CHALLENGE_BYTES)
        challenge = approve_challenges[key]
        if challenge is None:
            return message  # this phone already tried for this question
        return {**message, "webauthn": request_options(rp_id, challenge, pk.cred_id)}

    async def face_id_answer(data: dict, token: str) -> str | None:
        """Check a `confirm_approve` and pass it on. The line to show the phone, or None once it reached ARVEX."""
        pk = devices.passkey(token)
        if approver is None or pk is None or not rp_id:
            return APPROVE_AT_PC
        confirm_id = str(data.get("id", ""))[:32]
        key = (confirm_id, _hash(token))
        challenge = approve_challenges.get(key)
        if challenge is None:
            return ALREADY_ANSWERED  # closed, unknown, never offered, or already tried
        approve_challenges[key] = None  # single use, pass or fail
        if not pending_confirm or pending_confirm[0].get("id") != confirm_id \
                or pending_confirm[0].get("tier") != "confirm":
            return ALREADY_ANSWERED
        assertion = data.get("assertion")
        try:
            if not isinstance(assertion, dict):
                raise PasskeyError("bad_field")
            count = verify_assertion(pk, rp_id=rp_id, origin=origin, challenge=challenge,
                                     cred_id=from_b64url(assertion.get("cred_id")),
                                     client_data=from_b64url(assertion.get("client_data")),
                                     auth_data=from_b64url(assertion.get("auth_data")),
                                     signature=from_b64url(assertion.get("signature")))
        except PasskeyError as exc:
            log.warning("Face ID approval refused (%s)", exc.reason)  # the reason code only, never the data
            return FACE_ID_FAILED
        if count != pk.sign_count:
            async with save_lock:
                devices.bump_sign_count(token, count)
                try:
                    await asyncio.to_thread(devices.save)
                except OSError as exc:  # the challenge is single use anyway; the count is a second guard
                    log.warning("Couldn't save the Face ID sign count (%s)", type(exc).__name__)
        outcome = await approver.approve(confirm_id, devices.phone_name(token))
        if outcome == "ok":
            return None  # confirm_done closes the card
        if outcome == "locked":
            return VOICE_LOCKED
        return ALREADY_ANSWERED if outcome == "stale" else APPROVE_AT_PC

    return {"passkey_options": passkey_options, "passkey_register": passkey_register,
            "offer_face_id": offer_face_id, "face_id_answer": face_id_answer}
