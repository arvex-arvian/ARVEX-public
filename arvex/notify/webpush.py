"""Web Push for the iPhone web app (#112): the VAPID key pair, and the checks on a phone's subscription.

The private key lives in data/vapid_private.pem (git-ignored). It is never logged, never served and never
sent to the phone; only the public key is. The libraries (pywebpush, py_vapid, cryptography) are imported
when first used, so ARVEX still starts, with push off, if they aren't installed.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

VAPID_FILE = PROJECT_ROOT / "data" / "vapid_private.pem"
DEFAULT_CONTACT = "mailto:arvex@example.com"  # Apple rejects a missing or localhost `sub`
PUSH_HOST_SUFFIX = ".push.apple.com"  # the PC POSTs to a URL the phone chose, so only Apple's is allowed
MAX_ENDPOINT = 2048
JWT_SECONDS = 12 * 3600  # Apple allows up to 24 h
JWT_REFRESH_SECONDS = 3600  # sign a fresh one when less than this is left
_B64URL = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
P256DH_BYTES = 65  # an uncompressed P-256 point
AUTH_BYTES = 16


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def valid_endpoint(endpoint: object) -> bool:
    """An https URL on Apple's push service (port 443) and nothing else."""
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > MAX_ENDPOINT:
        return False
    try:
        url = urlparse(endpoint)
        host, port = (url.hostname or "").lower(), url.port
    except ValueError:
        return False
    return (url.scheme == "https" and host.endswith(PUSH_HOST_SUFFIX) and len(host) > len(PUSH_HOST_SUFFIX)
            and port in (None, 443) and not url.fragment)


def clean_subscription(body: object) -> dict | None:
    """The subscription a phone sent as {"endpoint", "keys": {"p256dh", "auth"}}, or None if it isn't sound."""
    if not isinstance(body, dict) or not valid_endpoint(body.get("endpoint")):
        return None
    keys = body.get("keys")
    if not isinstance(keys, dict):
        return None
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    for value, size in ((p256dh, P256DH_BYTES), (auth, AUTH_BYTES)):
        if not isinstance(value, str) or len(value) > 200 or not _B64URL.match(value):
            return None
        try:
            if len(_unb64(value)) != size:
                return None
        except (binascii.Error, ValueError):
            return None
    return {"endpoint": body["endpoint"], "p256dh": p256dh.rstrip("="), "auth": auth.rstrip("="),
            "added_at": int(time.time())}


class VapidKeys:
    """The PC's VAPID key pair: signs the header that proves a push comes from this PC."""

    def __init__(self, vapid, contact: str = "", clock: Callable[[], float] = time.time) -> None:
        self._vapid = vapid
        self._contact = contact if contact.startswith(("mailto:", "https://")) else DEFAULT_CONTACT
        self._clock = clock
        self._cache: dict[str, tuple[float, dict[str, str]]] = {}  # origin -> (expires, headers)
        self._lock = threading.Lock()

    @classmethod
    def load_or_create(cls, path: Path = VAPID_FILE, contact: str = "") -> VapidKeys:
        """Read the key file, or make a new pair on first run. Raises ImportError, OSError or ValueError."""
        from py_vapid import Vapid

        if path.exists():
            vapid = Vapid.from_pem(path.read_bytes())
        else:
            vapid = Vapid()
            vapid.generate_keys()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(vapid.private_pem())
            tmp.replace(path)
            log.info("Made a new push key for the phone app")
        return cls(vapid, contact)

    @property
    def public_b64url(self) -> str:
        """The public key as the phone's applicationServerKey wants it (an uncompressed point, unpadded)."""
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        raw = self._vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def headers(self, endpoint: str) -> dict[str, str]:
        """The Authorization header for one push service, signed for its origin and reused until nearly expired."""
        url = urlparse(endpoint)
        origin = f"{url.scheme}://{url.netloc}"
        now = self._clock()
        with self._lock:
            cached = self._cache.get(origin)
            if cached is not None and cached[0] - now > JWT_REFRESH_SECONDS:
                return dict(cached[1])
            expires = now + JWT_SECONDS
            signed = self._vapid.sign({"aud": origin, "exp": int(expires), "sub": self._contact})
            headers = {str(k): str(v) for k, v in signed.items()}
            self._cache[origin] = (expires, headers)
            return dict(headers)


class VapidStore:
    """Loads the keys once, on first use. get() blocks on disk, so call it through asyncio.to_thread."""

    def __init__(self, path: Path = VAPID_FILE, contact: Callable[[], str] = lambda: "") -> None:
        self.path = path
        self._contact = contact
        self._keys: VapidKeys | None = None
        self._failed = False
        self._lock = threading.Lock()

    def get(self) -> VapidKeys | None:
        with self._lock:
            if self._keys is None and not self._failed:
                try:
                    self._keys = VapidKeys.load_or_create(self.path, self._contact())
                except (ImportError, OSError, ValueError) as exc:
                    self._failed = True  # one clear line; the rest of ARVEX carries on without push
                    log.warning("Phone alerts are off: couldn't set up the push key (%s)", type(exc).__name__)
            return self._keys


STORE = VapidStore(contact=lambda: os.environ.get("ARVEX_PUSH_CONTACT", "").strip())  # shared by server and channel


def encrypt(subscription: dict, payload: dict) -> bytes:
    """The payload as an RFC 8291 aes128gcm body for one phone. Raises on a bad subscription."""
    from pywebpush import WebPusher

    info = {"endpoint": subscription["endpoint"],
            "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]}}
    reply = WebPusher(info).encode(json.dumps(payload).encode("utf-8"), "aes128gcm")
    return bytes(reply["body"])
