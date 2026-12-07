"""The Claude Code hook route (#65): only an event name and a folder name, with its own token.
Moved from server.py (#1729); `create_app` there registers it.
"""

from __future__ import annotations

import asyncio
import json
import logging

from aiohttp import web

from .hub import UIHub

log = logging.getLogger("arvex.server")  # one logger name for the face server, as before

HOOK_TOKEN_HEADER = "X-ARVEX-Hook-Token"
MAX_HOOK_BODY = 1024
HOOK_EVENTS = ("stop", "notification")
MAX_HOOK_PROJECT = 80


def hook_handlers(hub: UIHub) -> tuple:
    """(claude_hook, cancel_hooks): the route, and the cleanup that cancels alerts still running."""
    hook_tasks: set[asyncio.Task] = set()

    def hook_done(task: asyncio.Task) -> None:
        hook_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("Claude Code alert failed", exc_info=task.exception())

    async def claude_hook(request: web.Request) -> web.Response:
        """A Claude Code hook (#65): only an event name and a folder name. The reply never says if it was announced."""
        if request.headers.get("Origin") is not None:  # a browser page; the hook script is not a browser
            raise web.HTTPForbidden(text="Origin not allowed")
        slot, auth = hub.claude_hook, hub.claude_hook_auth
        if slot is None or auth is None:
            raise web.HTTPServiceUnavailable(text="Claude Code alerts are off")
        if not auth(request.headers.get(HOOK_TOKEN_HEADER)):
            raise web.HTTPForbidden(text="Bad token")
        if (request.content_length or 0) > MAX_HOOK_BODY:
            raise web.HTTPBadRequest(text="Body too large")
        raw = b""
        while len(raw) <= MAX_HOOK_BODY:  # the body can arrive in pieces: read to the end, never past the cap
            piece = await request.content.read(MAX_HOOK_BODY + 1 - len(raw))
            if not piece:
                break
            raw += piece
        if len(raw) > MAX_HOOK_BODY:
            raise web.HTTPBadRequest(text="Body too large")
        try:
            body = json.loads(raw)
        except ValueError:
            raise web.HTTPBadRequest(text="Bad JSON") from None
        if not isinstance(body, dict) or set(body) != {"event", "project"}:
            raise web.HTTPBadRequest(text="Expected exactly event and project")
        event, project = body["event"], body["project"]
        if (event not in HOOK_EVENTS or not isinstance(project, str)
                or not 1 <= len(project) <= MAX_HOOK_PROJECT):
            raise web.HTTPBadRequest(text="Bad event or project")
        task = asyncio.create_task(slot(event, project))  # the hook has 2 s; never wait for speech
        hook_tasks.add(task)
        task.add_done_callback(hook_done)
        return web.json_response({"ok": True}, status=202, headers={"Cache-Control": "no-store"})

    async def cancel_hooks(_app: web.Application) -> None:
        for task in list(hook_tasks):
            task.cancel()

    return claude_hook, cancel_hooks
