"""Web Push to the paired iPhone web app (#112)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from .channels_http import _HttpChannel
from .policy import Urgency
from .webpush import encrypt, valid_endpoint

log = logging.getLogger("arvex.notify.channels")  # one logger name for the channels, as before the split

PUSH_BODY = {Urgency.URGENT: "ARVEX needs your attention", Urgency.NORMAL: "ARVEX has an update"}
PUSH_TTL = "3600"  # seconds the push service keeps an alert for a phone that is off


class PushChannel(_HttpChannel):
    """Web Push to the paired iPhone web app (#112). The real alert text never leaves the PC.

    `devices` is the PhoneDevices list (arvex/phone.py), `keys` a VapidStore, `encrypt` the RFC 8291 encoder.
    """

    name = "push"

    def __init__(self, devices, keys, encrypt: Callable[[dict, dict], bytes] | None = None,
                 save: Callable[[], None] | None = None, session_factory=None, dry_run: bool = False) -> None:
        super().__init__(session_factory, dry_run)
        self._devices = devices
        self._keys = keys
        self._encrypt = encrypt
        self._save = save or devices.save

    @property
    def configured(self) -> bool:
        return bool(self._devices.push_on and self._devices.push_subs())

    async def send(self, text: str, urgency: Urgency) -> bool:
        """Push to every subscribed phone. True if at least one accepted it. `text` is ignored on purpose."""
        try:
            subs = self._devices.push_subs() if self._devices.push_on else []
            if not subs:
                return False
            if self._dry("push", PUSH_BODY[urgency]):
                return True
            keys = await asyncio.to_thread(self._keys.get)
            if keys is None:
                return False
            payload = {"title": "ARVEX", "body": PUSH_BODY[urgency]}
            delivered = False
            for sub in subs:
                delivered |= await self._send_one(keys, sub, payload, urgency)
            return delivered
        except Exception as exc:
            log.warning("Push failed: %s", type(exc).__name__)
            return False

    async def _send_one(self, keys, sub: dict, payload: dict, urgency: Urgency) -> bool:
        endpoint = sub.get("endpoint")
        if not valid_endpoint(endpoint):  # data/phones.json is not trusted to name where the PC posts
            log.warning("Push skipped: a stored subscription is not an Apple push address")
            return False
        try:
            encode = self._encrypt or encrypt
            body = await asyncio.to_thread(encode, sub, payload)
            headers = {**keys.headers(endpoint), "TTL": PUSH_TTL, "Content-Encoding": "aes128gcm",
                       "Content-Type": "application/octet-stream",
                       "Urgency": "high" if urgency is Urgency.URGENT else "normal"}
            async with self._get_session().post(endpoint, data=body, headers=headers,
                                                allow_redirects=False) as resp:
                if 200 <= resp.status < 300:
                    return True
                if resp.status in (404, 410):  # the phone removed the app or the subscription
                    if self._devices.drop_push(endpoint):
                        await asyncio.to_thread(self._save)
                    log.info("Push: a phone's subscription is gone; removed it")
                else:
                    log.warning("Push failed: HTTP %s", resp.status)
        except Exception as exc:  # the endpoint is a bearer capability, so never log the exception text
            log.warning("Push failed: %s", type(exc).__name__)
        return False
