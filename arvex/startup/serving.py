"""Serving and shutdown: the face server (127.0.0.1 only, unless the owner changes the host), and the voiceprint
commands. `--demo` lives in `demo.py` (#1757) and `serve_demo` is re-exported here."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from aiohttp import web

from .. import glitches, workbrain
from ..config import Settings
from ..hotkey import register_hotkey
from ..hub import UIHub
from ..launcher import close_screen_windows
from ..notify import build_notifier
from ..server import create_app
from ..tvboard import board_of
from ..voiceclone import VoiceSelector
from ..voiceid import EcapaVerifier, VoiceIdError, delete_voice, enrol_voice
from ..window_close import close_windows_and_wait
from .bind import open_face
from .checks import SPEECH_FAILED_HINT, load_speech_model, warn_if_mic_silent
from .demo import serve_demo
from .face_wait_start import start_face_wait
from .faces import OLD_WINDOWS_CLOSE_SECONDS, close_screens_when_face_closes, face_reconnected, open_face_on_screens
from .loop_errors import install_hangup_handler
from .voice import DOWNLOAD_VOICE_HINT, local_voice_of, warm_up_local_voice
from .wiring import build_assistant, start_echo_cancelling

log = logging.getLogger("arvex")

# The names `arvex/main.py` imports from here, so `serve_demo` (moved to `demo.py`) stays importable.
__all__ = ["run_voice_command", "serve", "serve_demo"]


async def serve(settings: Settings, args: argparse.Namespace) -> None:
    install_hangup_handler(asyncio.get_running_loop())  # a closed face tab isn't an error (#1966)
    hub = UIHub()
    glitches.start(hub)  # lists ARVEX's own glitches in data/glitches.jsonl (#921); off with ARVEX_GLITCHES=0
    use_mic = not args.no_mic
    assistant = build_assistant(settings, hub, use_mic, settings.wake_enabled and not args.no_wake)
    if getattr(assistant.brain, "local_first", False):
        assistant.brain.keep_local_ready()  # load the local model now, not on the first easy question (#222)

    runner = web.AppRunner(create_app(hub, face=settings.face, memory=assistant.memory, levels=assistant.levels))
    await runner.setup()
    await open_face(runner, settings)  # names another program on the port instead of a bind error (#1097)
    log.info("Face running at %s", settings.ui_url)
    started = asyncio.get_running_loop().time()

    if assistant.transcriber is not None:
        log.info("Loading speech recognition...")
        try:
            await load_speech_model(assistant.transcriber)
        except Exception as exc:  # e.g. first run offline, so the model can't download
            log.error("Couldn't load speech recognition (%s). Running in typing-only mode: press Enter on the "
                      "face to type. %s", exc, SPEECH_FAILED_HINT)
            assistant.transcriber = assistant.mic = assistant.wake = None
    if assistant.mic is not None:
        await warn_if_mic_silent(assistant.mic.device)
        try:
            assistant.mic.start()
        except Exception as exc:
            log.error("Couldn't open the microphone (%s). Running in typing-only mode. "
                      "Try `python -m arvex --list-mics` and set ARVEX_MIC_DEVICE.", exc)
            assistant.transcriber = assistant.mic = assistant.wake = None  # frees the speech model too
    echo_reference = await start_echo_cancelling(settings, assistant)

    local_voice = local_voice_of(assistant.synthesizer)
    warm_up = None
    if local_voice is not None and local_voice.ready:
        warm_up = asyncio.create_task(warm_up_local_voice(local_voice))  # in the background, so startup isn't slower
    elif settings.tts == "auto":
        log.info("No backup voice yet, so ARVEX shows text if the online voice fails. %s", DOWNLOAD_VOICE_HINT)

    notifier = build_notifier(settings, hub, assistant)
    assistant.skill_context.notifier = notifier  # skills (watchers, message_me) send their alerts through it
    notifier.start()  # releases alerts held in quiet hours; nothing is sent unless a channel is configured
    tv_board = board_of(notifier)
    if tv_board is not None:
        tv_board.start()  # reads the TV once, so a side-screen TV shows job rows before the first alert (#84)

    selector = assistant.synthesizer
    warm_up_clone = None
    if isinstance(selector, VoiceSelector) and selector.engine == "clone":
        warm_up_clone = selector.clone.start_warm_up()  # in the background too

    loop = asyncio.get_running_loop()
    unregister = register_hotkey(settings.hotkey, assistant.trigger, loop)
    unregister_stop = register_hotkey(settings.stop_hotkey, assistant.stop_everything, loop)

    unregister_notes = None
    if settings.notes_enabled and settings.notes_hotkey != settings.hotkey:
        unregister_notes = register_hotkey(settings.notes_hotkey, assistant.toggle_notes, asyncio.get_running_loop())

    fullscreen = settings.fullscreen and not args.windowed
    if settings.open_browser and not args.no_browser:
        # "Close all screens" closes every window, the face too; waking up runs the startup sequence again.
        # True when they have exited, so a face move opens the face again without the fixed pause (#1964)
        assistant.close_windows = lambda: close_windows_and_wait(True)
        assistant.open_windows = lambda wait_sand=None: open_face_on_screens(
            settings, assistant.screens, fullscreen, fps=args.debug, wait_sand=wait_sand)
    if settings.open_browser and not args.no_browser and assistant.screens.all:
        # Every start plays the whole sequence, so ARVEX's old windows (the face too) close first.
        log.info("Closing ARVEX's old windows before the startup sequence...")
        await asyncio.to_thread(close_screen_windows, True)
        await asyncio.sleep(OLD_WINDOWS_CLOSE_SECONDS)  # lets the browser release its profile
        open_face_on_screens(settings, assistant.screens, fullscreen, fps=args.debug)
    elif settings.open_browser and not args.no_browser:
        if not hub.has_clients:
            log.info("Checking for a face page that's already open...")
        if await face_reconnected(hub, started):
            log.info("The face is already open, so ARVEX won't open another one.")
        else:
            open_face_on_screens(settings, assistant.screens, fullscreen, fps=args.debug)
    face_wait = await start_face_wait(assistant)  # no face here yet: wait for the other laptop's ARVEX (#1996)

    ways = []
    if assistant.wake is not None:
        ways.append(f'say "{settings.wake_word.upper()}"')
    if unregister is not None:
        ways.append(f"press {settings.hotkey}")
    ways.append("click the face or press Space")
    log.info("ARVEX is ready: %s.", ", ".join(ways))

    face_watch = asyncio.create_task(close_screens_when_face_closes(hub, assistant.screens))
    try:
        await assistant.run()
    finally:
        glitches.stop()  # first, so the face closing on quit never counts as a glitch
        face_watch.cancel()
        if face_wait is not None:
            face_wait.cancel()
        if assistant.jobs is not None:
            await assistant.jobs.close()
        for skill in assistant.skills:
            try:
                await skill.close()
            except Exception:  # one skill failing to stop never blocks the rest of shutdown
                log.warning("Skill %s did not close cleanly", skill.name, exc_info=True)
        if warm_up is not None:
            warm_up.cancel()
        await notifier.close()
        if warm_up_clone is not None:
            warm_up_clone.cancel()
        if unregister:
            unregister()
        if unregister_stop:
            unregister_stop()
        if unregister_notes:
            unregister_notes()
        assistant.screens.close()
        if assistant.mic is not None:
            assistant.mic.stop()
        if echo_reference is not None:
            echo_reference.stop()
        if workbrain.current() is not None:
            await workbrain.current().close()
        await assistant.brain.close()  # notes the open chat; must come before the database closes
        if assistant.brain.memory is not None:
            assistant.brain.memory.close()
        await runner.cleanup()


def run_voice_command(settings: Settings, args: argparse.Namespace) -> int:
    """--enroll-voice and --delete-voice: offline, no server. Prints plain messages, never the voice data."""
    try:
        if args.delete_voice:
            deleted = delete_voice(settings.voice_dir, args.profile)
            print("Voiceprint deleted, including the stored recording." if deleted
                  else "No voiceprint is enrolled. Nothing to delete.")
            return 0
        result = enrol_voice(Path(args.enroll_voice), settings.voice_dir, EcapaVerifier(settings.voice_dir / "model"),
                             args.profile)
    except VoiceIdError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print("Voiceprint replaced." if result.replaced else "Voiceprint saved.")
    return 0
