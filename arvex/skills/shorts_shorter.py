"""`ShortsShorterMixin`: the Shorts skill's "make it shorter" and the spoken summary, moved out of `shorts.py`
(#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from ..youtube import channels, storyboard
from ..youtube.policy import said_problems
from . import SkillContext
from .shorts_prompts import SHORTS_SHORTER, _fill
from .shorts_render import _flag_line, _seconds
from .shorts_said import (
    HOOK_MAX,
    SAID_ALREADY_SHORT,
    SAID_HAS_STORYBOARD,
    SAID_HOOK_LONG,
    SAID_NO_SCRIPT,
    SAID_NOT_SHORTER,
    SAID_OUT_OF_RANGE,
    SAID_RULES,
    SAID_SAVE_FAILED,
    SAID_SHORTER,
    WORDS_MAX,
    WORDS_MIN,
)
from .shorts_script import Script, count_words

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsShorterMixin:
    async def _shorter(self, ctx: SkillContext) -> AsyncIterator[str]:
        try:
            folder, old = await asyncio.to_thread(self._latest)
        except (OSError, ValueError) as exc:
            log.warning("Could not read the latest Short script (%s)", type(exc).__name__)
            folder = old = None
        if folder is None or old is None:
            yield SAID_NO_SCRIPT
            return
        if (folder / storyboard.BOARD).is_file():  # its shots follow the lines one by one (#1064)
            yield SAID_HAS_STORYBOARD
            return
        words = old.words()
        if words <= WORDS_MIN + 5:
            yield SAID_ALREADY_SHORT.format(words=words)
            return
        target = max(WORDS_MIN, round(words * 0.8))
        shown = json.dumps({k: v for k, v in old.for_model().items() if k not in ("topic", "options")},
                           ensure_ascii=False)
        prompt = _fill(SHORTS_SHORTER, target=str(target), draft=shown)
        draft = self._draft or self._client_draft(ctx, channels.by_id(old.channel))
        result = None
        async for item in self._produce(draft, prompt, old.topic, old.template, old.shot_seconds, channel=old.channel):
            if isinstance(item, str):
                yield item
            else:
                result = item
        if result is None:
            return
        script, notes = result
        # The saved options, pick and title stay, never the model's (#1052): the chosen (or option A's) hook goes
        # back on top. An old Short without options stays without them.
        script.options, script.title = old.options, old.title
        if old.options:
            script.hook = old.hook
        # The question is kept or rewritten, never dropped and never worth a fix pass of its own (#1305): _produce
        # already cleared a broken rewrite. An older Short without one stays without.
        if not script.question or not old.question:
            script.question = old.question
        if script.words() >= words:
            yield SAID_NOT_SHORTER.format(words=words)
            return
        try:
            await asyncio.to_thread(self._save_shorter, folder, script, notes)
        except OSError as exc:
            log.warning("Could not save a Short script (%s)", type(exc).__name__)
            yield SAID_SAVE_FAILED
            return
        self._last_at = self.clock()
        yield self._summary(SAID_SHORTER.format(words=script.words(), seconds=_seconds(script.words())), script)

    def _summary(self, first: str, script: Script) -> str:
        parts = [first]
        broken = script.rule_breaks(self._banned())
        if broken:
            parts.append(SAID_RULES.format(problems=said_problems(broken)))
        words = script.words()
        if not WORDS_MIN <= words <= WORDS_MAX:
            parts.append(SAID_OUT_OF_RANGE.format(words=words))
        if count_words(script.hook) > HOOK_MAX:
            parts.append(SAID_HOOK_LONG)
        parts.append(_flag_line(script))
        return " ".join(p for p in parts if p)
