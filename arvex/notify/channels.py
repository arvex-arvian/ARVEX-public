"""Ways to reach Dilshan. A channel's send() never raises and never logs a secret.

Import-only shim (#1741): each channel lives in its own `channels_<name>.py`; old imports keep working.
"""

from __future__ import annotations

import sys  # noqa: F401  (tests patch `arvex.notify.channels.sys.platform`)

from .channels_desktop import DESKTOP_TIMEOUT, DesktopChannel, _load_winotify
from .channels_http import HTTP_TIMEOUT, TelegramChannel, _HttpChannel
from .channels_local import Channel, FaceChannel, SpokenChannel, ToastChannel, log
from .channels_ntfy import _TOPIC, MAX_ACK_BASE, SHORT_TOPIC, URGENT_BODY, NtfyChannel
from .channels_push import PUSH_BODY, PUSH_TTL, PushChannel
from .policy import Urgency
from .webpush import encrypt, valid_endpoint

# DesktopChannel reads DESKTOP_TIMEOUT from here at send time, so patching it on this module still applies.
__all__ = [
    "DESKTOP_TIMEOUT", "HTTP_TIMEOUT", "MAX_ACK_BASE", "PUSH_BODY", "PUSH_TTL", "SHORT_TOPIC", "URGENT_BODY",
    "_TOPIC", "Channel", "DesktopChannel", "FaceChannel", "NtfyChannel", "PushChannel", "SpokenChannel",
    "TelegramChannel", "ToastChannel", "Urgency", "_HttpChannel", "_load_winotify", "encrypt", "log",
    "valid_endpoint",
]
