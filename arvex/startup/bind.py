"""Opening the face's port, for `serve` and `serve_demo` (#1097).

Before binding, ARVEX looks at who holds the port. Another program: one plain line on the console (run.bat then
waits for a key), the same words as a phone push when ntfy is set up (with "a program" for its name, since the
ntfy server may be public), and the program's command line in the log.
Another ARVEX, or no holder found: today's "Is ARVEX already running?" with no push. ARVEX never stops the other
program. A bind that fails anyway (something took the port in between) is looked at again.
"""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from .. import ports
from ..config import Settings, _env_bool
from .errors import StartupError

log = logging.getLogger("arvex")

PUSH_TIMEOUT = 5.0  # seconds for the one push before ARVEX exits


async def push_busy(settings: Settings, text: str) -> None:
    """One push through the same ntfy channel the starter uses. Skipped quietly when ntfy isn't set up."""
    from ..notify.channels import NtfyChannel, Urgency

    ntfy = NtfyChannel(settings.ntfy_topic, settings.ntfy_url, settings.ntfy_token,
                       dry_run=_env_bool("ARVEX_ALERTS_DRY_RUN", False))
    try:
        if ntfy.configured and not await asyncio.wait_for(ntfy.send(text, Urgency.NORMAL), PUSH_TIMEOUT):
            log.warning("The push to the phone didn't go out")
    except asyncio.TimeoutError:
        log.warning("The push to the phone didn't go out (no answer in %.0f s)", PUSH_TIMEOUT)
    finally:
        await ntfy.close()


async def open_face(runner: web.AppRunner, settings: Settings) -> None:
    """Bind the face server, or clean up `runner` and raise StartupError saying who holds the port."""
    held = await asyncio.to_thread(ports.holder, settings.port)
    if held is not None and held.kind == ports.FOREIGN:
        await _refuse(runner, settings, held)
    try:
        await web.TCPSite(runner, settings.host, settings.port).start()
    except OSError as exc:
        held = await asyncio.to_thread(ports.holder, settings.port)
        if held is not None and held.kind == ports.FOREIGN:
            await _refuse(runner, settings, held, exc)
        await runner.cleanup()
        if held is not None:
            log.error("%s", ports.holder_line(settings.port, held))
        raise StartupError(f"Couldn't open {settings.ui_url} ({exc}). Is ARVEX already running?") from exc


async def _refuse(runner: web.AppRunner, settings: Settings, held: ports.Holder, cause: OSError | None = None) -> None:
    await runner.cleanup()
    log.error("%s", ports.holder_line(settings.port, held))
    await push_busy(settings, ports.busy_text("face", settings.port, held, named=False))  # no name off the PC
    raise StartupError(ports.busy_text("face", settings.port, held)) from cause
