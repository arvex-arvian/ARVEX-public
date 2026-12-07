"""`PhoneState`: what the phone server's routes share, and the hooks that clear it. Moved out of `phone.py` (#1713).

Each value was a local of `create_phone_app` before, under the same name. Lists, dicts and locks change in place,
so the route modules can unpack them once: never assign a new object to a `PhoneState` field after it is built.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from aiohttp import web

from . import phone_events
from .audio_noise import SegmenterConfig
from .hub import IDLE, SPEAKING, THINKING, UIHub
from .notify.webpush import VapidStore
from .opening import OpeningSound
from .phone_devices import PhoneDevices
from .phone_guard import bearer
from .phone_keys import HeldAction, PhoneApprover
from .phone_limits import FOLLOW_GRACE_SECONDS, Decoder, Transcribe
from .phone_quick import QuickBackend, ShotStore
from .phonecontext import PhoneContext
from .wake import WakeWordMatcher
from .watch.rc_warm import BeatInbox


@dataclass
class VoiceTurn:
    """Where one phone's last hands-free command is (#1970): `pending` until ARVEX is seen thinking or speaking,
    `busy` until it is idle again, then `done` at `done_at` (devices.clock()). Only a `done` turn opens the follow-up
    window, so an idle sent before the turn even started can't open it early. An ask that never makes ARVEX busy
    (refused while paused, say) stays `pending` until that phone's next command: no window, so it fails closed."""

    status: str = "pending"  # "pending" | "busy" | "done"
    done_at: float = 0.0


@dataclass(eq=False)
class PhoneState:
    """The phone app's settings and its in-memory state, one per `create_phone_app`."""

    hub: UIHub
    devices: PhoneDevices
    web_dir: Path
    face_dir: Path
    face: str
    transcribe: Callable[[], Transcribe | None]
    decoder: Decoder
    opening: Callable[[], OpeningSound | None]
    vapid: VapidStore
    dashboard: Callable[[], Awaitable[dict]] | None
    phone_context: PhoneContext
    quick: QuickBackend | None
    shot_store: ShotStore
    shorts_root: Path | None
    long_root: Path | None
    rc_inbox: BeatInbox
    approver: PhoneApprover | None
    wake: WakeWordMatcher
    rp_id: str  # "" turns Face ID off: the origin and RP id come from ARVEX_PHONE_HOST
    origin: str
    follow_up_seconds: float = 6.0  # ARVEX_FOLLOW_UP_SECONDS: how long a hands-free phone listens after a reply
    vad: SegmenterConfig = field(default_factory=SegmenterConfig)  # the PC mic's own values, sent by /api/check
    rc_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    rc_last: list[float] = field(default_factory=lambda: [float("-inf")])  # when the last beat was taken
    save_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    held: list[HeldAction] = field(default_factory=list)  # the one text or call waiting for a yes, in memory only
    in_flight: list[bool] = field(default_factory=list)  # not empty while an /api/ask waits for its turn
    ask_times: dict[str, float] = field(default_factory=dict)  # when each token last asked, for ASK_GAP
    context_times: dict[str, float] = field(default_factory=dict)  # each token's last calendar, for CONTEXT_GAP
    quick_flight: list[bool] = field(default_factory=list)  # not empty while a quick action runs
    quick_times: dict[str, float] = field(default_factory=dict)  # each token's last quick action, for QUICK_GAP
    short_times: dict[str, float] = field(default_factory=dict)  # each token's last pick or note, for SHORT_GAP
    # phone events (#1099), per token hash so a reconnect doesn't refill it
    event_limiter: phone_events.Limiter = field(default_factory=phone_events.Limiter)
    # Face ID (#14), in memory only. (confirm id, token hash) -> challenge, or None once that phone has tried.
    approve_challenges: dict[tuple[str, str], bytes | None] = field(default_factory=dict)
    # token hash -> (challenge, user handle) for a registration
    setup_challenges: dict[str, tuple[bytes, bytes]] = field(default_factory=dict)
    watchers: set = field(default_factory=set)
    sockets: dict[web.WebSocketResponse, str] = field(default_factory=dict)  # each open phone socket and its token
    recent: dict[str, dict] = field(default_factory=dict)  # the last thing said each way, for a phone opening late
    pending_confirm: list[dict] = field(default_factory=list)  # the open confirm question, if any (at most one)
    voice_turns: dict[str, VoiceTurn] = field(default_factory=dict)  # token hash -> its last hands-free turn, in RAM
    # The token hash whose words last went to ARVEX: only that phone's sockets get `hands_free`, so a command said
    # to one phone never opens another phone's mic (#1970). "" until a phone asks, and again after "forget".
    asker: list[str] = field(default_factory=lambda: [""])

    def need_token(self, request: web.Request) -> None:
        if not self.devices.is_paired(bearer(request)):
            raise web.HTTPUnauthorized(text="Pair this phone first")

    def follow_open(self, token_hash: str) -> bool:
        """A `listen=follow` clip from this phone may skip the wake word: its last turn was seen busy, ended at most
        follow_up_seconds + FOLLOW_GRACE_SECONDS ago, and ARVEX is idle now (so never its own voice mid-reply).

        The hub's state is shared: a PC-mic turn ending while a phone clip waits can mark the phone's turn done a
        little early. The window is still short and needs idle, so that is accepted; don't loosen these checks.
        ARVEX_FOLLOW_UP_SECONDS=0 turns follow-ups off, so then there is no window at all."""
        turn = self.voice_turns.get(token_hash)
        return (self.follow_up_seconds > 0 and turn is not None and turn.status == "done" and self.hub.state == IDLE
                and self.devices.clock() - turn.done_at <= self.follow_up_seconds + FOLLOW_GRACE_SECONDS)


