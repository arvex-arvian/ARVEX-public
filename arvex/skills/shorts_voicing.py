"""`ShortsVoiceMixin`: the Shorts skill's "Short ready" push, `close` and the voiceover, moved out of `shorts.py`
(#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from ..youtube import channels, dialogue, preview, slots
from ..youtube.character import PROFILE, load_profile
from ..youtube.voiceover import (
    Voiceover,
    VoiceoverFailed,
    edge_voice,
    own_voice_of,
    render_voiceover,
)
from . import SkillContext
from .shorts_said import PUSH_BUDGET
from .shorts_script import Script

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsVoiceMixin:
    # --- the "Short ready" push (#1052) ---

    def _push_soon(self, ctx: SkillContext, folder: Path, script: Script) -> None:
        """Send the push in the background, off the voice path. Without a notifier there is nothing to do."""
        preview.set_waiting(self.shorts_root, True)
        if getattr(ctx, "notifier", None) is None:
            return
        task = asyncio.get_running_loop().create_task(self._push(ctx.notifier, folder, script),
                                                      name="arvex-short-push")
        self._pushes.add(task)
        task.add_done_callback(self._push_done)

    def _push_done(self, task: asyncio.Task) -> None:
        self._pushes.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.warning("The Short ready push failed (%s)", type(task.exception()).__name__)

    async def _push(self, notifier: Any, folder: Path, script: Script) -> None:
        try:
            fresh = await asyncio.to_thread(preview.claim_push, self.shorts_root, folder.name)
        except OSError as exc:
            log.warning("Couldn't record the Short ready push (%s); not sending it", type(exc).__name__)
            return
        if not fresh:
            return  # pushed for this Short in the last 10 minutes
        text = preview.push_text(script.to_json(), folder.name, self.phone_host)
        await notifier.notify(text, budget=PUSH_BUDGET)

    async def close(self) -> None:
        for task in list(self._pushes):
            task.cancel()
        for task in list(self._pushes):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    def _live_voices(self, ctx: SkillContext) -> tuple:
        assistant = getattr(ctx, "assistant", None)
        own = own_voice_of(getattr(assistant, "synthesizer", None))
        timer = getattr(assistant, "transcriber", None)
        return own, edge_voice(self.voice), timer if hasattr(timer, "word_times") else None

    async def voice_latest(self, ctx: SkillContext, folder: Path | None = None) -> Voiceover:
        """Speak the latest script (or the script in `folder`, for the weekly batch) into its folder's
        `voice.wav` (the autopilot's Short, and "make the voiceover"). Raises VoiceoverFailed with a short
        reason that is safe to say aloud."""
        try:
            folder, script = await (asyncio.to_thread(self._latest) if folder is None
                                    else asyncio.to_thread(self._script_in, folder))
        except (OSError, ValueError):
            folder = script = None
        if folder is None or script is None:
            raise VoiceoverFailed("there's no script yet")
        own, edge, timer = self._voices(ctx)
        if script.is_dialogue:  # two stock Edge voices: never the own voice, the slot's voice choice or the clone
            return await self._voice_dialogue(folder, script, timer)
        prefer = (await asyncio.to_thread(slots.load, self.shorts_root)).voice
        try:
            return await render_voiceover(script.spoken(), folder, own=own, edge=edge, timer=timer,
                                          runner=self._runner, prefer=prefer)
        except OSError as exc:
            log.warning("Could not save a Short voiceover (%s)", type(exc).__name__)
            raise VoiceoverFailed("it couldn't be saved") from None

    async def _voice_dialogue(self, folder: Path, script: Script, timer: Any) -> Voiceover:
        """A T6 voiceover: the character's profile voice and the opponent's fixed voice, one line each in turn.
        Raises VoiceoverFailed (spoken) when a voice can't be chosen or either one fails."""
        channel = channels.by_id(script.channel)
        role = script.opponent()
        if channel is None or not role or len(script.speakers) != len(script.spoken()):
            raise VoiceoverFailed("the dialogue's speakers don't match its lines")
        try:
            profile = await asyncio.to_thread(load_profile, PROFILE.parent / f"{channel.id}.json")
        except (OSError, ValueError) as exc:
            log.warning("Could not read %s's character profile (%s)", channel.name, type(exc).__name__)
            raise VoiceoverFailed(f"{channel.name}'s voice profile couldn't be read") from None
        main = profile.voice_named(profile.voice)
        assert main is not None  # load_profile checks it
        exact = {channel.name.lower(): channel.name, role.lower(): role}
        speakers = [exact.get(s.lower(), s) for s in script.speakers]
        voices = {channel.name: self._edge_for(main.id), role: self._edge_for(dialogue.OPPONENT_VOICES[role])}
        try:
            return await render_voiceover(script.spoken(), folder, own=None, edge=voices[channel.name], timer=timer,
                                          runner=self._runner, speakers=speakers, voices=voices)
        except OSError as exc:
            log.warning("Could not save a Short voiceover (%s)", type(exc).__name__)
            raise VoiceoverFailed("it couldn't be saved") from None
