"""The storyboard skill's "storyboard a Short about X": draft, check, save, stills and push (split from
shorts_storyboard.py, #1747)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from ..youtube import channels, preview, storyboard, styles
from ..youtube.plan import ShortFolder
from ..youtube.policy import content_problems, said_problems
from . import SkillContext
from ._shorts_storyboard_text import (
    SB_ACK,
    SB_ACK_CHANNEL,
    SB_CUT,
    SB_DRAWING,
    SB_NO_STILLS,
    SB_READY,
    SB_READY_NO_PUSH,
    SHORTS_STORYBOARD,
)
from .shorts import (
    PUSH_BUDGET,
    RANKING_TEMPLATE,
    SAID_DRAFT_FAILED,
    SAID_ONE_MORE,
    SAID_RANKING_FAILED,
    SAID_RULES,
    SAID_SAVE_FAILED,
    SAID_UNREACHABLE,
    SHORTS_FIX,
    Draft,
    Script,
    _fill,
    _seconds,
    problems,
    ranking_breaks,
    ranking_faults,
    reply_json,
)

log = logging.getLogger("arvex.skills.shorts_storyboard")  # one logger name for the skill, as before (#1747)


class _BoardMixin:
    """StoryboardSkill's methods that write a new storyboard. Mixed into the skill, with ShortsSkill's helpers."""

    # --- "storyboard a Short about X" ---

    async def _storyboard(self, ctx: SkillContext, channel_id: str | None, topic: str) -> AsyncIterator[str]:
        channel = channels.by_id(channel_id)
        yield SB_ACK_CHANNEL.format(name=channel.name) if channel else SB_ACK
        self.templates = await asyncio.to_thread(styles.load, self.library)  # cached by mtime
        template = next((t for t in self.templates if t.id == channel.template), None) if channel else None
        prompt, pace = self._prompt(topic, template, channel)
        draft = self._draft or self._client_draft(ctx, channel)
        result = None
        async for item in self._produce_board(draft, prompt + SHORTS_STORYBOARD, topic,
                                              template.id if template else None, pace):
            if isinstance(item, str):
                yield item
            else:
                result = item
        if result is None:
            return
        script, veo, title, notes = result
        script.channel = channel.id if channel else None  # from the request, never from the model
        try:
            folder = ShortFolder(await asyncio.to_thread(self._save_new, script, notes))
            board, cut = storyboard.build(script.to_json(), veo, title)
            await asyncio.to_thread(storyboard.save, folder, board)
            heard = await asyncio.to_thread(storyboard.fingerprint, folder)  # the board SB_READY speaks of
        except OSError as exc:
            log.warning("Could not save a Short storyboard (%s)", type(exc).__name__)
            yield SAID_SAVE_FAILED
            return
        yield SB_DRAWING  # the Claude call used most of this piece's SKILL_TIMEOUT; the stills get their own
        try:
            await asyncio.to_thread(storyboard.make_stills, folder, board)
            stills = True
        except Exception as exc:  # Pillow or the disk; the board is saved and the preview shows text
            log.warning("Could not draw the storyboard stills (%s)", type(exc).__name__)
            stills = False
        pushed = await self._push_board(ctx, folder, script)
        self._heard[folder.path.name] = heard
        n, said_topic = len(board["shots"]), script.topic.lower()
        parts = [SB_READY.format(n=n, topic=said_topic, seconds=_seconds(script.words())) if pushed
                 else SB_READY_NO_PUSH.format(n=n, topic=said_topic)]
        broken = script.rule_breaks(self._banned()) + storyboard.rule_breaks(veo, self._banned()) \
            + content_problems([title or ""], [], self._banned())
        if broken:
            parts.append(SAID_RULES.format(problems=said_problems(broken)))
        if cut:
            parts.append(SB_CUT.format(max=storyboard.MAX_SHOTS))
        if not stills:
            parts.append(SB_NO_STILLS)
        yield " ".join(parts)

    def _board_problems(self, script: Script, veo: object, title: object, banned: list[str]) -> list[str]:
        found = problems(script, banned=banned) + storyboard.veo_problems(veo, len(script.spoken()))
        found += [f"a veo prompt breaks a channel rule, {r}" for r in storyboard.rule_breaks(veo, banned)]
        if not (isinstance(title, str) and 1 <= len(title.strip()) <= storyboard.TITLE_MAX):
            found.append(f"title must be 1 to {storyboard.TITLE_MAX} characters")
        elif broken := content_problems([title], [], banned):
            found += [f"the title breaks a channel rule, {r}" for r in broken]
        return found

    def _board_of(self, reply: str, topic: str, template: str | None,
                  pace: list[float] | None) -> tuple[Script, object, str | None]:
        """The script (one version: any options dropped), its raw `veo` list and its title. ValueError when the
        reply isn't a script."""
        script = self._parsed(reply, topic, template, pace)
        script.options = None
        data = reply_json(reply)
        title = data.get("title")
        return script, data.get("veo"), title.strip() if isinstance(title, str) else None

    async def _produce_board(self, draft: Draft, prompt: str, topic: str, template: str | None,
                             pace: list[float] | None) -> AsyncIterator[str | tuple]:
        """Like `ShortsSkill._produce`, with the Veo prompts and title checked too: draft, check, one fix pass.
        Yields interim lines, then (script, veo, title, notes), or a failure line. Prompts that still can't make
        a storyboard after the fix pass mean nothing is saved."""
        reply = await self._ask(draft, prompt)
        if reply is None:
            yield SAID_UNREACHABLE
            return
        banned = self._banned()
        found: list[str]
        board: tuple[Script, object, str | None] | None = None
        try:
            board = self._board_of(reply, topic, template, pace)
            found = self._board_problems(*board, banned)
        except ValueError:
            found = ["the reply was not valid JSON in the agreed shape"]
        if found:
            yield SAID_ONE_MORE
            if board is not None:
                shown = json.dumps({**{k: v for k, v in board[0].for_model().items() if k != "options"},
                                    "veo": board[1], "title": board[2]}, ensure_ascii=False)
            else:
                shown = reply.strip()
            fixed = await self._ask(draft, _fill(SHORTS_FIX, draft=shown, problems="; ".join(found)))
            if fixed is None and board is None:
                yield SAID_UNREACHABLE
                return
            if fixed is not None:
                try:
                    board = self._board_of(fixed, topic, template, pace)
                    found = self._board_problems(*board, banned)
                except ValueError:
                    pass  # keep the first draft, if there was one, with its problems noted
        if template == RANKING_TEMPLATE and board is not None and (
                ranking_faults(board[0]) or ranking_breaks(board[0], banned)):
            yield SAID_RANKING_FAILED  # same rule as `_produce`: a broken countdown is never saved
            return
        if board is None or storyboard.veo_problems(board[1], len(board[0].spoken())):
            yield SAID_DRAFT_FAILED
            return
        script, veo, title = board
        yield (script, veo, title, found)

    async def _push_board(self, ctx: SkillContext, folder: ShortFolder, script: Script) -> bool:
        """Claim and send the one "Storyboard ready" push in the background. True when it goes out with a link."""
        notifier = getattr(ctx, "notifier", None)
        if notifier is None:
            return False
        short_id = folder.path.name
        try:
            fresh = await asyncio.to_thread(preview.claim_push, self.shorts_root, f"{short_id}#storyboard")
        except OSError as exc:
            log.warning("Couldn't record the storyboard push (%s); not sending it", type(exc).__name__)
            return False
        if not fresh:
            return False
        text = preview.storyboard_push_text(script.to_json(), short_id, self.phone_host)
        task = asyncio.get_running_loop().create_task(notifier.notify(text, budget=PUSH_BUDGET),
                                                      name="arvex-storyboard-push")
        self._pushes.add(task)
        task.add_done_callback(self._push_done)
        return bool(preview.push_link(self.phone_host, short_id))
