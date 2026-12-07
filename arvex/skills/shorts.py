"""YouTube Short script writer (#842): "write a Short about X", "make it shorter", "read me the script",
and its voiceover (#843): "make the voiceover" speaks the latest script into `voice.wav` and `words.json`, in
ARVEX's own Kokoro voice (never the clone), or the stock Edge voice when that fails. Since #1054 the default is one
Edge take of the whole script first; "use your own voice for Shorts" (`short_slots.py`) brings back the own voice.
Channel Shorts (#1042): "make a Byte Short about X" files the script under that channel with its template;
"which channels do you run?" and "when does Nova post?" are answered from `arvex/youtube/channels.py` with no call
to Claude.

One-off Claude call (no chat history, no tools, no web). The reply is JSON, rendered to markdown and saved under
`data/youtube/shorts/<date>-<slug>/`. Facts without a real-looking URL are flagged, never invented or cut.

Style templates (#1025): "which styles do we have?", "use template T3", "write a Short about X in template T1".
The template's beats and shot length go into the prompt as data, and `script.json` records its id. With no
template everything works as before. The channel rules (our own characters, no real accounts, no money promises)
are checked on every script, with or without a template.
The code now lives in the `shorts_*` modules (methods in mixins); the names are imported back here (#1745).
"""

from __future__ import annotations

import asyncio  # noqa: F401
import json  # noqa: F401
import logging
import os  # noqa: F401
import re  # noqa: F401
import shutil  # noqa: F401
from collections.abc import AsyncIterator, Awaitable, Callable  # noqa: F401
from dataclasses import dataclass, field, replace  # noqa: F401
from datetime import date, datetime, timedelta  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any  # noqa: F401
from urllib.parse import urlparse  # noqa: F401

