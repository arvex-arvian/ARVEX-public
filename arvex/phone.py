"""The iPhone web app's server: a second local server, on its own port, that only paired phones can use.

It listens on 127.0.0.1 like the face's server. The phone reaches it through Tailscale's free
`tailscale serve`, which gives it a private HTTPS address on Dilshan's own devices only. Nothing
here is open to the internet, and the face's own server (memory page, audio, controls) is never
proxied, because Tailscale points at this port alone.

Every API call needs a device token. A phone gets one by typing a short pairing code that ARVEX
shows on the PC ("ARVEX, pair my phone"). The PC keeps only a hash of each token, in
data/phones.json, and "forget my phones" removes them all.

One route isn't for phones: `POST /api/rc/beat`, where the PRIVATE laptop posts its Remote Control heartbeat
with its own token (ARVEX_RC_BEAT_TOKEN, #1121). Without that token set the route answers 404.

Re-exports, `shared_devices` and the socket's closing log line only (#1713), so `from arvex.phone import X` keeps
working. The code lives in:

- `phone_limits.py`: limits, paths and the lines shown to the phone.
- `phone_keys.py`: `_hash`, `PhoneApprover`, `phone_rp_id`, `HeldAction`, `PairingCode`, `DeviceKeys`.
- `phone_devices.py`: `PhoneDevices`, the paired phones and the pairing code.
- `phone_guard.py`: the Host and Origin checks, the security headers and `bearer`.
- `phone_state.py`: `PhoneState`, what the routes share, and the hooks that clear it.
- `phone_app.py`: `create_phone_app` and the whole route table.
- `phone_routes_pair.py`, `_status`, `_face_id`, `_ask`, `_quick`, `_shorts` and `phone_socket.py`: the handlers.

The routes read ASK_GAP, ASK_TIMEOUT, CONTEXT_GAP, QUICK_GAP, QUICK_TIMEOUT, SHORT_GAP and
`shared_phone_context` from this module at call time, so patch them here.
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from .audio import decode_audio
from .phone_app import DEVICES_KEY, create_phone_app
from .phone_devices import PhoneDevices
from .phone_guard import _is_own_name, bearer, is_allowed_host, is_allowed_phone_origin, warn_about_phone_host
from .phone_keys import HeldAction, PairingCode, PhoneApprover, _hash, phone_rp_id
from .phone_limits import (
    ALLOWED_FROM_PHONE,
    ALREADY_ANSWERED,
    APPROVE_AT_PC,
    ASK_BUSY,
    ASK_CANCELLED,
    ASK_DONE,
    ASK_GAP,
    ASK_TIMED_OUT,
    ASK_TIMEOUT,
    BARE_HOST,
    CANCEL_LINES,
    CODE_ALPHABET,
    CODE_ATTEMPTS,
    CODE_LENGTH,
    CODE_SECONDS,
    CONTEXT_GAP,
    DASHBOARD_TIMEOUT,
    DEFAULT_PHONE_PORT,
    DONE_LINES,
    FACE_FILES,
    FACE_ID_FAILED,
    FORWARDED,
    HANDS_FREE_SECONDS,
    HELLO_SECONDS,
    HOLD_SECONDS,
    LEVEL_GAP,
    MAX_ASK_CHARS,
    MAX_CONTEXT_BODY,
    MAX_NAME,
    MAX_PASSKEY_BODY,
    MAX_PHONES,
    MAX_PUSH_BODY,
    MAX_REPLY_CHARS,
    MAX_SHORT_BODY,
    MAX_VOICE_BYTES,
    MAX_WS_MESSAGE,
    NEAR_SILENT_SECONDS,
    NEAR_WAKE,
    NEEDS_HOST,
    NO_LONG,
    NO_SHORT,
    PAGE_POLICY,
    PHONE_WEB_DIR,
    PHONES_FILE,
    QUEUE_SIZE,
    QUICK_GAP,
    QUICK_TIMEOUT,
    RC_DATA,
    RESUME_AT_PC,
    SAMPLE_RATE,
    SETUP_CLOSED,
    SETUP_SECONDS,
    SHORT_GAP,
    SHORT_NOTED,
    SHORT_PICKED,
    SHORT_PICKED_STALE,
    STORYBOARD_MOVED,
    STORYBOARD_OK,
    TAILSCALE_SUFFIX,
    TOKEN_HEADER,
    TOO_MANY_PHONES,
    TRANSCRIBE_TIMEOUT,
    VOICE_LOCKED,
    VOICE_SECONDS,
    Decoder,
    Transcribe,
)
from .phone_socket import _from_phone
from .phone_state import _close, _cut_off
from .phonecontext import shared_phone_context

log = logging.getLogger(__name__)

__all__ = [
    "ALLOWED_FROM_PHONE", "ALREADY_ANSWERED", "APPROVE_AT_PC", "ASK_BUSY", "ASK_CANCELLED", "ASK_DONE", "ASK_GAP",
    "ASK_TIMED_OUT", "ASK_TIMEOUT", "BARE_HOST", "CANCEL_LINES", "CODE_ALPHABET", "CODE_ATTEMPTS", "CODE_LENGTH",
    "CODE_SECONDS", "CONTEXT_GAP", "DASHBOARD_TIMEOUT", "DEFAULT_PHONE_PORT", "DEVICES_KEY", "DONE_LINES",
    "FACE_FILES", "FACE_ID_FAILED", "FORWARDED", "HANDS_FREE_SECONDS", "HELLO_SECONDS", "HOLD_SECONDS", "LEVEL_GAP",
    "MAX_ASK_CHARS", "MAX_CONTEXT_BODY", "MAX_NAME", "MAX_PASSKEY_BODY", "MAX_PHONES", "MAX_PUSH_BODY",
    "MAX_REPLY_CHARS", "MAX_SHORT_BODY", "MAX_VOICE_BYTES", "MAX_WS_MESSAGE", "NEAR_SILENT_SECONDS", "NEAR_WAKE",
    "NEEDS_HOST", "NO_LONG", "NO_SHORT", "PAGE_POLICY", "PHONES_FILE", "PHONE_WEB_DIR", "QUEUE_SIZE", "QUICK_GAP",
    "QUICK_TIMEOUT", "RC_DATA", "RESUME_AT_PC", "SAMPLE_RATE", "SETUP_CLOSED", "SETUP_SECONDS", "SHORT_GAP",
    "SHORT_NOTED", "SHORT_PICKED", "SHORT_PICKED_STALE", "STORYBOARD_MOVED", "STORYBOARD_OK", "TAILSCALE_SUFFIX",
    "TOKEN_HEADER", "TOO_MANY_PHONES", "TRANSCRIBE_TIMEOUT", "VOICE_LOCKED", "VOICE_SECONDS", "Decoder",
    "HeldAction", "PairingCode", "PhoneApprover", "PhoneDevices", "Transcribe", "_close", "_cut_off",
    "_disconnect_reason", "_from_phone", "_hash", "_is_own_name", "bearer", "create_phone_app", "decode_audio",
    "is_allowed_host", "is_allowed_phone_origin", "log", "log_disconnect", "phone_rp_id", "shared_devices",
    "shared_phone_context", "warn_about_phone_host",
]

_SHARED: PhoneDevices | None = None


def shared_devices() -> PhoneDevices:
    """The one paired-phones list, so the phone server, the voice commands and the push channel agree."""
    global _SHARED
    if _SHARED is None:
        _SHARED = PhoneDevices(PHONES_FILE)
    return _SHARED


def log_disconnect(ws: web.WebSocketResponse, paired: bool, failed: BaseException | None, still_open: int) -> None:
    """The line the glitch rules read when a phone's socket ends (`phone_socket.py` calls it)."""
    # The code and a short reason only: never the token, the device or what was said (#916).
    log.info("Phone disconnected: code %d, %s (%d open)", int(ws.close_code or 1006),
             _disconnect_reason(ws, paired, failed), still_open)


def _disconnect_reason(ws: web.WebSocketResponse, paired: bool, failed: BaseException | None) -> str:
    """Why a phone's socket ended, in a few words for the log: an error's type only, never its text."""
    if not paired:
        return "unpaired"
    if isinstance(failed, asyncio.CancelledError):
        return "server shutdown"
    error = failed or ws.exception()
    if error is not None:
        return f"error {type(error).__name__}"
    if ws.close_code in (None, 1006):
        return "connection lost"
    return "client closed"
