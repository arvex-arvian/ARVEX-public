"""The shared HTTP base for phone channels, and Telegram."""

from __future__ import annotations

import logging
from collections.abc import Callable

import aiohttp

from .policy import Urgency

log = logging.getLogger("arvex.notify.channels")  # one logger name for the channels, as before the split

HTTP_TIMEOUT = 10.0  # seconds per phone request


class _HttpChannel:
    def __init__(self, session_factory: Callable[[], aiohttp.ClientSession] | None = None,
                 dry_run: bool = False) -> None:
        self.dry_run = dry_run  # ARVEX_ALERTS_DRY_RUN: log the length, make no network call
        self._session_factory = session_factory or (
            lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT)))
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = self._session_factory()
        return self._session

    def _dry(self, name: str, text: str) -> bool:
        if self.dry_run:
            log.info("dry run: would send %d characters via %s", len(text), name)
        return self.dry_run

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()


class TelegramChannel(_HttpChannel):
    name = "telegram"

    def __init__(self, token: str, chat_id: str, session_factory=None, dry_run: bool = False) -> None:
        super().__init__(session_factory, dry_run)
        self._token = token
        self._chat_id = chat_id

    @property
    def configured(self) -> bool:
        return bool(self._token and self._chat_id)

    async def send(self, text: str, urgency: Urgency) -> bool:
        if self._dry(self.name, text):
            return True
        # The token is part of the URL, so only the status or exception class is ever logged.
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        try:
            async with self._get_session().post(url, json={"chat_id": self._chat_id, "text": text}) as resp:
                if resp.status == 200:
                    return True
                log.warning("Telegram failed: HTTP %s", resp.status)
        except Exception as exc:
            log.warning("Telegram failed: %s", type(exc).__name__)
        return False
