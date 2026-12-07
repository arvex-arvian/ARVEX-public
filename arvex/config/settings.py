"""The Settings dataclass: every setting ARVEX reads, its default, and the checks that refuse a bad value."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..opening import OPENING_CHOICES
from ..screens import SCREEN_MODES
from ..tts import SINHALA_VOICE
from ..voices import DEFAULT_PRESET, PRESETS, preset_named
from . import from_env as _from_env
from .choices import EFFORTS, FACE_DESIGNS, FACE_LAYOUTS, LOOPBACK_HOSTS, NOTES_KEEP_DAYS, TTS_ENGINES, TTS_MODES
from .paths import DEFAULT_DB_PATH, DEFAULT_SCREENSHOT_DIR, DEFAULT_VOICE_DIR, PROJECT_ROOT


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str = field(repr=False)
    model: str
    effort: str
    max_history_turns: int
    user_name: str
    max_tool_calls: int
    tool_filler_delay: float
    city: str
    web_search: bool
    web_search_max_uses: int

    voice: str
    voice_rate: str
    voice_pitch: str
    tts: str
    local_voice: str
    local_voice_dir: Path

    wake_word: str
    wake_enabled: bool
    desktop_toasts: bool
    hotkey: str
    stop_hotkey: str
    follow_up_seconds: float

    whisper_model: str
    whisper_threads: int
    whisper_device: str
    whisper_compute_type: str
    mic_device: str | None
    vad_threshold: float
    silence_seconds: float
    max_utterance_seconds: float

    host: str
    port: int
    open_browser: bool
    fullscreen: bool
    face: str
    tools_enabled: str | None = None  # ARVEX_TOOLS_ENABLED: None = all, a comma list, or "" = none
    permissions_file: Path | None = None
    db_path: Path = DEFAULT_DB_PATH
    voice_dir: Path = DEFAULT_VOICE_DIR
    voice_lock: str = "off"  # ARVEX_VOICE_LOCK: off, actions (tools need Dilshan's voice) or all (every tool does)
    guest_mode: bool = True  # ARVEX_GUEST_MODE: a voice lock no_match gets simple guest answers, nothing personal
    voice_lock_threshold: float = 0.55 # ARVEX_VOICE_LOCK_THRESHOLD: cosine score that counts as his voice
    memory_enabled: bool = True
    memory_budget_chars: int = 600
    notes_enabled: bool = True
    notes_max_minutes: float = 60.0
    notes_hotkey: str = "ctrl+alt+n"
    notes_source: str = "both"  # what meeting notes listen to: mic, pc (the PC's sound) or both
    notes_loopback_device: str | None = None  # output device whose sound is captured (None = default output)
    notes_model: str = "base.en"  # Whisper model for meeting notes; the same as whisper_model shares that one
    notes_local_only: bool = False  # meeting summaries never go to Claude: a rough keyword list instead
    notes_keep_audio: bool = False  # debug: keep meeting audio under data/meetings/<meeting>/
    notes_keep_days: int = NOTES_KEEP_DAYS  # 0 keeps notes; N deletes older ones when ARVEX starts (#360)
    summaries_enabled: bool = True
    summary_budget_chars: int = 500
    summary_idle_minutes: float = 30.0
    summary_model: str = "claude-haiku-5-5"
    max_jobs_per_day: int = 10  # work jobs on the Max plan a day (#964); 0 never uses Max
    max_minutes_per_day: int = 60
    tts_engine: str = "edge"
    sinhala_voice: str | None = SINHALA_VOICE  # ARVEX_SINHALA_VOICE: Edge voice for Sinhala sentences; None = off
    voice_data_dir: Path = DEFAULT_VOICE_DIR
    clone_model_dir: Path = PROJECT_ROOT / "models" / "openvoice"
    clone_base_voice: str = "bm_lewis"  # the Kokoro voice OpenVoice turns into Dilshan's
    save_screenshots: bool = False
    screenshot_dir: Path = DEFAULT_SCREENSHOT_DIR
    opening_sound: str = "abyss"
    screens: str = "all"
    face_screen: str = "2"
    face_layout: str = "desk"
    screen_order: str = ""
    screen_numbers: str = ""
    monitor_names: str = ""  # ARVEX_MONITOR_NAMES, nicknames such as "1:left,2:top,3:main,4:side" (#235)
    tv_screen: str = ""  # ARVEX_TV_SCREEN: the TV's screen number for alerts (#84); "" = no TV
    barge_in: bool = True
    echo_cancel: bool = True  # take the PC's own sound out of the mic, using what the speakers play (#526)
    echo_window_seconds: float = 1.5  # ARVEX hears itself while it talks and this long after; 0 = no own-voice filter
    self_voice_threshold: float = 0.6  # cosine score against ARVEX's own voiceprint that counts as its own voice
    listen_to: str = ""  # ARVEX_LISTEN_TO: enrolled | anyone; "" = enrolled once a dilshan voiceprint exists (#253)
    voice_match_threshold: float = 0.40  # cosine score a voice needs to count as an enrolled one
    voice_match_threshold_media: float = 0.55  # the same while the PC is playing sound (stricter)
    console_screen: str = "4"  # ARVEX_CONSOLE_SCREEN: where "open console" puts it; a screen number, or "off"
    console_at_start: bool = False  # ARVEX_CONSOLE_AT_START: put the console there at launch too
    voice_preset: str = DEFAULT_PRESET  # "" = the plain ARVEX_LOCAL_VOICE
    whisper_beam_size: int = 5

    quiet_hours: str = ""
    presence_minutes: float = 5.0
    telegram_bot_token: str = field(default="", repr=False)
    telegram_chat_id: str = field(default="", repr=False)
    ntfy_topic: str = field(default="", repr=False)
    ntfy_url: str = ""
    ntfy_token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> Settings:
        return _from_env.build(cls, env_file)

    def __post_init__(self) -> None:
        # The face server must never be reachable from the network (see CLAUDE.md).
        if self.host not in LOOPBACK_HOSTS:
            raise ValueError(f"ARVEX_HOST must be 127.0.0.1, localhost or ::1, got {self.host!r}")
        if not 1 <= self.port <= 65535:
            raise ValueError(f"ARVEX_PORT must be between 1 and 65535, got {self.port}")
        if self.effort not in EFFORTS:
            raise ValueError(f"ARVEX_EFFORT must be one of low, medium, high, xhigh, max, got {self.effort!r}")
        if self.tts not in TTS_MODES:
            raise ValueError(f"ARVEX_TTS must be auto, edge or local, got {self.tts!r}")
        if self.tts_engine not in TTS_ENGINES:
            raise ValueError(f"ARVEX_TTS_ENGINE must be edge or clone, got {self.tts_engine!r}")
        if not re.fullmatch(r"[a-z]{2}_[a-z]+", self.clone_base_voice):
            raise ValueError(f"ARVEX_CLONE_BASE_VOICE must be a Kokoro voice like bm_lewis, got "
                             f"{self.clone_base_voice!r}")
        if self.face not in FACE_DESIGNS:
            raise ValueError(f"ARVEX_FACE must be one of {', '.join(FACE_DESIGNS)}, got {self.face!r}")
        if self.face_layout not in FACE_LAYOUTS:
            raise ValueError(f"ARVEX_FACE_LAYOUT must be one of {', '.join(FACE_LAYOUTS)}, got {self.face_layout!r}")
        if self.voice_preset and preset_named(self.voice_preset) is None:
            raise ValueError(f"ARVEX_VOICE_PRESET must be one of {', '.join(p.key for p in PRESETS)} or none, "
                             f"got {self.voice_preset!r}")
        if self.opening_sound not in OPENING_CHOICES:
            raise ValueError(f"ARVEX_OPENING_SOUND must be one of {', '.join(OPENING_CHOICES)}, "
                             f"got {self.opening_sound!r}")
        if self.screens not in SCREEN_MODES:
            raise ValueError(f"ARVEX_SCREENS must be all or single, got {self.screens!r}")
        if not (self.face_screen.isdecimal() or self.face_screen == "main"):
            raise ValueError(f"ARVEX_FACE_SCREEN must be a screen number or main, got {self.face_screen!r}")
        if self.tv_screen and not (self.tv_screen.isdecimal() and 1 <= int(self.tv_screen) <= 9):
            raise ValueError(f"ARVEX_TV_SCREEN must be a screen number from 1 to 9 or blank, got {self.tv_screen!r}")
        if not (self.console_screen.isdecimal() or self.console_screen == "off"):
            raise ValueError(f"ARVEX_CONSOLE_SCREEN must be a screen number or off, got {self.console_screen!r}")
        if self.max_history_turns < 1:
            raise ValueError("ARVEX_MAX_HISTORY_TURNS must be at least 1")
        for name, value in (
            ("ARVEX_FOLLOW_UP_SECONDS", self.follow_up_seconds),
            ("ARVEX_SILENCE_SECONDS", self.silence_seconds),
            ("ARVEX_VAD_THRESHOLD", self.vad_threshold),
        ):
            if value < 0:
                raise ValueError(f"{name} can't be negative")
        if not 1 <= self.notes_max_minutes <= 480:
            raise ValueError("ARVEX_NOTES_MAX_MINUTES must be between 1 and 480")
        if self.presence_minutes < 0:
            raise ValueError("ARVEX_PRESENCE_MINUTES can't be negative")
        if not 1 <= self.max_utterance_seconds <= 120:
            raise ValueError("ARVEX_MAX_UTTERANCE_SECONDS must be between 1 and 120")

    @property
    def ui_url(self) -> str:
        return f"http://{self.host}:{self.port}/"
