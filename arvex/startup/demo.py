"""`--demo`: serves only the face (127.0.0.1 only, unless the owner changes the host), cycling its four states.

Moved out of `serving.py` (#1757), which re-exports `serve_demo` so `from arvex.startup.serving import serve_demo`
keeps working.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from aiohttp import web

from ..config import Settings
from ..hub import UIHub
from ..server import create_app
from .bind import open_face
from .faces import build_screens, open_face_on_screens
from .loop_errors import install_hangup_handler

log = logging.getLogger("arvex")


async def serve_demo(settings: Settings, args: argparse.Namespace) -> None:
    """Serve only the face, cycling its four states. Nothing is recorded or sent anywhere."""
    install_hangup_handler(asyncio.get_running_loop())  # a closed face tab isn't an error (#1966)
    runner = web.AppRunner(create_app(UIHub(), face=settings.face))
    await runner.setup()
    await open_face(runner, settings)
    url = f"{settings.ui_url}?demo"
    screens = build_screens(settings)
    if settings.open_browser and not args.no_browser:
        open_face_on_screens(settings, screens, settings.fullscreen and not args.windowed, demo=True, fps=args.debug)
    log.info("Face demo running at %s. Press Ctrl+C here to stop.", url)
    try:
        await asyncio.Event().wait()
    finally:
        screens.close()
        await runner.cleanup()
