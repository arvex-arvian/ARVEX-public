"""`ShortsDraftMixin`: the Shorts skill's Claude call, reply parsing and one-fix-pass drafting, moved out of
`shorts.py` (#1745). A plain class; `ShortsSkill` in `shorts.py` inherits it."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import replace

from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from ..youtube import channels, dialogue, styles
from ..youtube.channels import Channel
from ..youtube.policy import question_problems
from ..youtube.ranking import TEMPLATE as RANKING_TEMPLATE
from ..youtube.ranking import shot_texts
from ..youtube.review import options_of
from . import SkillContext
from .shorts_parsing import clean, option_problems, parse_reply, problems, ranking_breaks, ranking_faults
from .shorts_prompts import SHORTS_FIX, SHORTS_SYSTEM, Draft, _fill
from .shorts_said import (
    CALL_TIMEOUT,
    MAX_TOKENS,
    NOTE_NO_QUESTION,
    SAID_DRAFT_FAILED,
    SAID_ONE_MORE,
    SAID_RANKING_FAILED,
    SAID_UNREACHABLE,
)
from .shorts_script import Script

log = logging.getLogger("arvex.skills.shorts")  # the old logger name, from before the split (#1745)


class ShortsDraftMixin:
    def _client_draft(self, ctx: SkillContext, channel: Channel | None = None) -> Draft:
        """A Claude call for one script. A channel Short is spoken by its character under its bare name (one of
        the speakers the channel rules allow), a plain one by the user."""
        brain = ctx.assistant.brain
        user = getattr(ctx.settings, "user_name", "Dilshan")
        self._user = user
        system = SHORTS_SYSTEM.replace("USER", channel.name if channel else user)

        async def draft(prompt: str) -> str:
            response = await brain.client.beta.messages.create(
                model=brain.model, system=system, max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": REDACTOR.scrub(prompt)}])
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        return draft

    async def _ask(self, draft: Draft, prompt: str) -> str | None:
        """The model's reply, or None when the call failed (timeout, no internet, API error)."""
        try:
            return await asyncio.wait_for(draft(prompt), CALL_TIMEOUT)
        except Exception as exc:  # never the prompt or the reply in the log
            log.warning("Short script call failed (%s)", type(exc).__name__)
            return None

    def _banned(self) -> list[str]:
        return styles.banned_handles(self.templates)

    def _parsed(self, reply: str, topic: str, template: str | None, pace: list[float] | None,
                channel: str | None = None) -> Script:
        """The cleaned script with ARVEX's own template id and pace (never the model's), and the user's name
        as a speaker back to USER. A dialogue's labels get the character's and the opponent's exact spelling
        ("BYTE" -> "Byte"). ValueError when the reply isn't a script."""
        script = clean(parse_reply(reply, topic))
        script.template, script.shot_seconds, script.title = template, pace, None
        if template != RANKING_TEMPLATE:
            script.ranking = None  # only a T4 Short has one, whatever the model sent
        elif script.ranking:
            script.shots = shot_texts(script.ranking, script.end_line)  # ARVEX writes these itself
        script.speakers = ["USER" if s.lower() == self._user.lower() else s for s in script.speakers]
        if template == dialogue.TEMPLATE and (found := channels.by_id(channel)) and found.id in dialogue.OPPONENTS:
            exact = {found.name.lower(): found.name, dialogue.OPPONENTS[found.id].lower(): dialogue.OPPONENTS[found.id]}
            script.speakers = [exact.get(s.lower(), s) for s in script.speakers]
            script.channel = found.id
        whole = options_of({"options": script.options})
        if whole is not None:
            script.options, script.hook = whole, whole["A"]["hook"]  # option A until Dilshan picks
        return script

    async def _produce(self, draft: Draft, prompt: str, topic: str, template: str | None = None,
                       pace: list[float] | None = None,
                       options: bool = False,
                       channel: str | None = None,
                       question: bool = False) -> AsyncIterator[str | tuple[Script, list[str]]]:
        """Draft, check, one fix pass. Yields interim lines, then (script, remaining problems), or a failure line.
        With `options` (a new draft) the options A to C must be whole after the fix pass, or nothing is saved.
        With `question` a missing or broken question comment goes to the fix pass; if it is still broken after
        that, the script is saved without one and NOTE_NO_QUESTION is in the problems. A broken question is never
        kept either way. A good first question is never lost to the fix pass, and when the question was the only
        problem the first draft stays and only a good question is taken from the fix reply. The script gets
        `channel` from the caller, never from the model's reply."""
        reply = await self._ask(draft, prompt)
        if reply is None:
            yield SAID_UNREACHABLE
            return
        script: Script | None = None
        banned = self._banned()

        def check(s: Script) -> list[str]:
            return (problems(s, banned=banned) + (option_problems(s, banned=banned) if options else [])
                    + (question_problems(s.question, banned) if question else []))

        try:
            script = self._parsed(reply, topic, template, pace, channel)
            found = check(script)
        except ValueError:
            found = ["the reply was not valid JSON in the agreed shape"]
        first = script
        # A good first question survives a fix pass that drops or breaks it (#1305)
        kept = first.question if first is not None and not question_problems(first.question, banned) else ""
        asked = question_problems(first.question, banned) if first is not None and question else []
        question_only = bool(found) and all(f in asked for f in found)
        if found:
            yield SAID_ONE_MORE
            shown = json.dumps(script.for_model(), ensure_ascii=False) if script else reply.strip()
            fixed = await self._ask(draft, _fill(SHORTS_FIX, draft=shown, problems="; ".join(found)))
            if fixed is None and script is None:
                yield SAID_UNREACHABLE
                return
            if fixed is not None:
                try:
                    script = self._parsed(fixed, topic, template, pace, channel)
                    found = check(script)
                except ValueError:
                    pass  # keep the first draft, if there was one, with its problems noted
            if question_only and first is not None:  # only the question was asked for: the rest stays as drafted
                if script is not first and not question_problems(script.question, banned):
                    first.question = script.question
                script, found = first, question_problems(first.question, banned)
            elif kept and question_problems(script.question, banned):
                script.question = kept
                found = check(script)
        if template == RANKING_TEMPLATE and (
                script is None or ranking_faults(script) or ranking_breaks(script, banned)):
            yield SAID_RANKING_FAILED  # a broken or rule-breaking countdown is never saved
            return
        if script is None or (options and option_problems(script, banned=banned)):
            yield SAID_DRAFT_FAILED  # no options A to C is a failed draft, never a silent pass
            return
        broken = question_problems(script.question, banned) if script.question or question else []
        if broken:  # saved without it, never with an invented or broken one
            script.question = ""
            found = [f for f in found if f not in broken] + ([NOTE_NO_QUESTION] if question else [])
        yield (replace(script, channel=channel), found)
