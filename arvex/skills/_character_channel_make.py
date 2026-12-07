"""The character channel's video steps: the Claude script, one video and its cards. A mixin for
`CharacterChannelSkill` (split out of `character_channel.py`, #1746)."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..autopilot import jobs as autopilot_jobs
from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from ..youtube import character as ch
from ..youtube import styles
from ..youtube.edit import make_short
from ..youtube.plan import ShortFolder
from . import SkillContext
from ._character_channel_text import MADE, OK_PREFIX, OK_SUMMARY, SKIPPED, TIMED_OUT, UNREACHABLE, Draft
from .shorts import CALL_TIMEOUT, MAX_TOKENS

log = logging.getLogger(f"{__package__}.character_channel")  # the same logger as before the split


class _MakeMixin:
    def _client_draft(self, ctx: SkillContext) -> Draft:
        async def draft(system: str, prompt: str) -> str:
            brain = ctx.assistant.brain  # missing: the call fails like an unreachable service
            response = await brain.client.beta.messages.create(
                model=brain.model, system=REDACTOR.scrub(system), max_tokens=MAX_TOKENS,
                messages=[{"role": "user", "content": REDACTOR.scrub(prompt)}])
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        return draft

    async def _ask(self, draft: Draft, system: str, prompt: str) -> str | None:
        try:
            return await asyncio.wait_for(draft(system, prompt), CALL_TIMEOUT)
        except Exception as exc:  # never the prompt or the reply in the log
            log.warning("Character script call failed (%s)", type(exc).__name__)
            return None

    async def _write(self, draft: Draft) -> ch.CharacterScript | str:
        """A script that passes every rule, or SKIPPED / UNREACHABLE. One fix pass at most."""
        profile = self._profile
        earlier = await asyncio.to_thread(ch.earlier_videos, self.root)
        hooks = [hook for _, hook in earlier] + list(profile.past_hooks)
        system = ch.system_prompt(profile, earlier)
        banned = (self.owner,)
        handles = await asyncio.to_thread(lambda: styles.banned_handles(styles.load(styles.LIBRARY)))
        reply = await self._ask(draft, system, ch.CHARACTER_USER)
        if reply is None:
            return UNREACHABLE
        script: ch.CharacterScript | None = None

        def check(s: ch.CharacterScript) -> list[str]:
            return ch.problems(s, profile, hooks, banned, handles) + ch.question_problems(s, banned, handles)

        try:
            script = ch.parse_script(reply, profile)
            found = check(script)
        except ValueError:
            found = ["the reply was not valid JSON in the agreed shape"]
        first = script
        asked = ch.question_problems(first, banned, handles) if first is not None else []
        kept = first.question if first is not None and not asked else ""  # a good first question survives the fix
        question_only = bool(found) and all(f in asked for f in found)
        if found:
            fixed = await self._ask(draft, system, ch.fix_prompt(script, reply, found))
            if fixed is None and not question_only:
                return UNREACHABLE if script is None else SKIPPED
            try:
                script = ch.parse_script(fixed, profile) if fixed is not None else first
                found = check(script)
            except ValueError:
                found = ["the reply was not valid JSON in the agreed shape"]
            if question_only and first is not None:  # only the question was asked for: the rest stays as drafted
                if script is not first and script is not None and not ch.question_problems(script, banned, handles):
                    first.question = script.question
                script, found = first, ch.question_problems(first, banned, handles)
            elif kept and script is not None and ch.question_problems(script, banned, handles):
                script.question = kept
                found = check(script)
        asked = ch.question_problems(script, banned, handles) if script is not None else []
        if asked:  # a broken question drops the question, not the video: pack.md says to write one (#1305)
            script.question = ""
            found = [f for f in found if f not in asked]
            log.info("Character video: no question comment passed the checks; saved without one.")
        if found or script is None:
            log.info("Character video: the script broke %d rule(s) after one fix; skipped.", len(found))
            return SKIPPED
        return script

    async def _one(self, draft: Draft, seconds: float) -> str:
        """One video, start to finish, made within `seconds`. Returns MADE, SKIPPED, FAILED, NO_POSES,
        UNREACHABLE or TIMED_OUT (what was made so far is kept, and nothing is queued)."""
        profile, state = self._profile, self._state
        try:
            built = await asyncio.wait_for(self._build(draft), seconds)
        except (TimeoutError, asyncio.TimeoutError):  # the same class from 3.11; separate on 3.10
            log.warning("Character video: time ran out part way; the script and voice so far are kept.")
            return TIMED_OUT
        if isinstance(built, str):
            return built
        folder, script = built
        title = re.sub(r"[^\w\s'’,.:!?&-]", "", script.title.replace("#Shorts", "")).strip()
        await autopilot_jobs.ask_ok("publish", OK_SUMMARY.format(name=profile.name, title=title),
                                    ref=f"{OK_PREFIX}{profile.slug}/{folder.name}")
        state.made += 1
        state.next += 1
        await self._save_state()
        return MADE

    async def _video(self, folder: Path, script: ch.CharacterScript, poses: dict[str, Path], counter: int) -> None:
        """A card per spoken line, then `short.mp4` with the voice and burnt-in captions."""
        profile = self._profile
        visuals = folder / "visuals"
        await asyncio.to_thread(visuals.mkdir, parents=True, exist_ok=True)
        lines = len(script.spoken())
        for n, (headline, pose) in enumerate(zip(script.headlines, script.poses, strict=True), 1):
            clip = visuals / f"line-{n}-character.mp4"
            png = clip.with_suffix(".png")
            await asyncio.to_thread(ch.draw_line_card, png, headline, poses[pose],
                                    f"{profile.counter_label}: {counter}", n, lines, profile.format)
            await ch.make_line_clip(self._runner, png, clip)
        edit = await make_short(ShortFolder(folder), self._runner)
        if not edit.captions:
            log.warning("Character video: the captions couldn't be burnt in; captions.srt is in the folder.")
