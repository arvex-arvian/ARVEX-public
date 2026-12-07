"""Token hashes, held actions, pairing codes, and each paired phone's push and Face ID keys.

Moved out of `phone.py` (#1713). `DeviceKeys` is the part of `PhoneDevices` that reads and writes one phone's
entry (its Web Push subscription and its passkey); `PhoneDevices` in `phone_devices.py` adds the list itself.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol

from .passkey import Passkey, PasskeyError, from_b64url
from .phone_limits import BARE_HOST, CODE_ATTEMPTS


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class PhoneApprover(Protocol):
    """The assistant's side of a Face ID approval (#14)."""

    def allowed(self) -> bool:
        """Whether a phone may approve now (False while voice lock is on)."""

    async def approve(self, confirm_id: str, phone_name: str) -> str:
        """Answer the open question with yes: "ok", "stale", "refused" or "locked"."""


def phone_rp_id(host_name: str) -> str:
    """The WebAuthn RP id (and origin host) for Face ID: ARVEX_PHONE_HOST when it is a bare name, else ""."""
    return host_name.lower() if host_name and BARE_HOST.fullmatch(host_name) else ""


@dataclass
class HeldAction:
    """A text or call read back to a phone and waiting for its yes (#191)."""

    token_sha256: str
    action: dict
    expires: float


@dataclass
class PairingCode:
    code: str
    expires: float
    attempts_left: int = CODE_ATTEMPTS


class DeviceKeys:
    """One paired phone's entry: its push subscription, its passkey and its name. Mixed into `PhoneDevices`."""

    phones: list[dict]

    def _entry(self, token: str | None) -> dict | None:
        if not token:
            return None
        wanted = _hash(token)
        return next((p for p in self.phones if hmac.compare_digest(p["token_sha256"], wanted)), None)

    def set_push(self, token: str | None, subscription: dict) -> bool:
        """Keep a phone's Web Push subscription (one per device) next to its token hash."""
        entry = self._entry(token)
        if entry is None:
            return False
        entry["push"] = subscription
        return True

    def clear_push(self, token: str | None) -> bool:
        entry = self._entry(token)
        return entry is not None and entry.pop("push", None) is not None

    def drop_push(self, endpoint: str) -> bool:
        """Forget the subscription the push service said is gone (404 or 410)."""
        dropped = False
        for phone in self.phones:
            push = phone.get("push")
            if isinstance(push, dict) and push.get("endpoint") == endpoint:
                del phone["push"]
                dropped = True
        return dropped

    def push_subs(self) -> list[dict]:
        return [p["push"] for p in self.phones
                if isinstance(p.get("push"), dict) and isinstance(p["push"].get("endpoint"), str)]

    # --- Face ID passkeys (#14): one per phone, kept in its entry, so unpairing a phone deletes it too ---

    def passkey(self, token: str | None) -> Passkey | None:
        entry = self._entry(token)
        return Passkey.from_json(entry.get("passkey")) if entry is not None else None

    def user_handle(self, token: str | None) -> bytes | None:
        """The WebAuthn user id of this phone's passkey, so registering again replaces it on the phone too."""
        entry = self._entry(token)
        stored = entry.get("passkey") if entry is not None else None
        try:
            return from_b64url(stored.get("user_handle")) if isinstance(stored, dict) else None
        except PasskeyError:
            return None

    def set_passkey(self, token: str | None, pk: Passkey, user_handle: bytes) -> bool:
        """Keep (or replace) this phone's passkey: credential id, public key and sign count only."""
        entry = self._entry(token)
        if entry is None:
            return False
        entry["passkey"] = pk.to_json(user_handle)
        return True

    def clear_passkey(self, token: str | None) -> None:
        entry = self._entry(token)
        if entry is not None:
            entry.pop("passkey", None)

    def bump_sign_count(self, token: str | None, count: int) -> bool:
        entry = self._entry(token)
        stored = entry.get("passkey") if entry is not None else None
        if not isinstance(stored, dict):
            return False
        stored["sign_count"] = count
        return True

    def phone_name(self, token: str | None) -> str:
        entry = self._entry(token)
        return str(entry.get("name", "iPhone")) if entry is not None else "iPhone"
