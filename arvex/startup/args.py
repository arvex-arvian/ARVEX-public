"""Command-line arguments. A new flag goes here."""

from __future__ import annotations

import argparse

from .. import __version__
from ..voiceid import PROFILE


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="arvex", description="ARVEX voice assistant")
    parser.add_argument("--no-mic", action="store_true", help="don't use the microphone (type in the UI instead)")
    parser.add_argument("--no-wake", action="store_true", help="disable the wake word; use the hotkey or click")
    parser.add_argument("--no-browser", action="store_true", help="don't open the face automatically")
    parser.add_argument("--windowed", action="store_true", help="open the face in a window, not full screen")
    parser.add_argument("--list-mics", action="store_true", help="list microphones and exit")
    parser.add_argument("--list-monitors", action="store_true", help="list the screens and their numbers, then exit")
    parser.add_argument("--hardware", action="store_true", help="show what local brain this PC can run, then exit")
    parser.add_argument("--check", action="store_true", help="test the API key, voice and microphone, then exit")
    parser.add_argument("--download-voice", action="store_true",
                        help="download the backup voice that works without internet, then exit")
    voice = parser.add_mutually_exclusive_group()
    voice.add_argument("--enroll-voice", metavar="WAV", help="save your voiceprint from a WAV recording, then exit")
    voice.add_argument("--delete-voice", action="store_true",
                       help="delete your voiceprint and its stored recording, then exit")
    parser.add_argument("--profile", default=PROFILE, metavar="NAME",
                        help="with --enroll-voice or --delete-voice: whose voiceprint (a family member's name, #254)")
    parser.add_argument("--demo", action="store_true",
                        help="show the face cycling its states; no API key, microphone or Claude needed")
    parser.add_argument("--debug", action="store_true", help="verbose logging")
    parser.add_argument("--version", action="version", version=f"ARVEX {__version__}")
    return parser.parse_args(argv)
