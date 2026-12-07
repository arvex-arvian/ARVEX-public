"""`ShortsRunMixin`: the Shorts skill's `run`, each channel's default template and the per-request pieces, moved out
of `shorts.py` (#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from ..youtube import channels, dialogue, slots, styles
from ..youtube.voiceover import VoiceoverFailed
from . import Question, SkillContext
from .short_slots import channels_line, posts_line
from .shorts_prompts import Request
from .shorts_said import (
    DEFAULT_ASK_FOR,
    SAID_ACK,
    SAID_CHANNEL_ACK,
    SAID_DEFAULT_ASK,
    SAID_DEFAULT_FAILED,
    SAID_DEFAULT_KEPT,
    SAID_DEFAULT_SAME,
    SAID_DEFAULT_SET,
    SAID_TEMPLATE_OF,
    SAID_UNKNOWN_CHANNEL,
    SAID_VOICE_FAILED,
)
from .shorts_script import voiced_line

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsRunMixin:
    # --- running ---

    async def run(self, ctx: SkillContext, request: Request) -> AsyncIterator[str] | str:
        kind = request[0]
        if kind == "voice":  # one long step, so it runs inside run() under run_timeout
            return await self._voice(ctx)
        if kind in ("channels", "slot"):  # the saved slots, in the slot skill's words (#1061)
            settings = await asyncio.to_thread(slots.load, self.shorts_root)
            if kind == "channels":
                return channels_line(settings)
            return await posts_line(self.shorts_root, settings, request[1])
        if kind == "unknown":
            return SAID_UNKNOWN_CHANNEL
        if kind in ("default", "template_of"):
            return await self._default_template(kind, request)
        return self._pieces(ctx, request)  # an iterator, so each piece gets its own SKILL_TIMEOUT

    # --- each channel's default template (#1105) ---

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        return question

    async def _default_template(self, kind: str, request: Request) -> str:
        """"What template does Nova use?" answers at once; "make stickman the default for Byte" asks a yes/no and
        saves only on a clear yes."""
        channel = channels.by_id(request[1])
        assert channel is not None
        self.templates = await asyncio.to_thread(styles.load, self.library)
        settings = await asyncio.to_thread(slots.load, self.shorts_root)
        current = slots.template_for(channel, settings, [t.id for t in self.templates])
        if kind == "template_of":
            return SAID_TEMPLATE_OF.format(channel=channel.name, id=current, name=self._template_name(current))
        wanted = request[2]
        template = next((t for t in self.templates if t.id == wanted), None)
        if template is None:
            return self._unknown(wanted)
        if wanted == current:
            return SAID_DEFAULT_SAME.format(channel=channel.name, id=wanted, name=template.spoken_name)
        self._default = (channel, template, self.clock())
        self._question = Question("", self._default_answer)
        return SAID_DEFAULT_ASK.format(id=wanted, name=template.spoken_name, channel=channel.name)

    def _template_name(self, template_id: str) -> str:
        found = next((t for t in self.templates if t.id == template_id), None)
        return found.spoken_name if found else "the usual layout"

    async def _default_answer(self, yes: bool) -> str:
        pending, self._default = self._default, None
        if pending is None:
            return ""
        channel, template, asked = pending
        if not yes or self.clock() - asked > DEFAULT_ASK_FOR:
            return SAID_DEFAULT_KEPT.format(channel=channel.name)
        try:
            settings = await asyncio.to_thread(slots.load, self.shorts_root)
            if template.id == channel.template:
                settings.templates.pop(channel.id, None)  # back to the built-in one: nothing to remember
            else:
                settings.templates[channel.id] = template.id
            await asyncio.to_thread(slots.save, self.shorts_root, settings)
        except OSError as exc:
            log.warning("Couldn't save the channel template (%s)", type(exc).__name__)
            return SAID_DEFAULT_FAILED.format(channel=channel.name)
        return SAID_DEFAULT_SET.format(channel=channel.name, id=template.id, name=template.spoken_name)

    async def _voice(self, ctx: SkillContext) -> str:
        try:
            made = await self.voice_latest(ctx)
        except VoiceoverFailed as exc:
            return SAID_VOICE_FAILED.format(reason=str(exc))
        return voiced_line(made)

    async def _pieces(self, ctx: SkillContext, request: Request) -> AsyncIterator[str]:
        kind, topic = request[0], request[1]
        if kind == "read":
            for piece in await asyncio.to_thread(self._read_back):
                yield piece
            return
        self.templates = await asyncio.to_thread(styles.load, self.library)  # cached by mtime
        if kind in ("styles", "use", "style_clear"):
            yield self._style_reply(kind, topic)
            return
        if kind in ("dialogue", "pick"):
            async for piece in self._dialogue(ctx, request):
                yield piece
            return
        if kind == "make":  # the channel's own template; a pending "use template ..." is left for a plain write
            channel = channels.by_id(request[1])
            assert channel is not None
            settings = await asyncio.to_thread(slots.load, self.shorts_root)
            wanted = slots.template_for(channel, settings, [t.id for t in self.templates])
            template = next((t for t in self.templates if t.id == wanted), None)
            yield SAID_CHANNEL_ACK.format(name=channel.name)
            draft = self._draft or self._client_draft(ctx, channel)
            async for piece in self._write(ctx, draft, request[2], template, channel):
                yield piece
            return
        template = None
        if kind == "write":
            wanted = request[2] if len(request) > 2 else self._take_pending()
            template = next((t for t in self.templates if t.id == wanted), None) if wanted else None
            if wanted and template is None and len(request) > 2:
                yield self._unknown(wanted)  # nothing written, and a pending template stays as it was
                return
            self._pending = None  # a write uses up "use template ..."
            if template is not None and template.id == dialogue.TEMPLATE:  # a dialogue needs its character
                async for piece in self._dialogue(ctx, ("dialogue", "", topic)):
                    yield piece
                return
        draft = self._draft or self._client_draft(ctx)
        if kind == "write":
            yield SAID_ACK
            async for piece in self._write(ctx, draft, topic, template):
                yield piece
        else:
            async for piece in self._shorter(ctx):
                yield piece
