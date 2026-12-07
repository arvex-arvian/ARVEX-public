"""Settings.from_env's builder: each setting read from its environment variable, with its default and bounds."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from ..tts import SINHALA_VOICE
from ..voices import DEFAULT_PRESET
from .choices import (
    _preset,
    _sinhala_voice,
    listen_to_from_env,
    notes_keep_days_from_env,
    notes_source_from_env,
    parse_voice_lock,
)
from .env import _env_bool, _env_float, _env_int, _env_str

if TYPE_CHECKING:
    from .settings import Settings


def build(cls: type[Settings], env_file: Path | None) -> Settings:
    # Read through the package at call time, so tests that patch config.PROJECT_ROOT (or load_env_file) still work.
    from .. import config

    root = config.PROJECT_ROOT
    config.load_env_file(env_file or root / ".env")
    mic = _env_str("ARVEX_MIC_DEVICE", "")
    return cls(
        anthropic_api_key=_env_str("ANTHROPIC_API_KEY", ""),
        model=_env_str("ARVEX_MODEL", "claude-sonnet-5-5"),
        effort=_env_str("ARVEX_EFFORT", "low"),
        max_history_turns=_env_int("ARVEX_MAX_HISTORY_TURNS", 40),
        user_name=_env_str("ARVEX_USER_NAME", "Dilshan"),
        max_tool_calls=max(0, min(_env_int("ARVEX_MAX_TOOL_CALLS", 8), 20)),
        tool_filler_delay=_env_float("ARVEX_TOOL_FILLER_DELAY", 0.5),
        city=_env_str("ARVEX_CITY", ""),
        web_search=_env_bool("ARVEX_WEB_SEARCH", True),
        web_search_max_uses=max(1, min(_env_int("ARVEX_WEB_SEARCH_MAX_USES", 3), 10)),
        voice=_env_str("ARVEX_VOICE", "en-GB-RyanNeural"),
        voice_rate=_env_str("ARVEX_VOICE_RATE", "+0%"),
        voice_pitch=_env_str("ARVEX_VOICE_PITCH", "-2Hz"),
        tts=_env_str("ARVEX_TTS", "local").lower(),
        local_voice=_env_str("ARVEX_LOCAL_VOICE", "bm_george"),
        voice_preset=_preset(_env_str("ARVEX_VOICE_PRESET", DEFAULT_PRESET)),
        local_voice_dir=root / _env_str("ARVEX_LOCAL_VOICE_DIR", "models/kokoro"),  # relative to ARVEX
        wake_word=_env_str("ARVEX_WAKE_WORD", "arvex"),
        wake_enabled=_env_bool("ARVEX_WAKE_ENABLED", True),
        desktop_toasts=_env_bool("ARVEX_DESKTOP_TOASTS", True),
        hotkey=_env_str("ARVEX_HOTKEY", "ctrl+alt+a"),
        stop_hotkey=_env_str("ARVEX_STOP_HOTKEY", "ctrl+alt+esc"),
        follow_up_seconds=_env_float("ARVEX_FOLLOW_UP_SECONDS", 6.0),
        whisper_model=_env_str("ARVEX_WHISPER_MODEL", "small.en"),
        whisper_threads=max(0, _env_int("ARVEX_WHISPER_THREADS", min(8, os.cpu_count() or 4))),
        whisper_beam_size=max(1, min(_env_int("ARVEX_WHISPER_BEAM_SIZE", 5), 10)),
        whisper_device=_env_str("ARVEX_WHISPER_DEVICE", "auto"),
        whisper_compute_type=_env_str("ARVEX_WHISPER_COMPUTE_TYPE", "int8"),
        mic_device=mic or None,
        vad_threshold=_env_float("ARVEX_VAD_THRESHOLD", 2.5),
        silence_seconds=_env_float("ARVEX_SILENCE_SECONDS", 0.6),
        max_utterance_seconds=_env_float("ARVEX_MAX_UTTERANCE_SECONDS", 15.0),
        host=_env_str("ARVEX_HOST", "127.0.0.1"),
        port=_env_int("ARVEX_PORT", 8765),
        open_browser=_env_bool("ARVEX_OPEN_BROWSER", True),
        fullscreen=_env_bool("ARVEX_FULLSCREEN", True),
        face=_env_str("ARVEX_FACE", "contour").lower(),
        quiet_hours=_env_str("ARVEX_QUIET_HOURS", ""),
        presence_minutes=_env_float("ARVEX_PRESENCE_MINUTES", 5.0),
        telegram_bot_token=_env_str("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=_env_str("TELEGRAM_CHAT_ID", ""),
        ntfy_topic=_env_str("ARVEX_NTFY_TOPIC", ""),
        ntfy_url=_env_str("ARVEX_NTFY_URL", ""),
        ntfy_token=_env_str("ARVEX_NTFY_TOKEN", ""),
        tools_enabled=os.environ.get("ARVEX_TOOLS_ENABLED"),
        permissions_file=root / _env_str("ARVEX_PERMISSIONS_FILE", "permissions.toml"),
        db_path=Path(_env_str("ARVEX_DB_PATH", str(config.DEFAULT_DB_PATH))).expanduser(),
        voice_dir=Path(_env_str("ARVEX_VOICE_DIR", str(config.DEFAULT_VOICE_DIR))).expanduser(),
        voice_lock=parse_voice_lock(_env_str("ARVEX_VOICE_LOCK", "off")),
        guest_mode=_env_bool("ARVEX_GUEST_MODE", True),
        voice_lock_threshold=min(1.0, max(-1.0, _env_float("ARVEX_VOICE_LOCK_THRESHOLD", 0.55))),
        memory_enabled=_env_bool("ARVEX_MEMORY_ENABLED", True),
        memory_budget_chars=max(0, min(_env_int("ARVEX_MEMORY_BUDGET_CHARS", 600), 2000)),
        notes_enabled=_env_bool("ARVEX_NOTES", True),
        notes_max_minutes=_env_float("ARVEX_NOTES_MAX_MINUTES", 60.0),
        notes_hotkey=_env_str("ARVEX_NOTES_HOTKEY", "ctrl+alt+n"),
        notes_source=notes_source_from_env(),
        notes_loopback_device=_env_str("ARVEX_NOTES_LOOPBACK_DEVICE", "") or None,
        notes_model=_env_str("ARVEX_NOTES_MODEL", "base.en"),
        notes_local_only=_env_bool("ARVEX_NOTES_LOCAL_ONLY", False),
        notes_keep_audio=_env_bool("ARVEX_NOTES_KEEP_AUDIO", False),
        notes_keep_days=notes_keep_days_from_env(),
        summaries_enabled=_env_bool("ARVEX_SUMMARIES_ENABLED", True),
        summary_budget_chars=max(0, min(_env_int("ARVEX_SUMMARY_BUDGET_CHARS", 500), 2000)),
        summary_idle_minutes=max(1.0, min(_env_float("ARVEX_SUMMARY_IDLE_MINUTES", 30.0), 1440.0)),
        summary_model=_env_str("ARVEX_SUMMARY_MODEL", "claude-haiku-5-5"),
        max_jobs_per_day=max(0, _env_int("ARVEX_MAX_JOBS_PER_DAY", 10)),
        max_minutes_per_day=max(0, _env_int("ARVEX_MAX_MINUTES_PER_DAY", 60)),
        tts_engine=_env_str("ARVEX_TTS_ENGINE", "edge").lower(),
        sinhala_voice=_sinhala_voice(_env_str("ARVEX_SINHALA_VOICE", SINHALA_VOICE)),
        voice_data_dir=root / _env_str("ARVEX_VOICE_DATA_DIR", "data/voice"),
        clone_model_dir=root / _env_str("ARVEX_CLONE_MODEL_DIR", "models/openvoice"),
        clone_base_voice=_env_str("ARVEX_CLONE_BASE_VOICE", "bm_lewis"),
        save_screenshots=_env_bool("ARVEX_SAVE_SCREENSHOTS", False),
        screenshot_dir=root / _env_str("ARVEX_SCREENSHOT_DIR", "screenshots"),
        opening_sound=_env_str("ARVEX_OPENING_SOUND", "abyss").lower(),
        screens=_env_str("ARVEX_SCREENS", "all").lower(),
        face_screen=_env_str("ARVEX_FACE_SCREEN", "2").lower(),
        face_layout=_env_str("ARVEX_FACE_LAYOUT", "desk").lower(),
        screen_order=_env_str("ARVEX_SCREEN_ORDER", ""),
        screen_numbers=_env_str("ARVEX_SCREEN_NUMBERS", ""),
        monitor_names=_env_str("ARVEX_MONITOR_NAMES", ""),
        tv_screen=_env_str("ARVEX_TV_SCREEN", ""),
        barge_in=_env_bool("ARVEX_BARGE_IN", True),
        echo_cancel=_env_bool("ARVEX_ECHO_CANCEL", True),
        echo_window_seconds=max(0.0, _env_float("ARVEX_ECHO_WINDOW_SECONDS", 1.5)),
        self_voice_threshold=min(1.0, max(0.1, _env_float("ARVEX_SELF_VOICE_THRESHOLD", 0.6))),
        listen_to=listen_to_from_env(),
        voice_match_threshold=min(1.0, max(0.0, _env_float("ARVEX_VOICE_MATCH_THRESHOLD", 0.40))),
        voice_match_threshold_media=min(1.0, max(0.0, _env_float("ARVEX_VOICE_MATCH_THRESHOLD_MEDIA", 0.55))),
        console_screen=_env_str("ARVEX_CONSOLE_SCREEN", "4").lower(),
        console_at_start=_env_bool("ARVEX_CONSOLE_AT_START", False),
    )
