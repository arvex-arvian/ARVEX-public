"""`create_phone_app`: the phone server's shared state, its hooks and the whole route table. Moved out of
`phone.py` (#1713). The handlers live in `phone_routes_*.py` and `phone_socket.py`, one area each.

`shared_phone_context` is read from `arvex.phone` at call time, so a patch there still applies.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from aiohttp import web

from .audio import decode_audio
from .audio_noise import SegmenterConfig
from .hub import UIHub
from .notify.webpush import STORE, VapidStore
from .opening import OpeningSound
from .phone_devices import PhoneDevices
from .phone_guard import make_guard
from .phone_keys import PhoneApprover, phone_rp_id
from .phone_limits import MAX_VOICE_BYTES, PHONE_WEB_DIR, RC_DATA, Decoder, Transcribe
from .phone_quick import QuickBackend, ShotStore
from .phone_routes_ask import ask_routes
from .phone_routes_face_id import face_id_routes
from .phone_routes_pair import pair_routes
from .phone_routes_quick import quick_routes
from .phone_routes_report import report_routes
from .phone_routes_shorts import shorts_routes
from .phone_routes_status import status_routes
from .phone_socket import socket_routes
from .phone_state import PhoneState, cut_off_unpaired, drop_held, fan_out
from .phonecontext import PhoneContext
from .server import WEB_DIR
from .wake import WakeWordMatcher
from .watch.rc_warm import BEATS_FILE, SETTING_FILE, BeatInbox
from .watch.rc_warm import TOKEN_ENV as RC_TOKEN_ENV

DEVICES_KEY = web.AppKey("devices", PhoneDevices)


def create_phone_app(hub: UIHub, devices: PhoneDevices, web_dir: Path = PHONE_WEB_DIR,
                     face_dir: Path = WEB_DIR, face: str = "contour", host_name: str = "",
                     transcribe: Callable[[], Transcribe | None] = lambda: None,
                     decoder: Decoder = decode_audio, wake_word: str = "arvex",
                     opening: Callable[[], OpeningSound | None] = lambda: None,
                     vapid: VapidStore = STORE,
                     dashboard: Callable[[], Awaitable[dict]] | None = None,
                     context: PhoneContext | None = None, quick: QuickBackend | None = None,
                     shots: ShotStore | None = None, shorts_root: Path | None = None,
                     long_root: Path | None = None, beats: BeatInbox | None = None,
                     approver: PhoneApprover | None = None,
                     follow_up_seconds: float = 6.0, vad: SegmenterConfig | None = None) -> web.Application:
    from . import phone  # shared_phone_context is read there at call time, so a patch on arvex.phone applies

    app = web.Application(middlewares=[make_guard(host_name)], client_max_size=MAX_VOICE_BYTES)
    app[DEVICES_KEY] = devices
    rp_id = phone_rp_id(host_name)  # "" turns Face ID off: the origin and RP id come from ARVEX_PHONE_HOST
    s = PhoneState(
        hub=hub, devices=devices, web_dir=web_dir, face_dir=face_dir, face=face, transcribe=transcribe,
        decoder=decoder, opening=opening, vapid=vapid, dashboard=dashboard,
        phone_context=context if context is not None else phone.shared_phone_context(), quick=quick,
        shot_store=shots if shots is not None else ShotStore(), shorts_root=shorts_root, long_root=long_root,
        rc_inbox=beats if beats is not None else BeatInbox.with_token(
            RC_DATA / BEATS_FILE, RC_DATA / SETTING_FILE, os.environ.get(RC_TOKEN_ENV, "")),
        approver=approver, wake=WakeWordMatcher(wake_word), rp_id=rp_id, origin=f"https://{rp_id}",
        follow_up_seconds=max(0.0, float(follow_up_seconds)), vad=vad if vad is not None else SegmenterConfig())

    # The hooks in the order they had: "forget my phones" drops the state first, then closes the sockets.
    devices.on_unpair.append(partial(drop_held, s))
    devices.online_count = lambda: len({t for t in s.sockets.values() if devices.is_paired(t)})
    devices.on_unpair.append(partial(cut_off_unpaired, s))
    hub.watch(partial(fan_out, s))

    face_id = face_id_routes(s)
    h = {**pair_routes(s), **face_id, **status_routes(s), **ask_routes(s), **quick_routes(s), **shorts_routes(s),
         **socket_routes(s, face_id), **report_routes(s)}
    app.router.add_get("/", h["page"])
    app.router.add_get("/manifest.webmanifest", h["manifest"])
    app.router.add_get("/sw.js", h["service_worker"])
    app.router.add_post("/api/pair", h["pair"])
    app.router.add_get("/api/push/key", h["push_key"])
    app.router.add_post("/api/push/subscribe", h["push_subscribe"])
    app.router.add_delete("/api/push/subscribe", h["push_unsubscribe"])
    app.router.add_post("/api/passkey/options", h["passkey_options"])
    app.router.add_post("/api/passkey/register", h["passkey_register"])
    app.router.add_get("/api/check", h["check"])
    app.router.add_get("/api/dashboard", h["dashboard_data"])
    app.router.add_post("/api/rc/beat", h["rc_beat"])
    app.router.add_get("/api/audio/{clip_id}", h["audio"])
    app.router.add_get("/api/opening", h["opening_music"])
    app.router.add_post("/api/voice", h["voice"])
    app.router.add_post("/api/ask", h["ask"])
    app.router.add_post("/api/context", h["phone_context_update"])
    app.router.add_post("/api/report", h["report"])  # #2167
    app.router.add_get("/api/quick", h["quick_options"])
    app.router.add_post("/api/quick", h["quick_action"])
    app.router.add_get("/api/quick/shot/{shot_id}", h["quick_shot"])
    app.router.add_get("/api/shorts/{short_id}", h["short_data"])
    app.router.add_get("/api/shorts/{short_id}/video", h["short_video"])
    app.router.add_get("/api/long/{long_id}", h["long_data"])
    app.router.add_get("/api/long/{long_id}/video", h["long_video"])
    app.router.add_post("/api/shorts/{short_id}/choice", h["short_choice"])
    app.router.add_post("/api/shorts/{short_id}/changes", h["short_changes"])
    app.router.add_get(r"/api/shorts/{short_id}/stills/{n:\d{1,2}}", h["short_still"])
    app.router.add_post("/api/shorts/{short_id}/storyboard/ok", h["short_storyboard_ok"])
    app.router.add_get("/api/ws", h["websocket"])
    app.router.add_static("/static/", web_dir, show_index=False)
    app.router.add_get("/face/{name}", h["face_file"])  # the PC's face designs, drawn on the phone too
    return app
