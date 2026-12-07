"""The AI character channel (#933): "make this week's character videos", "change the character's voice (to
Natasha)", "turn the character channel on/off", "is the character channel on?", "what voice does Byte use?".

Once a week the autopilot's `character_short` job calls `make_batch`: for each video one Claude call writes the
script (a second one fixes it once if it breaks a rule, then it is skipped), the character's own Edge voice speaks
it (never ARVEX's own voice and never the clone: `own=None`), Pillow draws a card per line with the character's
pose, and the Shorts edit step makes `short.mp4` with burnt-in captions. Each video gets a post pack and one item
in the final-OK queue. Dilshan's yes at the PC opens the folder; ARVEX never uploads, posts or signs in anywhere.

Off by default: ARVEX_CHARACTER_CHANNEL=1 turns it on at start, and the voice switch lasts until ARVEX restarts.
Everything is kept under `data/earning/character/<slug>/`, apart from `data/youtube/`, so "review the Short" and
"upload the Short" (the AI tips channel) can never find one of these videos. No Claude call for the commands.
"""

from __future__ import annotations

import asyncio
import json  # noqa: F401
import logging
import os
import re  # noqa: F401
import time
from collections.abc import Awaitable, Callable  # noqa: F401
from dataclasses import asdict, dataclass  # noqa: F401
from datetime import datetime
from pathlib import Path
from typing import Any  # noqa: F401

from ..autopilot import jobs as autopilot_jobs
from ..autopilot.jobs import CHARACTER_SCHEDULE, character_per_week  # noqa: F401
from ..autopilot.routine import ALREADY_RUNNING, RUN_TIMEOUT, STARTED  # noqa: F401
from ..config import PROJECT_ROOT  # noqa: F401
from ..tools import Tier  # noqa: F401
from ..usage import WORK  # noqa: F401
from ..usage import ledger as usage_ledger  # noqa: F401
from ..vault.redact import REDACTOR  # noqa: F401
from ..youtube import character as ch
from ..youtube import styles  # noqa: F401
from ..youtube.edit import EditError, make_short  # noqa: F401
from ..youtube.ffmpeg import FfmpegError, Runner, run_ffmpeg
from ..youtube.plan import ShortFolder  # noqa: F401
from ..youtube.voiceover import DEFAULT_VOICE, Synthesizer, VoiceoverFailed, edge_voice, render_voiceover
from . import Skill, SkillContext, env_bool, env_str  # noqa: F401
from ._character_channel_commands import _CommandsMixin
from ._character_channel_make import _MakeMixin
from ._character_channel_state import BatchResult, ChannelState, _and, _plain, load_state  # noqa: F401

# isort: off
from ._character_channel_text import (  # noqa: F401
    _FILLER, _MAKE, _MINE, _NUMBERS, _OFF, _ON, _STATUS, _VOICE_IS, _VOICE_NAME, _VOICE_NEXT, _VOICE_TO, _YOURS,
    BATCH_SECONDS, DONE_ALL, DONE_ALREADY, DONE_NO_POSES, DONE_TIME, DONE_UNREACHABLE, FAILED, HARD_STOP, KEY, MADE,
    NO_POSES, OK_PREFIX, OK_SUMMARY, POSES, ROOT, SAID_CANT_OPEN, SAID_CANT_START, SAID_FINISHING, SAID_GONE,
    SAID_IS_OFF, SAID_MAKING, SAID_NEW_BATCH, SAID_NO_NUMBERS, SAID_OFF, SAID_ON, SAID_ON_NO_AUTO, SAID_OPENED,
    SAID_RUNNING, SAID_STATUS_NO_AUTO, SAID_STATUS_OFF, SAID_STATUS_ON, SAID_VOICE_IS, SAID_VOICE_MINE,
    SAID_VOICE_NONE, SAID_VOICE_SET, SAID_VOICE_YOURS, SKIPPED, STATE, TIMED_OUT, UNREACHABLE, Draft)
# isort: on
from ._character_channel_voice import _VoiceMixin
from .autopilot import spoken_when  # noqa: F401
from .shorts import CALL_TIMEOUT, MAX_TOKENS, new_folder  # noqa: F401

log = logging.getLogger(__name__)


