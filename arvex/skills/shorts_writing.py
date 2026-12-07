"""`ShortsWriteMixin`: the Shorts skill's prompt building and writing a new Short (spoken or quiet), moved out of
`shorts.py` (#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

from ..youtube import channels, dialogue, preview, styles
from ..youtube.channels import Channel
from ..youtube.ranking import TEMPLATE as RANKING_TEMPLATE
from ..youtube.styles import Template
from . import SkillContext
from .shorts_prompts import (
    SHORTS_CHARACTER,
    SHORTS_DIALOGUE,
    SHORTS_RANKING,
    SHORTS_STYLE,
    SHORTS_TONE,
    SHORTS_USER,
    Draft,
    ScriptFailed,
    _fill,
)
from .shorts_render import _seconds
from .shorts_said import (
    SAID_CHANNEL_DONE,
    SAID_DIALOGUE_DONE,
    SAID_DONE,
    SAID_DONE_STYLED,
    SAID_NO_CHARACTER,
    SAID_SAVE_FAILED,
)
from .shorts_script import Script

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsWriteMixin:
    @staticmethod
    def _prompt(topic: str, template: Template | None, channel: Channel | None = None,
                extra: str = "") -> tuple[str, list[float] | None]:
        """The user message for a new script, and the template's shot length for `script.json`. `extra` is more
        instructions the caller wrote (the weekly batch's joke and tip block), added last and never filled."""
        text, values = SHORTS_USER, {"topic": topic}
        if channel is not None:
            text, values["character"] = text + SHORTS_CHARACTER, channel.character
        if template is None:
            return _fill(text, **values) + extra, None
        pace = list(template.shot_seconds) if template.shot_seconds else None
        if pace is None:
            said_pace = "no hard cuts, so spoken lines can run longer"
        elif pace[0] == pace[1]:
            said_pace = f"about {pace[0]:g} seconds per spoken line"
        else:
            said_pace = f"{pace[0]:g} to {pace[1]:g} seconds per spoken line"
        prompt = _fill(text + SHORTS_STYLE, **values, tid=template.id, block=styles.prompt_block(template),
                       pace=said_pace)
        if channel is not None and template.id == dialogue.TEMPLATE and channel.id in dialogue.OPPONENTS:
            prompt += _fill(SHORTS_DIALOGUE, hero=channel.name, opponent=dialogue.OPPONENTS[channel.id])
            prompt += SHORTS_TONE[channel.id]
        prompt += extra
        if template.id == RANKING_TEMPLATE:
            prompt += SHORTS_RANKING
        return prompt, pace

    async def _write(self, ctx: SkillContext, draft: Draft, topic: str, template: Template | None = None,
                     channel: Channel | None = None) -> AsyncIterator[str]:
        prompt, pace = self._prompt(topic, template, channel)
        result = None
        async for item in self._produce(draft, prompt, topic, template.id if template else None, pace, options=True,
                                        channel=channel.id if channel else None, question=True):
            if isinstance(item, str):
                yield item
            else:
                result = item
        if result is None:
            return
        script, notes = result
        try:
            folder = await asyncio.to_thread(self._save_new, script, notes)
        except OSError as exc:
            log.warning("Could not save a Short script (%s)", type(exc).__name__)
            yield SAID_SAVE_FAILED
            return
        self._push_soon(ctx, folder, script)
        self._last_at = self.clock()
        said = (SAID_DIALOGUE_DONE if script.is_dialogue else SAID_CHANNEL_DONE if channel
                else SAID_DONE_STYLED if script.template else SAID_DONE)
        yield self._summary(said.format(name=channel.name if channel else "", id=script.template,
                                        topic=script.topic.lower(), words=script.words(),
                                        seconds=_seconds(script.words()), lines=len(script.spoken()),
                                        opponent=script.opponent().lower()), script)
        if channel is not None and channel.id not in self._hinted:
            images = await asyncio.to_thread(channels.character_images, channel, self.private_root)
            if not images:
                self._hinted.add(channel.id)
                yield SAID_NO_CHARACTER.format(name=channel.name)

    async def write_quietly(self, ctx: SkillContext, topic: str, template: Template | None = None) -> Script:
        """Write and save a new script for `topic` with nothing spoken: the autopilot's Short (#974).
        Raises ScriptFailed when no usable draft came back, or OSError when it couldn't be saved."""
        _, script = await self.write_draft(ctx, topic, template)
        return script

    async def write_draft(self, ctx: SkillContext, topic: str, template: Template | None = None,
                          channel: Channel | None = None, extra: str = "",
                          push: bool = True) -> tuple[Path, Script]:
        """`write_quietly` that also gives the new folder, for a channel's Short (#1113). `extra` goes at the end
        of the prompt. With `push=False` no "Short ready" push is sent: the caller sends one for the batch.
        Raises ScriptFailed or OSError like `write_quietly`."""
        if template is not None and template.id == dialogue.TEMPLATE and channel is None:
            raise ScriptFailed("a dialogue needs a character")  # no channel here to name one
        draft = self._draft or self._client_draft(ctx, channel)
        if not self.templates:
            self.templates = await asyncio.to_thread(styles.load, self.library)  # the rule checks' account list
        prompt, pace = self._prompt(topic, template, channel, extra)
        result = None
        async for item in self._produce(draft, prompt, topic, template.id if template else None, pace, options=True,
                                        channel=channel.id if channel else None, question=True):
            if not isinstance(item, str):
                result = item
        if result is None:
            raise ScriptFailed("no usable draft")
        script, notes = result
        saving = asyncio.ensure_future(asyncio.to_thread(self._save_new, script, notes))
        try:
            folder = await asyncio.shield(saving)
        except asyncio.CancelledError:
            # The write goes on in its thread. Wait for it and remove what it made, so a cut-short draft (the
            # weekly batch's time limit) isn't left in the review queue with nobody holding its name.
            try:
                await asyncio.to_thread(shutil.rmtree, await saving, True)
            except Exception:  # noqa: BLE001 - the write itself failed: nothing was made
                pass
            raise
        if push:
            self._push_soon(ctx, folder, script)
        else:
            preview.set_waiting(self.shorts_root, True)
        return folder, script
