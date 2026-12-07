"""The grant side of "connect YouTube" (`youtube_auth.py`): the token store, telling Dilshan, status and disconnect.

Split out of `youtube_auth.py` (#1753) as a mixin that `YouTubeAuthSkill` inherits, so the methods and their
behaviour are unchanged. The leading underscore keeps skill discovery from loading this module as a skill.
"""

from __future__ import annotations

import asyncio
import logging

from ..google_oauth import (
    ClientRejected,
    GoogleUnreachable,
    OAuthError,
    SignInExpired,
    TokenStore,
    access_token,
    aiohttp_post,
    forget_access_token,
    revoke,
)
from ..notify.policy import Urgency
from . import SkillContext
from ._youtube_auth_said import (
    PRODUCT,
    SAID_CONNECTED,
    SAID_DISCONNECTED,
    SAID_DISCONNECTED_LOCAL,
    SAID_NO_CLIENT,
    SAID_NOT_CONNECTED,
    SAID_NOTHING_TO_REMOVE,
    SAID_OFFLINE,
    SAID_RECONNECT,
    SAID_REJECTED,
    SCOPES,
)

log = logging.getLogger("arvex.skills.youtube_auth")  # the skill's logger, as before the split


class YouTubeAccountMixin:
    """Needs `client`, `store` and `post` set by `YouTubeAuthSkill.__init__`."""

    # --- helpers -----------------------------------------------------------------------------
    def _store(self) -> TokenStore:
        if self.store is None:
            from ..google_oauth import KeyringTokenStore
            self.store = KeyringTokenStore()
        return self.store

    def _post(self):
        return self.post or aiohttp_post()

    @staticmethod
    async def _tell(ctx: SkillContext, line: str) -> None:
        if ctx.notifier is None:
            return
        try:
            await asyncio.wait_for(ctx.notifier.notify(line, Urgency.URGENT), 10.0)
        except asyncio.TimeoutError:
            log.warning("youtube_auth: the notifier took too long to deliver the result")

    # --- status ------------------------------------------------------------------------------
    async def _status(self) -> str:
        if self.client is None:
            return SAID_NO_CLIENT
        store = self._store()
        grant = await asyncio.to_thread(store.load, PRODUCT)
        if grant is None:
            return SAID_NOT_CONNECTED
        if not set(SCOPES) <= set(grant.scopes):
            return SAID_RECONNECT
        try:
            await access_token(self.client, grant, post=self._post())
        except SignInExpired:
            forget_access_token(grant)
            await asyncio.to_thread(store.delete, PRODUCT)
            return SAID_RECONNECT
        except GoogleUnreachable:
            return SAID_OFFLINE
        except ClientRejected:
            return SAID_REJECTED
        except OAuthError:
            return SAID_RECONNECT
        return SAID_CONNECTED

    # --- disconnect --------------------------------------------------------------------------
    async def _disconnect(self) -> str:
        store = self._store()
        grant = await asyncio.to_thread(store.load, PRODUCT)
        if grant is None:
            return SAID_NOTHING_TO_REMOVE
        forget_access_token(grant)
        await asyncio.to_thread(store.delete, PRODUCT)  # local first: it counts even when Google can't be reached
        revoked = await revoke(grant.refresh_token, post=self._post())
        log.info("youtube_auth: disconnected (revoked=%s)", revoked)
        return SAID_DISCONNECTED if revoked else SAID_DISCONNECTED_LOCAL
