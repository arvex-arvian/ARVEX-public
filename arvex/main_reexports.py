"""The old public names `arvex.main` keeps re-exporting (#1631), moved out of main.py so it stays small (#1733).

`arvex.main` star-imports this module. Nothing here is used by the code in this file: tests and scripts import or
patch these names on `arvex.main` (tests/test_startup_split.py checks the list). The voice clone names stay
imported in main.py itself, because only main and the assistant may import the clone
(tests/test_voiceclone.py).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import logging
import sys
import time
from pathlib import Path

from aiohttp import web

from . import glitches, workbrain
from .actionlog import ActionLog
from .assistant import Assistant, NotesRunnerFactory
from .audio import Microphone, SegmenterConfig, check_mic, list_input_devices, silent_mic_advice
from .brain import Brain, create_client
from .config import Settings
from .console import ConsoleControl, log_file, move_to_screen, print_banner, setup_logging
from .echo import EchoCanceller, PcSoundReference, ReferenceBuffer
from .hotkey import register_hotkey
from .hub import UIHub
from .jobs import JobManager
from .launcher import close_screen_windows, hide_screens_from_taskbar, open_face, open_screen_window
from .lifeline import CRASHED, QUIT, mark_exit, watch_exit
from .lists import ListBook
from .media import NoMedia, make_probe
from .memory import MemoryStore
from .monitors import describe, list_monitors, parse_names, renumber, window_spot
from .notes.capture import AudioKeeper, build_capture
from .notes.runner import NotesRunner
from .notify import build_notifier
from .opening import SAVED_FILE as OPENING_SAVED_FILE
from .opening import OpeningSound
from .ownvoice import OwnVoiceConfig, OwnVoiceFilter
from .pause import ToolPause
from .providers import backup_from_env
from .router import enabled as local_first_enabled
from .screens import SAVED_FILE as SCREENS_SAVED_FILE
from .screens import Screens, load_saved_face, parse_order, plan_screens
from .selfstate import SelfState
from .server import WEB_DIR, create_app
from .skills import SkillContext, load_skills
from .sources import switches
from .speakergate import ANYONE, ENROLLED, GateConfig, SpeakerGate
from .spendcap import SpendCap
from .startup.args import parse_args
from .startup.checks import (
    ABOVE_NORMAL_PRIORITY,
    SPEECH_FAILED_HINT,
    SPEECH_RETRY_DELAYS,
    WARM_UP_TIMEOUT,
    check_sinhala_voice,
    load_speech_model,
    raise_priority,
    run_checks,
    warn_if_mic_silent,
)
from .startup.errors import StartupError
from .startup.faces import (
    FACE_RECONNECT_SECONDS,
    OLD_WINDOWS_CLOSE_SECONDS,
    build_screens,
    close_screens_when_face_closes,
    face_reconnected,
    open_face_on_screens,
)
from .startup.serving import run_voice_command, serve, serve_demo
from .startup.speaker import VOICE_LOCK_THREADS, build_own_voice, build_speaker_gate, build_verifier
from .startup.voice import (
    DOWNLOAD_VOICE_HINT,
    build_sinhala_voice,
    build_stock_synthesizer,
    build_synthesizer,
    local_voice_of,
    outbound_synthesizer,
    warm_up_local_voice,
)
from .startup.wiring import (
    NOTES_CPU_THREADS,
    build_assistant,
    build_lists_tool,
    build_memory,
    build_notes_runner_factory,
    build_transcriber,
    feed_redactor,
    start_echo_cancelling,
)
from .store import Store, StoreError
from .stt import WhisperTranscriber, load_fixups, load_vocabulary
from .summaries import Summariser, SummaryStore
from .tools import ToolRegistry, WeatherTool
from .tools.about import AboutArvexTool
from .tools.controls import ControlLink, control_tools
from .tools.lists import ListsTool
from .tools.memory import memory_tools
from .tools.policy import ToolPolicy, load_overrides, parse_enabled
from .tools.screenshot import MssCapture, ScreenshotPrefs, ScreenshotTool, foreground_rect
from .tts import (
    SINHALA_VOICE_DOWN,
    SINHALA_VOICE_OFF,
    EdgeSynthesizer,
    FallbackSynthesizer,
    KokoroSynthesizer,
    SinhalaVoice,
    download_local_voice,
)
from .tvboard import board_of
from .usage import FREE
from .usage import ledger as usage_ledger
from .vault.redact import RedactingTranscriber
from .voiceid import EMBEDDING_FILE, PROFILE, EcapaVerifier, VoiceIdError, VoiceLockVerifier, delete_voice, enrol_voice
from .voices import preset_named
from .wake import WakeWordMatcher

# Every old public name of `arvex.main` but `log`, `main` and the voice clone names, which main.py adds itself.
__all__ = [
    "ABOVE_NORMAL_PRIORITY", "ANYONE", "AboutArvexTool", "ActionLog", "AudioKeeper", "Assistant", "Brain",
    "CRASHED", "ConsoleControl",
    "ControlLink", "DOWNLOAD_VOICE_HINT", "EMBEDDING_FILE", "ENROLLED", "EchoCanceller", "EcapaVerifier",
    "EdgeSynthesizer", "FACE_RECONNECT_SECONDS", "FREE", "FallbackSynthesizer", "GateConfig", "JobManager",
    "KokoroSynthesizer", "ListBook", "ListsTool", "MemoryStore", "Microphone", "MssCapture", "NOTES_CPU_THREADS",
    "NoMedia", "NotesRunner", "NotesRunnerFactory", "OLD_WINDOWS_CLOSE_SECONDS", "OPENING_SAVED_FILE",
    "OpeningSound", "OwnVoiceConfig", "OwnVoiceFilter", "PROFILE", "Path", "PcSoundReference",
    "QUIT", "RedactingTranscriber", "ReferenceBuffer", "SCREENS_SAVED_FILE",
    "SINHALA_VOICE_DOWN", "SINHALA_VOICE_OFF", "SPEECH_FAILED_HINT", "SPEECH_RETRY_DELAYS", "ScreenshotPrefs",
    "ScreenshotTool", "SegmenterConfig", "Screens", "SelfState", "Settings", "SinhalaVoice", "SkillContext",
    "SpeakerGate", "SpendCap", "StartupError", "Store", "StoreError", "Summariser", "SummaryStore", "ToolPause",
    "ToolPolicy", "ToolRegistry", "UIHub", "VOICE_LOCK_THREADS", "VoiceIdError", "VoiceLockVerifier",
    "WARM_UP_TIMEOUT", "WEB_DIR", "WakeWordMatcher", "WeatherTool", "WhisperTranscriber",
    "argparse", "asyncio", "backup_from_env", "board_of", "build_assistant", "build_capture", "build_lists_tool",
    "build_memory", "build_notes_runner_factory", "build_notifier", "build_own_voice", "build_screens",
    "build_sinhala_voice", "build_speaker_gate", "build_stock_synthesizer", "build_synthesizer",
    "build_transcriber", "build_verifier", "check_mic", "check_sinhala_voice", "close_screen_windows",
    "close_screens_when_face_closes", "control_tools", "create_app", "create_client", "delete_voice", "describe",
    "download_local_voice", "enrol_voice", "face_reconnected", "feed_redactor", "foreground_rect", "glitches",
    "hide_screens_from_taskbar", "importlib", "list_input_devices", "list_monitors", "load_fixups",
    "load_overrides", "load_saved_face", "load_skills", "load_speech_model", "load_vocabulary",
    "local_first_enabled", "local_voice_of", "log_file", "logging", "make_probe", "mark_exit",
    "memory_tools", "move_to_screen", "open_face", "open_face_on_screens", "open_screen_window",
    "outbound_synthesizer", "parse_args", "parse_enabled", "parse_names", "parse_order", "plan_screens",
    "preset_named", "print_banner", "raise_priority", "register_hotkey", "renumber", "run_checks",
    "run_voice_command", "serve", "serve_demo", "setup_logging", "silent_mic_advice", "start_echo_cancelling",
    "switches", "sys", "time", "usage_ledger", "warm_up_local_voice", "warn_if_mic_silent", "watch_exit", "web",
    "window_spot", "workbrain",
]
