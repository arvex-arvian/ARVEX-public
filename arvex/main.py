"""Command-line entry point: `python -m arvex`.

This file stays thin. New start-up code goes in `arvex/startup/` (see docs/engineering-handbook.md); the names
that used to live here are re-exported below so older imports keep working.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from . import __version__, main_reexports
from .audio import list_input_devices
from .config import Settings
from .console import log_file, move_to_screen, print_banner, setup_logging
from .lifeline import CRASHED, QUIT, mark_exit, watch_exit
from .main_reexports import *  # noqa: F403  the old public names (#1631), kept in their own module (#1733)
from .monitors import describe, list_monitors, parse_names, renumber
from .providers import backup_from_env
from .screens import parse_order
from .startup.args import parse_args
from .startup.checks import raise_priority, run_checks
from .startup.errors import StartupError
from .startup.serving import run_voice_command, serve, serve_demo
from .tts import download_local_voice
from .voiceclone import SAVED_FILE, CloneSynthesizer, VoiceSelector
from .voiceclone_openvoice import CLONE_BASE_SECONDS, CLONE_TIMEOUT, SECONDS_PER_CHAR, OpenVoiceEngine
from .voiceclone_openvoice import PACKAGE as CLONE_PACKAGE
from .watch.incidents import note_last_run

log = logging.getLogger("arvex")

# The old public names this module keeps re-exporting (tests/test_startup_split.py checks the list): most live in
# main_reexports.py; the voice clone ones stay here, since only main and the assistant may import the clone.
__all__ = [
    *main_reexports.__all__, "CLONE_BASE_SECONDS", "CLONE_PACKAGE", "CLONE_TIMEOUT", "CloneSynthesizer",
    "OpenVoiceEngine", "SAVED_FILE", "SECONDS_PER_CHAR", "VoiceSelector", "log", "main",
]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["vault"]:
        try:
            settings = Settings.from_env()
        except ValueError as exc:
            print(f"Bad setting: {exc}. Fix it in .env (see docs/CONFIGURATION.md).")
            return 1
        from .vault.cli import main as vault_main

        return vault_main(argv[1:], settings)
    args = parse_args(argv)
    setup_logging(args.debug)
    for noisy in ("aiohttp.access", "faster_whisper", "httpx", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        log.error("Bad setting: %s. Fix it in .env (see docs/CONFIGURATION.md).", exc)
        return 1

    if args.enroll_voice or args.delete_voice:
        return run_voice_command(settings, args)
    if args.list_mics:
        try:
            mics = list_input_devices()
        except Exception as exc:  # no sounddevice or PortAudio
            log.error("Couldn't list microphones (%s). Run scripts\\setup.bat again.", exc)
            return 1
        for name in mics:
            print(name)
        return 0
    if args.list_monitors:
        monitors = renumber(list_monitors(), parse_order(settings.screen_numbers))
        print(describe(monitors, parse_names(settings.monitor_names, monitors)))
        return 0
    if args.download_voice:
        try:
            download_local_voice(settings.local_voice_dir)
        except OSError as exc:
            log.error("The download failed (%s). Check your internet connection and run the same command again. "
                      "Files that already downloaded are kept.", exc)
            return 1
        return 0
    if args.hardware:
        from .config import PROJECT_ROOT
        from .hardware import fit, read_hardware

        print("\n".join(fit(read_hardware(PROJECT_ROOT)).lines))
        return 0
    if args.check:
        return asyncio.run(run_checks(settings))
    if not args.demo and not settings.anthropic_api_key:
        if backup_from_env() is None:
            log.error("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key, set a backup "
                      "brain (ARVEX_BACKUP_BRAIN_URL), or run scripts\\demo.bat to see the face without one.")
            return 1
        log.warning("No ANTHROPIC_API_KEY: the backup brain answers, without tools (#218).")

    if settings.console_at_start:  # otherwise the console moves only when asked ("Arvex, open console")
        move_to_screen(renumber(list_monitors(), parse_order(settings.screen_numbers)), settings.console_screen)
    print_banner(__version__)
    note_last_run(log_file().with_name("crash.log"))  # before watch_exit overwrites how the last run ended
    watch_exit(log_file().with_name("crash.log"))
    raise_priority()
    try:
        asyncio.run(serve_demo(settings, args) if args.demo else serve(settings, args))
    except KeyboardInterrupt:
        print("\nARVEX signing off.")
    except StartupError as exc:
        mark_exit(QUIT, startup_error=True)  # a setting or port problem: restarting can't fix it
        log.error("%s", exc)
        return 1
    except Exception:
        mark_exit(CRASHED)  # the one ending the starter may restart after (#979)
        raise
    mark_exit(QUIT)  # a normal end ("shut down") or Ctrl+C
    return 0


if __name__ == "__main__":
    sys.exit(main())
