"""The face's connections: sending to every client, playing clips and incoming messages.

Split out of `arvex/hub.py` (#1731). `UIHub` gets these methods from `HubClients` and sets every attribute below
in its own `__init__`.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable

from .vault.redact import REDACTOR

log = logging.getLogger("arvex.hub")  # the same logger name as before the split

MessageHandler = Callable[[dict], Awaitable[None] | None]
Watcher = Callable[[dict], None]


class HubClients:
    """Outgoing messages, audio playback and incoming messages, for `UIHub`."""

    clients: set
    panel: str | None
    clips: dict[str, bytes]
    playing_clip: str | None
    connected: asyncio.Event
    _played: dict[str, asyncio.Future]
    _handlers: list[MessageHandler]
    _watchers: list[Watcher]

    # --- outgoing -------------------------------------------------------
    @property
    def has_clients(self) -> bool:
        return bool(self.clients)

    def watch(self, watcher: Watcher) -> None:
        """Call `watcher` with every message sent to the face. It must be quick and never block."""
        self._watchers.append(watcher)

    async def broadcast(self, message: dict) -> None:
        message = REDACTOR.scrub_obj(message)  # the face, the phone and the heard log never see a saved password
        for watcher in self._watchers:
            try:
                watcher(message)
            except Exception:
                log.exception("A face message watcher failed")
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except (ConnectionError, RuntimeError):
                dead.append(ws)
        for ws in dead:
            self.remove_client(ws)

    async def play(self, audio: bytes, text: str = "", timeout: float = 30.0) -> bool:
        """Ask the browser to play an MP3 clip and wait until it reports it finished.

        Returns True only when the browser confirms the clip finished. Returns False if no
        browser is connected, playback is stopped, the last browser disconnects, or it times out.
        """
        if not self.clients:
            log.warning("No browser connected, so ARVEX can't be heard. Open the face page first.")
            return False
        clip_id = secrets.token_urlsafe(16)
        self.clips[clip_id] = audio
        future = asyncio.get_running_loop().create_future()
        self._played[clip_id] = future
        self.playing_clip = clip_id
        try:
            await self.broadcast({"type": "speak", "id": clip_id, "url": f"/audio/{clip_id}", "text": text})
            return bool(await asyncio.wait_for(future, timeout))
        except asyncio.TimeoutError:
            log.warning("Browser did not confirm clip %s within %.0fs", clip_id, timeout)
            return False
        finally:
            self._played.pop(clip_id, None)
            self.clips.pop(clip_id, None)
            if self.playing_clip == clip_id:
                self.playing_clip = None

    async def stop_audio(self) -> None:
        await self.broadcast({"type": "stop_audio"})
        for future in self._played.values():
            if not future.done():
                future.set_result(False)

    # --- incoming -------------------------------------------------------
    def add_client(self, ws) -> None:
        self.clients.add(ws)
        self.connected.set()

    def remove_client(self, ws) -> None:
        self.clients.discard(ws)
        if not self.clients:
            self.connected.clear()
            self.panel = None  # a face that comes back starts with both panels shut
            # Nobody is left to finish playback; release anyone waiting on it.
            for future in self._played.values():
                if not future.done():
                    future.set_result(False)

    def on_message(self, handler: MessageHandler) -> None:
        self._handlers.append(handler)

    async def handle_message(self, message: dict) -> None:
        if message.get("type") == "played":
            future = self._played.get(str(message.get("id")))
            if future is not None and not future.done():
                future.set_result(True)
            return
        for handler in self._handlers:
            result = handler(message)
            if asyncio.iscoroutine(result):
                await result