from ..config import PROJECT_ROOT  # noqa: F401
from ..usage import WORK  # noqa: F401
from ..usage import ledger as usage_ledger  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from ..youtube import channels, dialogue, preview, slots, storyboard, styles  # noqa: F401
from ..youtube.channels import Channel  # noqa: F401
from ..youtube.character import PROFILE, load_profile  # noqa: F401
from ..youtube.ffmpeg import Runner, run_ffmpeg  # noqa: F401
from ..youtube.policy import (  # noqa: F401
    T6_OPPONENTS,
    RuleBreak,
    content_problems,
    dialogue_problems,
    question_problems,
    said_problems,
)
from ..youtube.ranking import TEMPLATE as RANKING_TEMPLATE  # noqa: F401
from ..youtube.ranking import Ranking, parse_ranking, ranking_problems, shot_texts  # noqa: F401
from ..youtube.review import OPTION_TITLE_MAX, options_of  # noqa: F401
from ..youtube.styles import Template  # noqa: F401
from ..youtube.voiceover import (  # noqa: F401
    DEFAULT_VOICE,
    Voiceover,
    VoiceoverFailed,
    edge_voice,
    own_voice_of,
    render_voiceover,
)
from . import Question, Skill, SkillContext, env_str  # noqa: F401
from .short_slots import channels_line, posts_line  # noqa: F401
from .shorts_drafting import ShortsDraftMixin
from .shorts_matching import ShortsMatchMixin
from .shorts_parsing import (  # noqa: F401
    _from_lines,
    _options,
    clean,
    option_problems,
    parse_reply,
    problems,
    ranking_breaks,
    ranking_faults,
    reply_json,
)
from .shorts_patterns import (  # noqa: F401
    _DEFAULT_SET,
    _DIALOGUE,
    _DIALOGUE_CANCEL,
    _DIALOGUE_TAIL,
    _FILLER,
    _JARVIS,
    _MAKE,
    _NOT_A_CHANNEL,
    _NUMBER_WORDS,
    _READ,
    _SHORTER_IT,
    _SHORTER_SCRIPT,
    _STYLE_CLEAR,
    _STYLED_TOPIC,
    _STYLES,
    _TEMPLATE_OF,
    _USE,
    _VOICE,
    _WHEN_POST,
    _WHICH_CHANNELS,
    _WRITE,
)
from .shorts_prompts import (  # noqa: F401
    SHORTS_CHARACTER,
    SHORTS_DIALOGUE,
    SHORTS_FIX,
    SHORTS_RANKING,
    SHORTS_SHORTER,
    SHORTS_STYLE,
    SHORTS_SYSTEM,
    SHORTS_TONE,
    SHORTS_USER,
    Draft,
    Request,
    ScriptFailed,
    _fill,
)
from .shorts_render import _flag_line, _seconds, _write_atomic, new_folder, render_markdown, slugify  # noqa: F401
from .shorts_running import ShortsRunMixin
from .shorts_said import (  # noqa: F401
    CALL_TIMEOUT,
    DEFAULT_ASK_FOR,
    DIALOGUE_ASK_FOR,
    FOLDER_RE,
    HOOK_MAX,
    MAX_TOKENS,
    MAX_TOPIC_WORDS,
    NOTE_NO_QUESTION,
    PUSH_BUDGET,
    SAID_ACK,
    SAID_ALREADY_SHORT,
    SAID_CHANNEL_ACK,
    SAID_CHANNEL_DONE,
    SAID_DEFAULT_ASK,
    SAID_DEFAULT_FAILED,
    SAID_DEFAULT_KEPT,
    SAID_DEFAULT_SAME,
    SAID_DEFAULT_SET,
    SAID_DIALOGUE_ACK,
    SAID_DIALOGUE_DONE,
    SAID_DIALOGUE_DROPPED,
    SAID_DIALOGUE_NOT_NOVA,
    SAID_DIALOGUE_WHICH,
    SAID_DONE,
    SAID_DONE_STYLED,
    SAID_DRAFT_FAILED,
    SAID_FLAG_MANY,
    SAID_FLAG_ONE,
    SAID_HAS_STORYBOARD,
    SAID_HOOK_LONG,
    SAID_NO_CHARACTER,
    SAID_NO_FLAGS,
    SAID_NO_SCRIPT,
    SAID_NO_STYLES,
    SAID_NOT_SHORTER,
    SAID_ONE_MORE,
    SAID_OUT_OF_RANGE,
    SAID_RANKING_FAILED,
    SAID_READ_INTRO,
    SAID_READ_QUESTION,
    SAID_RULES,
    SAID_SAVE_FAILED,
    SAID_SHORTER,
    SAID_STYLE_CLEARED,
    SAID_STYLE_SET,
    SAID_STYLE_UNKNOWN,
    SAID_STYLE_WHICH,
    SAID_STYLES,
    SAID_STYLES_ONE,
    SAID_TEMPLATE_OF,
    SAID_UNKNOWN_CHANNEL,
    SAID_UNREACHABLE,
    SAID_VOICE_FAILED,
    SAID_VOICED,
    SAID_VOICED_DIALOGUE,
    SAID_VOICED_LINES_FALLBACK,
    SAID_VOICED_OWN_FALLBACK,
    SAID_VOICED_TAKE,
    SHORTER_AFTER_WINDOW,
    STYLE_PENDING_FOR,
    STYLES_LISTED,
    WORDS_MAX,
    WORDS_MIN,
)
from .shorts_saving import ShortsSaveMixin
from .shorts_script import Fact, Script, _good_url, _plain, count_words, voiced_line  # noqa: F401
from .shorts_shorter import ShortsShorterMixin
from .shorts_styles import ShortsStyleMixin
from .shorts_voicing import ShortsVoiceMixin
from .shorts_writing import ShortsWriteMixin

log = logging.getLogger(__name__)


class ShortsSkill(ShortsStyleMixin, ShortsMatchMixin, ShortsRunMixin, ShortsDraftMixin, ShortsWriteMixin,
                  ShortsVoiceMixin, ShortsShorterMixin, ShortsSaveMixin, Skill):
    name = "shorts"
    # The voiceover: up to 120 s of the own voice, then Edge for the whole script, then decoding and loudness.
    run_timeout = 300.0
