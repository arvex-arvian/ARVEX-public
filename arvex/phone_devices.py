"""`PhoneDevices`: the paired phones (hashes of their tokens only) and the pairing code. Moved out of `phone.py`
(#1713); one phone's push and passkey methods are in `DeviceKeys` (`phone_keys.py`)."""

from __future__ import annotations

import hmac
import json
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .phone_keys import DeviceKeys, PairingCode, _hash
from .phone_limits import CODE_ALPHABET, CODE_LENGTH, CODE_SECONDS, MAX_NAME, MAX_PHONES, SETUP_SECONDS

log = logging.getLogger("arvex.phone")  # the logger name from before the split


@dataclass
class PhoneDevices(DeviceKeys):
    """Paired phones (hashes of their tokens only) and the current pairing code."""

    path: Path
    phones: list[dict] = field(default_factory=list)
    push_on: bool = True  # "turn phone alerts off" keeps the subscriptions but stops sending
    pending: PairingCode | None = None
    clock: Callable[[], float] = time.monotonic
    on_unpair: list[Callable[[], None]] = field(default_factory=list)  # e.g. close the sockets of unpaired phones
    online_count: Callable[[], int] = lambda: 0  # phones with an open socket now; the phone server sets it
    setup_until: float = 0.0  # "set up Face ID on my phone" (#14): passkeys can be registered until then (memory only)

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("Couldn't read the paired phones list (%s); no phone is paired", type(exc).__name__)
            return
        phones = data.get("phones") if isinstance(data, dict) else None
        if isinstance(phones, list):
            self.phones = [p for p in phones if isinstance(p, dict) and isinstance(p.get("token_sha256"), str)]
        if isinstance(data, dict) and isinstance(data.get("push_on"), bool):
            self.push_on = data["push_on"]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"phones": self.phones, "push_on": self.push_on}, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    @property
    def full(self) -> bool:
        return len(self.phones) >= MAX_PHONES

    def new_code(self) -> str:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        self.pending = PairingCode(code, self.clock() + CODE_SECONDS)
        return code

    def pair(self, code: str, name: str) -> str | None:
        """A new device token if `code` is the live pairing code, else None. A code works once."""
        pending = self.pending
        if pending is None or self.clock() > pending.expires or self.full:
            self.pending = None
            return None
        typed = "".join(ch for ch in code.upper() if ch.isalnum())
        if not hmac.compare_digest(typed.encode(), pending.code.encode()):
            pending.attempts_left -= 1
            if pending.attempts_left <= 0:
                self.pending = None
                log.warning("Too many wrong pairing codes; that code no longer works")
            return None
        self.pending = None
        token = secrets.token_urlsafe(32)
        clean = " ".join(name.split())[:MAX_NAME] or "iPhone"
        self.phones.append({"name": clean, "token_sha256": _hash(token), "paired_at": int(time.time())})
        return token

    def unpair(self, token: str) -> None:
        """Take back a token just handed out (its phone never got it, or it couldn't be saved)."""
        wanted = _hash(token)
        self.phones = [p for p in self.phones if p["token_sha256"] != wanted]
        self._unpaired()

    def is_paired(self, token: str | None) -> bool:
        if not token:
            return False
        wanted = _hash(token)
        # Check every entry so the time taken doesn't say which one matched.
        found = False
        for phone in self.phones:
            found |= hmac.compare_digest(phone["token_sha256"], wanted)
        return found

    def open_passkey_setup(self, seconds: float = SETUP_SECONDS) -> None:
        self.setup_until = self.clock() + seconds

    def passkey_setup_left(self) -> float:
        """Seconds left to register a passkey, 0 when setup isn't open."""
        return max(0.0, self.setup_until - self.clock())

    def close_passkey_setup(self) -> None:
        self.setup_until = 0.0

    def forget_all(self) -> int:
        count = len(self.phones)
        self.phones = []
        self.pending = None
        self.close_passkey_setup()
        self._unpaired()
        return count

    def _unpaired(self) -> None:
        for listener in list(self.on_unpair):
            try:
                listener()
            except Exception:
                log.exception("Couldn't cut off an unpaired phone")
