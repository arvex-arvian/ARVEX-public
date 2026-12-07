"""YouTube Shorts ideas, split out of youtube_ideas.py (#1745): the autopilot's Short and the Claude call that
makes ideas, as a mixin of YoutubeIdeasSkill."""

from __future__ import annotations

import asyncio

from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from . import SkillContext
from .youtube_ideas_prompt import build_prompt, parse_ideas
from .youtube_ideas_store import Generate, Idea, IdeaStore, Seed
from .youtube_ideas_words import FIRST_CALL_TIMEOUT, MAX_TOKENS, RETRY_CALL_TIMEOUT, SYSTEM, WANT


class IdeasMakeMixin:
    # --- the autopilot's Short (#974) ---

    async def take_idea(self, ctx: SkillContext) -> Idea | None:
        """The idea the autopilot makes its next Short from: the oldest picked one, else the oldest new one,
        else the first of a fresh batch. None when there is none. Raises if Claude can't be reached or the
        file can't be saved. The list Dilshan last heard stays the one "use idea two" picks from."""
        async with self._lock:
            store = IdeaStore(self.path)
            await asyncio.to_thread(store.load)
            for status in ("picked", "new"):
                found = next((i for i in store.ideas if i.status == status), None)
                if found is not None:
                    return found
            generate = self.generate or self._brain_generate(ctx)
            if generate is None:
                raise RuntimeError("no Claude client")
            found = await self._generate(generate, store, await self._gather_seeds())
            if not found:
                return None
            heard, touched = store.last_list, store.last_touched
            added = await asyncio.to_thread(store.add, found)
            store.last_list, store.last_touched = heard, touched
            await asyncio.to_thread(store.save)
            return added[0] if added else None

    async def mark_made(self, idea_id: str) -> None:
        """A Short script was written from this idea. Raises OSError if the save fails."""
        async with self._lock:
            store = IdeaStore(self.path)
            await asyncio.to_thread(store.load)
            idea = store.get(idea_id)
            if idea is not None:
                idea.status = "made"  # not set_status: "skip that idea" must still mean Dilshan's last one
                await asyncio.to_thread(store.save)

    async def _generate(self, generate: Generate, store: IdeaStore, seeds: list[Seed],
                        avoid: list[str] | None = None, niche: str | None = None) -> list[Idea]:
        system = SYSTEM.format(niche=niche or self.niche, count=WANT)
        past = store.titles()
        found: list[Idea] = []
        for attempt, limit in enumerate((FIRST_CALL_TIMEOUT, RETRY_CALL_TIMEOUT)):
            try:
                text = await asyncio.wait_for(generate(system, build_prompt(past, seeds, avoid)), limit)
                got = parse_ideas(text, seeds)
            except asyncio.CancelledError:
                raise
            except Exception:
                if attempt == 0:
                    raise
                break  # the retry failed: keep what the first call gave
            fresh = store.fresh(found + got)
            past = [c.title for c in got if c not in fresh] + past  # reworded or repeated ones are not asked for again
            found = fresh
            if len(found) >= WANT:
                break
        return found[:WANT]

    def _brain_generate(self, ctx: SkillContext) -> Generate | None:
        brain = getattr(ctx.assistant, "brain", None)
        client = getattr(brain, "client", None)
        if client is None:
            return None

        async def generate(system: str, user: str) -> str:
            response = await client.beta.messages.create(
                model=brain.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": REDACTOR.scrub(user)}],
            )
            usage_ledger.record_api_usage_soon(brain.model, getattr(response, "usage", None), WORK)
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        return generate
