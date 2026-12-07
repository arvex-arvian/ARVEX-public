"""Connect YouTube: "connect YouTube", "is YouTube connected?", "disconnect YouTube".

Signs in once in Dilshan's browser and keeps the grant in Windows Credential Manager (`arvex/google_oauth.py`).
Nothing is read from or sent to the channel here. There is no tool for Claude: a sign-in starts only from words
Dilshan said or typed at the PC, and the browser is never opened by the status question.

Split (#1753): the spoken lines, `PRODUCT` and `SCOPES` live in `_youtube_auth_said.py` and are re-exported here;
the token store, status and disconnect live in the `_youtube_auth_account.py` mixin.
"""

from __future__ import annotations

import asyncio
import logging
import re

from ..google_oauth import (
    ClientRejected,
    GoogleClient,
    OAuthError,
    StoreError,
    TokenStore,
    sign_in,
)
from ..vault.types import SecretStr
from . import Skill, SkillContext, env_str
from ._youtube_auth_account import YouTubeAccountMixin
from ._youtube_auth_said import (  # noqa: F401  (all re-exported: tests and youtube_upload read them from here)
    PRODUCT,
    SAID_AT_THE_PC,
    SAID_CONNECTED,
    SAID_DISCONNECTED,
    SAID_DISCONNECTED_LOCAL,
    SAID_NO_BROWSER,
    SAID_NO_CLIENT,
    SAID_NOT_CONNECTED,
    SAID_NOT_FINISHED,
    SAID_NOTHING_TO_REMOVE,
    SAID_NOW_CONNECTED,
    SAID_OFFLINE,
    SAID_OPENED,
    SAID_RECONNECT,
    SAID_REJECTED,
    SAID_RUNNING,
    SAID_STORE,
    SCOPES,
)

log = logging.getLogger(__name__)

OPENED_WAIT = 5.0  # seconds run() waits to learn whether the browser opened

_FILLER = re.compile(r"\b(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_CONNECT = re.compile(r"(?:connect|link) (?:to |my )?youtube(?: account| channel)?"
                      r"|(?:sign|log) in to youtube")
_STATUS = re.compile(r"is youtube (?:connected|linked|signed in|set up)|am i (?:signed|logged) in to youtube")
_DISCONNECT = re.compile(r"(?:disconnect|unlink) (?:from |my )?youtube(?: account| channel)?"
                         r"|(?:sign|log) out of youtube")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


class YouTubeAuthSkill(YouTubeAccountMixin, Skill):
    name = "youtube_auth"
    needs_speaker = True  # to turn down a sign-in asked for from the phone

    def __init__(self) -> None:
        self.client: GoogleClient | None = None
        self.store: TokenStore | None = None  # the real one is made on first use
        self.post = None
        self.open_browser = None
        self._task: asyncio.Task | None = None

    def setup(self, ctx: SkillContext) -> bool:
        client_id = env_str("GOOGLE_CLIENT_ID", "").strip()
        secret = env_str("GOOGLE_CLIENT_SECRET", "").strip()
        if client_id and secret:
            self.client = GoogleClient(client_id, SecretStr(secret))
        else:
            log.info("youtube_auth: GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET is not set (setup guide step 7)")
        return True  # stays on, so it can say which step is missing

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _CONNECT.fullmatch(t):
            return "connect"
        if _STATUS.fullmatch(t):
            return "status"
        if _DISCONNECT.fullmatch(t):
            return "disconnect"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request != "status" and getattr(ctx.speaker, "trigger", "") == "remote":
            return SAID_AT_THE_PC
        try:
            if request == "connect":
                return await self._connect(ctx)
            if request == "status":
                return await self._status()
            return await self._disconnect()
        except StoreError:
            return SAID_STORE

    # --- connect -----------------------------------------------------------------------------
    async def _connect(self, ctx: SkillContext) -> str:
        if self.client is None:
            return SAID_NO_CLIENT
        if self._task is not None and not self._task.done():
            return SAID_RUNNING
        opened: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        log.info("youtube_auth: connect started")
        task = asyncio.create_task(self._sign_in(ctx, self.client, opened), name="arvex-youtube-sign-in")
        task.add_done_callback(_log_crash)
        self._task = task
        try:
            ok = await asyncio.wait_for(asyncio.shield(opened), OPENED_WAIT)
        except asyncio.TimeoutError:
            ok = True
        return SAID_OPENED if ok else SAID_NO_BROWSER

    async def _sign_in(self, ctx: SkillContext, client: GoogleClient, opened: asyncio.Future[bool]) -> None:
        try:
            kwargs = {"open_browser": self.open_browser} if self.open_browser else {}
            grant = await sign_in(client, SCOPES, post=self._post(), opened=opened, **kwargs)
            await asyncio.to_thread(self._store().save, PRODUCT, grant)
        except asyncio.CancelledError:
            raise
        except StoreError:
            log.warning("youtube_auth: connect failed(StoreError)")
            await self._tell(ctx, SAID_STORE)
        except OAuthError as exc:
            log.warning("youtube_auth: connect failed(%s)", type(exc).__name__)
            await self._tell(ctx, SAID_REJECTED if isinstance(exc, ClientRejected) else SAID_NOT_FINISHED)
        except Exception as exc:
            log.warning("youtube_auth: connect failed(%s)", type(exc).__name__)
            await self._tell(ctx, SAID_NOT_FINISHED)
        else:
            log.info("youtube_auth: connect ok")
            await self._tell(ctx, SAID_NOW_CONNECTED)
        finally:
            if not opened.done():
                opened.set_result(False)


def _log_crash(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("youtube_auth: sign-in task crashed (%s)", type(task.exception()).__name__)