def drop_held(s: PhoneState) -> None:
    s.approve_challenges.clear()
    s.setup_challenges.clear()
    s.held.clear()
    s.ask_times.clear()
    s.context_times.clear()
    s.quick_times.clear()
    s.short_times.clear()
    s.event_limiter.clear()
    s.voice_turns.clear()  # no follow-up window outlives its phone
    s.asker[0] = ""  # and no forgotten phone gets the next mic switch
    s.shot_store.clear()  # "forget my phones": no screenshot outlives its phone


def cut_off_unpaired(s: PhoneState) -> None:
    for socket, token in list(s.sockets.items()):
        if not s.devices.is_paired(token):
            asyncio.ensure_future(_cut_off(socket))


def fan_out(s: PhoneState, message: dict) -> None:
    if message.get("type") == "paused" and message.get("paused"):
        s.held.clear()  # the kill switch also cancels a text waiting for its yes
        s.shot_store.clear()  # and drops any screenshot waiting for the phone
        s.approve_challenges.clear()  # and any Face ID approval in flight
        s.voice_turns.clear()  # and any phone's follow-up window: the next clip needs the wake word again
    if message.get("type") == "state":
        _follow_turns(s, message.get("state"))
    if message.get("type") == "confirm":
        s.pending_confirm[:] = [message]
        s.approve_challenges.clear()  # one question at a time: an older question's challenges are dead
    elif message.get("type") == "confirm_done" and s.pending_confirm \
            and s.pending_confirm[0].get("id") == message.get("id"):
        s.pending_confirm.clear()
        s.approve_challenges.clear()  # answered anywhere: a late phone answer finds no challenge
    if message.get("type") == "transcript":
        if message.get("role") == "user":
            s.recent.clear()
        s.recent[str(message.get("role"))] = message
    for forward in list(s.watchers):
        forward(message)


def _follow_turns(s: PhoneState, state: object) -> None:
    """Move each phone's hands-free turn on with ARVEX's state: pending -> busy -> done, never pending -> done."""
    for turn in s.voice_turns.values():
        if turn.status == "pending" and state in (THINKING, SPEAKING):
            turn.status = "busy"
        elif turn.status == "busy" and state == IDLE:
            turn.status, turn.done_at = "done", s.devices.clock()


async def _cut_off(ws: web.WebSocketResponse) -> None:
    """Close a phone's socket with the code that makes the page forget its token and ask to pair again."""
    await _close(ws, 4401, b"Pair this phone first")


async def _close(ws: web.WebSocketResponse, code: int = 1011, message: bytes = b"") -> None:
    """Close a phone's socket; the page reconnects by itself unless the code is 4401."""
    if not ws.closed:
        with contextlib.suppress(ConnectionError, RuntimeError):
            await ws.close(code=code, message=message)
