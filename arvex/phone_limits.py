"""The phone server's limits, paths and the lines it shows the phone. Moved out of `phone.py` (#1713).

Tests patch some of these on `arvex.phone` (ASK_GAP, ASK_TIMEOUT, CONTEXT_GAP, QUICK_GAP, QUICK_TIMEOUT,
SHORT_GAP), so the route modules read those six from there at call time, never from here.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

import numpy as np

from .config import PROJECT_ROOT
from .passkey import MAX_FIELD
from .server import WEB_DIR

PHONE_WEB_DIR = WEB_DIR / "phone"
PHONES_FILE = PROJECT_ROOT / "data" / "phones.json"  # hashes of device tokens only; data/ is git-ignored
RC_DATA = PROJECT_ROOT / "data"  # the laptops' Remote Control beats and the keep-warm switch (#1121)
DEFAULT_PHONE_PORT = 8766
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L to misread on a phone
CODE_LENGTH = 8
CODE_SECONDS = 10 * 60
CODE_ATTEMPTS = 5  # wrong tries before the code stops working; ask ARVEX for a new one
MAX_PHONES = 10
MAX_NAME = 40
MAX_PUSH_BODY = 4096
MAX_ASK_CHARS = 2000
NEAR_WAKE = 70.0  # a hands-free clip this close to the wake word was probably meant for ARVEX: the phone says so
NEAR_SILENT_SECONDS = 1.0  # a hands-free clip with no words counts as a near miss only from this long
MAX_WS_MESSAGE = 16 * 1024
DASHBOARD_TIMEOUT = 8.0
QUICK_TIMEOUT = 25.0  # a quick action waits this long (the question at the PC included), then counts as no answer
QUICK_GAP = 2.0  # seconds between two quick actions from one phone
HELLO_SECONDS = 10.0  # a phone socket that doesn't send its token in time is closed
QUEUE_SIZE = 200  # messages waiting for one slow phone; past this the oldest go
TAILSCALE_SUFFIX = ".ts.net"
BARE_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?")  # ARVEX_PHONE_HOST: a name, no scheme or port
TOKEN_HEADER = "Authorization"
MAX_VOICE_BYTES = 3 * 1024 * 1024  # about 3 minutes of the phone's AAC; the app stops at VOICE_SECONDS
VOICE_SECONDS = 60
HANDS_FREE_SECONDS = 15  # a hands-free clip is one short sentence; longer is noise or a TV
# A `listen=follow` clip skips the wake word only this long past follow_up_seconds after its token's turn ended:
# the reply still has to play on the phone before the phone's own follow-up window starts (#1970).
FOLLOW_GRACE_SECONDS = 30.0
SAMPLE_RATE = 16000
TRANSCRIBE_TIMEOUT = 60.0
ASK_TIMEOUT = 20.0  # /api/ask waits this long for its turn; a Shortcut gives up on its own a little later
HOLD_SECONDS = 60.0  # a text or call read back stays waiting for its yes this long
MAX_REPLY_CHARS = 1000
ASK_DONE = "Done."
ASK_CANCELLED = "OK, I won't send it."
# kind -> the line for a yes and for anything else, where it isn't the text-or-call line above
DONE_LINES = {"event": "Added."}
CANCEL_LINES = {"event": "OK, I won't add it."}
ASK_BUSY = "I'm busy with something else. Try again in a moment."
ASK_TIMED_OUT = "ARVEX is busy at the PC. Try again."

Decoder = Callable[[bytes], np.ndarray]  # any audio file's bytes -> 16 kHz mono float32
Transcribe = Callable[[np.ndarray], Awaitable[str]]

# Face messages a phone gets, so its face moves like the PC's. Panels and the PC's sand stay on the PC: the phone
# plays its own sand (web/phone/phone.js) when it opens and when ARVEX wakes.
FORWARDED = {"state", "transcript", "speak", "stop_audio", "paused", "error", "face", "level", "toolbars",
             "confirm", "confirm_done", "passkey_setup", "hands_free"}
LEVEL_GAP = 0.08  # seconds between mic levels sent to a phone (the PC's face gets them ~30 times a second)
PAGE_POLICY = ("default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; "
               "media-src 'self' blob:; frame-ancestors 'none'")
# What a phone may send on to ARVEX. A phone can't confirm a tool action this way, and it can stop everything
# but never undo the kill switch: tools are resumed at the PC only. `confirm_approve` never reaches the hub: the
# phone server checks its Face ID assertion and then calls the PhoneApprover directly (#14).
ALLOWED_FROM_PHONE = {"ask", "stop", "stop_all", "reset", "confirm_deny"}  # never "trigger" or an approve
ASK_GAP = 1.0  # seconds between messages a phone may send to ARVEX, so a stuck page can't run up Claude turns
MAX_CONTEXT_BODY = 16 * 1024  # today's calendar and city (#123); 30 events fit in a few KB
CONTEXT_GAP = 5.0  # seconds between calendar sends from one phone
APPROVE_AT_PC = "Approve that at the PC for now."
# Face ID approvals (#14)
SETUP_SECONDS = 120.0  # "set up Face ID on my phone" opens registration for this long
MAX_PASSKEY_BODY = 4 * MAX_FIELD + 1024  # a registration: four base64url fields and the algorithm
FACE_ID_FAILED = "Face ID check failed, so nothing ran."
ALREADY_ANSWERED = "That question was already answered."
VOICE_LOCKED = "Voice lock is on: approve at the PC."
SETUP_CLOSED = "Face ID setup isn't open. Say \"set up Face ID on my phone\" at the PC."
NEEDS_HOST = "Face ID needs ARVEX_PHONE_HOST set to this PC's Tailscale name."
RESUME_AT_PC ="Tools can only be turned back on at the PC. Say \"resume tools\" there."
TOO_MANY_PHONES = "Too many phones are paired. Say \"forget my phones\" first."
MAX_SHORT_BODY = 4096  # a pick, or a change note of up to 500 characters
SHORT_GAP = 2.0  # seconds between two Short picks or notes from one phone, like QUICK_GAP
NO_SHORT = "No such Short."  # the same 404 body for every bad or unknown id
NO_LONG = "No such video."  # the same for a long video (#1114)
SHORT_PICKED = "Option {letter} it is. Say review the Short at the PC when you're ready."
SHORT_PICKED_STALE = "Option {letter} it is. That clears the earlier approval, so review it again before upload."
SHORT_NOTED = "Noted. It stays a draft until you pick again or ARVEX redrafts it."
STORYBOARD_OK = "Storyboard approved. No clips made, no credits spent."
STORYBOARD_MOVED = "It changed. Reload and check again."  # also when there is no storyboard
# The face designs the phone draws, from web/. Nothing else in web/ is served to the phone.
FACE_FILES = ("face-tokens.js", "face-shape.js", "face-lines.js", "face-land.js", "face-pace.js", "face-motion.js",
              "face-figure.js", "face-contours.js", "face-glow.js", "face-spray.js", "face-land-draw.js",
              "face.js", "head.js", "face-lifelike-draw.js", "face-lifelike.js", "face-hologram.js",
              "face-jarvis-draw.js", "face-jarvis.js", "stream.js")