# The other methods are in the `_character_channel_*` mixins (#1746). `make_batch` and `_build` stay here: they
# read HARD_STOP and render_voiceover, which tests patch on this module.
class CharacterChannelSkill(_CommandsMixin, _VoiceMixin, _MakeMixin, Skill):
    name = "character_channel"
    ok_ref = OK_PREFIX  # a yes to one of these opens its pack (at the PC only: the autopilot turns down the phone)

    def __init__(self, root: Path | None = None, poses: Path | None = None, profile_path: Path = ch.PROFILE,
                 draft: Draft | None = None, edge: Callable[[str], Synthesizer] = edge_voice,
                 runner: Runner = run_ffmpeg, clock: Callable[[], datetime] = datetime.now,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.root = root
        self.poses = poses
        self.profile_path = profile_path
        self._draft = draft
        self._edge = edge  # voice id -> the Edge voice; tests pass a fake
        self._runner = runner
        self.clock = clock
        self.monotonic = monotonic
        self.profile: ch.Profile | None = None
        self.on = False
        self.per_week = autopilot_jobs.CHARACTER_VIDEOS
        self.state: ChannelState | None = None
        self.arvex_voices: set[str] = {DEFAULT_VOICE.lower()}
        self.owner = "Dilshan"
        self._ctx = SkillContext()
        self._batch = asyncio.Lock()
        self._fresh = False  # Dilshan asked for a fresh batch on a week already made in full
        self.startfile: Callable[[str], None] | None = getattr(os, "startfile", None)  # Windows only

    async def make_batch(self, ctx: SkillContext) -> BatchResult:
        """This week's videos, one at a time, each ending in the final-OK queue. A week already made in full
        makes nothing unless Dilshan asked for a fresh batch by voice. No new video starts after BATCH_SECONDS
        or once the channel is turned off, and one still being made at HARD_STOP is cut short. Missing poses stop
        the batch after the first video, so they don't cost a Claude call and a voiceover every time."""
        async with self._batch:
            fresh, self._fresh = self._fresh, False
            state, week = self._state, self.week_now()
            if state.week != week:
                state.week, state.made = week, 0
            elif state.made >= self.per_week:
                if not fresh:
                    log.info("Character videos: this week's are already made; nothing to do.")
                    return BatchResult(0, already=True)
                state.made = 0
            result = BatchResult(self.per_week - state.made)
            draft = self._draft or self._client_draft(ctx)
            start = self.monotonic()
            for _ in range(result.wanted):
                if not self.on:
                    result.stopped = True
                    break
                now = self.monotonic()
                if now >= start + BATCH_SECONDS:
                    result.out_of_time = True
                    break
                outcome = await self._one(draft, start + HARD_STOP - now)
                if outcome == MADE:
                    result.made += 1
                elif outcome == SKIPPED:
                    result.skipped += 1
                elif outcome == FAILED:
                    result.failed += 1
                elif outcome == TIMED_OUT:
                    result.out_of_time = True
                    break
                elif outcome == NO_POSES:
                    result.no_poses = True
                    break  # the rest need the same poses
                else:
                    result.unreachable = True
                    break  # no point asking again this run
            await self._save_state()
            return result

    async def _build(self, draft: Draft) -> tuple[Path, ch.CharacterScript] | str:
        """The script, the voice, the video and the post pack: the folder and script, or why not."""
        profile, state = self._profile, self._state
        script = await self._write(draft)
        if isinstance(script, str):
            return script
        try:
            voice = self.current_voice()
            folder = await asyncio.to_thread(self._save_script, script)
        except VoiceoverFailed as exc:
            log.warning("Character video: no voiceover (%s).", exc)
            return FAILED
        except OSError as exc:
            log.warning("Character video: the script could not be saved (%s).", type(exc).__name__)
            return FAILED
        try:
            await render_voiceover(script.spoken(), folder, own=None, edge=self._edge(voice.id), timer=None,
                                   runner=self._runner)
        except (VoiceoverFailed, OSError) as exc:
            log.warning("Character video: the voiceover failed (%s); the script is kept.",
                        exc if isinstance(exc, VoiceoverFailed) else type(exc).__name__)
            return FAILED
        assert self.poses is not None
        poses = await asyncio.to_thread(ch.pose_files, self.poses, sorted(set(script.poses)))
        if poses is None:
            log.warning("Character video: poses not found in the poses folder; the script and voice are kept.")
            return NO_POSES
        counter = state.next
        try:
            await self._video(folder, script, poses, counter)
            await asyncio.to_thread(ch.write_pack, folder, script, profile, counter, voice)
        except (EditError, FfmpegError, OSError, ImportError) as exc:  # ImportError: no Pillow
            log.warning("Character video: the video wasn't made (%s); the script and voice are kept.",
                        type(exc).__name__)
            return FAILED
        return folder, script
