"""`ShortsStyleMixin`: the Shorts skill's set-up, two-voice dialogue asks and style templates, moved out of
`shorts.py` (#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT
from ..youtube import channels, dialogue, styles
from ..youtube.channels import Channel
from ..youtube.ffmpeg import Runner, run_ffmpeg
from ..youtube.styles import Template
from ..youtube.voiceover import DEFAULT_VOICE, edge_voice
from . import Question, SkillContext, env_str
from .shorts_patterns import _NUMBER_WORDS
from .shorts_prompts import Draft, Request
from .shorts_said import (
    SAID_DIALOGUE_ACK,
    SAID_DIALOGUE_DROPPED,
    SAID_DIALOGUE_NOT_NOVA,
    SAID_DIALOGUE_WHICH,
    SAID_NO_STYLES,
    SAID_STYLE_CLEARED,
    SAID_STYLE_SET,
    SAID_STYLE_UNKNOWN,
    SAID_STYLE_WHICH,
    SAID_STYLES,
    SAID_STYLES_ONE,
    STYLE_PENDING_FOR,
    STYLES_LISTED,
)


class ShortsStyleMixin:
    def __init__(self, root: Path | None = None, draft: Draft | None = None,
                 clock: Callable[[], datetime] = datetime.now, voices: Callable[[Any], tuple] | None = None,
                 runner: Runner = run_ffmpeg, library: Path = styles.LIBRARY,
                 private_root: Path = PROJECT_ROOT, edge_for: Callable[[str], Any] | None = None) -> None:
        self.root = root
        self.private_root = private_root  # character images: <private_root>/data/private/characters/<channel>/
        self._hinted: set[str] = set()  # channels whose missing-pictures hint was said this session
        self._draft = draft
        self._voices = voices or self._live_voices  # ctx -> (own, edge, timer); tests pass fakes
        self._runner = runner
        self.voice = DEFAULT_VOICE
        self.clock = clock
        self._last_at: datetime | None = None
        self.library = library
        self.templates: list[Template] = []  # refreshed before each styles, use or write request
        self._pending: tuple[str, datetime] | None = None  # "use template T3": (id, when); memory only
        self._dialogue_ask: tuple[str, datetime] | None = None  # "Byte or Revo, sir?": (topic, when); memory only
        self._edge_for = edge_for or edge_voice  # Edge voice id -> synthesizer; tests pass fakes
        self._default: tuple[Channel, Template, datetime] | None = None  # "make T5 Byte's default?" awaiting a yes
        self._question: Question | None = None
        self._user = "Dilshan"  # the system prompt's USER, mapped back to "USER" in speakers
        self.phone_host = ""  # ARVEX_PHONE_HOST: the "Short ready" push links to the phone app there
        self._pushes: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        if self.root is None:
            raw = env_str("ARVEX_YOUTUBE_DIR", "")
            self.root = PROJECT_ROOT / (raw or "data/youtube")
        self.voice = env_str("ARVEX_YOUTUBE_VOICE", "") or DEFAULT_VOICE
        self.phone_host = env_str("ARVEX_PHONE_HOST", "")
        self._user = getattr(ctx.settings, "user_name", None) or self._user
        self.templates = styles.load(self.library)  # once at start, so match() can know names without disk I/O
        return True

    @property
    def shorts_root(self) -> Path:
        assert self.root is not None
        return self.root / "shorts"

    # --- two-voice dialogue Shorts (#1108) ---

    async def _dialogue(self, ctx: SkillContext, request: Request) -> AsyncIterator[str]:
        """("dialogue", channel id or "", topic) writes a T6 script, or asks "Byte or Revo, sir?" and keeps the
        topic for 30 minutes; ("pick", answer) answers that question."""
        if request[0] == "pick":
            ask, answer = self._dialogue_ask, request[1]
            if ask is None or self.clock() - ask[1] > STYLE_PENDING_FOR:
                return
            if answer == "cancel":
                self._dialogue_ask = None
                yield SAID_DIALOGUE_DROPPED
                return
            topic, who = ask[0], answer
        else:
            topic, who = request[2], request[1]
        if not who:
            self._dialogue_ask = (topic, self.clock())
            yield SAID_DIALOGUE_WHICH
            return
        channel = channels.by_id(who)
        if channel is None or channel.id not in dialogue.OPPONENTS:
            yield SAID_DIALOGUE_NOT_NOVA  # the question stays open for Byte or Revo
            return
        template = next((t for t in self.templates if t.id == dialogue.TEMPLATE), None)
        if template is None:
            yield self._unknown(dialogue.TEMPLATE)
            return
        self._dialogue_ask = None
        yield SAID_DIALOGUE_ACK.format(name=channel.name, opponent=dialogue.OPPONENTS[channel.id].lower(),
                                       topic=topic)
        draft = self._draft or self._client_draft(ctx, channel)
        async for piece in self._write(ctx, draft, topic, template, channel):
            yield piece

    # --- style templates (#1025) ---

    def _take_pending(self) -> str | None:
        if self._pending is None:
            return None
        wanted, at = self._pending
        return wanted if self.clock() - at <= STYLE_PENDING_FOR else None

    def _ids(self) -> str:
        ids = [t.id for t in self.templates]
        return ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + f" and {ids[-1]}"

    def _unknown(self, heard: str) -> str:
        if not self.templates:
            return SAID_NO_STYLES
        return SAID_STYLE_UNKNOWN.format(heard=heard, ids=self._ids())

    def _style_reply(self, kind: str, wanted: str) -> str:
        if kind == "style_clear":
            self._pending = None
            return SAID_STYLE_CLEARED
        if not self.templates:
            return SAID_NO_STYLES
        if kind == "styles":
            items = "; ".join(f"{t.id}, {t.spoken_name}" for t in self.templates[:STYLES_LISTED])
            more = len(self.templates) - STYLES_LISTED
            if more > 0:
                items += f"; and {more} more in the style library"
            count = len(self.templates)
            if count == 1:
                return SAID_STYLES_ONE.format(items=items)
            return SAID_STYLES.format(count=_NUMBER_WORDS[count] if count < len(_NUMBER_WORDS) else count,
                                      items=items)
        if not wanted:
            return SAID_STYLE_WHICH.format(ids=self._ids())
        template = next((t for t in self.templates if t.id == wanted), None)
        if template is None:
            return self._unknown(wanted)  # nothing changes
        self._pending = (template.id, self.clock())
        return SAID_STYLE_SET.format(id=template.id, name=template.spoken_name)
