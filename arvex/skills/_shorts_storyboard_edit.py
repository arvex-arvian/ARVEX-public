"""The storyboard skill's "approve", "read me" and "change shot N" commands (split from shorts_storyboard.py, #1747)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from ..youtube import channels, storyboard, styles
from ..youtube.channels import Channel
from ..youtube.plan import ShortFolder
from ..youtube.policy import content_problems, said_problems
from . import SkillContext
from ._shorts_storyboard_text import (
    SB_ALREADY,
    SB_APPROVED,
    SB_CHANGE_ACK,
    SB_CHANGE_FAILED,
    SB_CHANGE_RULES,
    SB_CHANGED,
    SB_CHANGED_CLEARED,
    SB_NO_SUCH_SHOT,
    SB_NONE,
    SB_NOT_HEARD,
    SB_OK_SAVE_FAILED,
    SB_RACED,
    SB_READ_APPROVED,
    SB_READ_SHOT,
    SB_READ_STALE,
    SB_READ_TAIL,
    SB_READ_WAITING,
    SHORTS_STORYBOARD_SHOT,
    _sentence,
)
from .shorts import SAID_UNREACHABLE, Script, _fill, clean, parse_reply, problems, render_markdown, reply_json

log = logging.getLogger("arvex.skills.shorts_storyboard")  # one logger name for the skill, as before (#1747)


class _EditMixin:
    """StoryboardSkill's methods for a saved storyboard. Mixed into the skill, with ShortsSkill's helpers."""

    # --- "approve the storyboard", "read me the storyboard" (file reads only, no Claude call) ---

    def _latest_board(self) -> tuple[ShortFolder, dict, str] | None:
        """The newest storyboard and its fingerprint. The fingerprint is taken first, so a change between the two
        reads leaves it older than the board: a voice OK on it then fails safe instead of passing unheard."""
        folder = storyboard.latest(self.shorts_root)
        if folder is None:
            return None
        before = storyboard.fingerprint(folder)
        board = storyboard.read(folder)
        return (folder, board, before) if board is not None else None

    @staticmethod
    def _topic(board: dict) -> str:
        return " ".join(str(board.get("topic") or "this Short").split())[:80].lower()

    def _approve(self) -> str:
        found = self._latest_board()
        if found is None:
            return SB_NONE
        folder, board, _ = found
        if storyboard.state(folder) == "approved":
            return SB_ALREADY
        # The board Dilshan last heard about. Nothing heard this session (a restart, or seen on the phone only):
        # the board as it is now, whose count and topic SB_APPROVED says back.
        expected = self._heard.get(folder.path.name) or storyboard.fingerprint(folder)
        if expected != storyboard.fingerprint(folder):
            return SB_NOT_HEARD
        try:
            saved = storyboard.approve(folder, expected, "voice")
        except OSError as exc:
            log.warning("Couldn't save the storyboard OK (%s)", type(exc).__name__)
            return SB_OK_SAVE_FAILED
        if not saved:
            return SB_RACED
        return SB_APPROVED.format(n=len(storyboard.shots_of(board)), topic=self._topic(board))

    def _read_lines(self) -> list[str]:
        found = self._latest_board()
        if found is None:
            return [SB_NONE]
        folder, board, heard = found
        shots, state = storyboard.shots_of(board), storyboard.state(folder)
        self._heard[folder.path.name] = heard
        head = {"approved": SB_READ_APPROVED, "stale": SB_READ_STALE}.get(state, SB_READ_WAITING)
        pieces = [head.format(n=len(shots), topic=self._topic(board))]
        pieces += [SB_READ_SHOT.format(n=s["n"], line=_sentence(s["line"])) for s in shots]
        return pieces if state == "approved" else [*pieces, SB_READ_TAIL]

    async def _read_pieces(self) -> AsyncIterator[str]:
        for piece in await asyncio.to_thread(self._read_lines):
            yield piece

    # --- "change shot N to ..." (one Claude call) ---

    async def _change(self, ctx: SkillContext, n: int, wanted: str) -> AsyncIterator[str]:
        found = await asyncio.to_thread(self._latest_board)
        if found is None:
            yield SB_NONE
            return
        folder, board, before = found
        shots = storyboard.shots_of(board)
        if n > shots[-1]["n"]:
            yield SB_NO_SUCH_SHOT.format(count=shots[-1]["n"])
            return
        script = await asyncio.to_thread(self._script_of, folder)
        if script is None or not storyboard.lines_up(board, script):  # a hand edit broke a shot: no Claude call
            yield SB_CHANGE_FAILED.format(n=n)
            return
        yield SB_CHANGE_ACK.format(n=n)
        self.templates = await asyncio.to_thread(styles.load, self.library)  # the rule checks' account list
        channel: Channel | None = channels.by_id(board.get("channel"))
        draft = self._draft or self._client_draft(ctx, channel)
        shown = json.dumps([{"n": s["n"], "line": s["line"], "speaker": s["speaker"],
                             "veo": {k: s["veo"][k] for k in storyboard.VEO_FIELDS}} for s in shots],
                           ensure_ascii=False)
        reply = await self._ask(draft, _fill(SHORTS_STORYBOARD_SHOT, board=shown, number=str(n),
                                             request=wanted.replace("<<<", "").replace(">>>", "")))
        if reply is None:
            yield SAID_UNREACHABLE
            return
        try:
            data = reply_json(reply)
        except ValueError:
            data = {}
        line = " ".join(data["line"].split()) if isinstance(data.get("line"), str) else ""
        veo = storyboard.veo_of(data.get("veo"))
        if not line or len(line) > storyboard.MAX_TEXT or veo is None:
            yield SB_CHANGE_FAILED.format(n=n)
            return
        line = clean(Script("", line, [], "")).hook  # the writer's "Jarvis" to "ARVEX"
        banned = self._banned()
        broken = content_problems([line], [], banned) + storyboard.rule_breaks([veo], banned)
        if broken:
            yield SB_CHANGE_RULES.format(n=n, problems=said_problems(broken))
            return
        topic = str(script.get("topic") or board.get("topic") or "")
        if self._new_problems(script, storyboard.with_line(script, n, line), topic, banned):
            yield SB_CHANGE_FAILED.format(n=n)  # a hook too long, or the script out of its word range
            return
        try:
            cleared = await asyncio.to_thread(storyboard.replace_shot, folder, n, line, veo,
                                              lambda changed: self._markdown(changed, topic, banned))
        except (OSError, ValueError) as exc:
            log.warning("Couldn't save the new storyboard shot (%s)", type(exc).__name__)
            yield SB_CHANGE_FAILED.format(n=n)
            return
        if self._heard.get(folder.path.name) == before:  # he had heard the rest, and now hears the new line
            self._heard[folder.path.name] = await asyncio.to_thread(storyboard.fingerprint, folder)
        try:
            await asyncio.to_thread(storyboard.draw_still, folder, n, line)
        except Exception as exc:  # the preview shows the line without its still
            log.warning("Could not redraw the storyboard still (%s)", type(exc).__name__)
        yield (SB_CHANGED_CLEARED if cleared else SB_CHANGED).format(n=n, line=_sentence(line))

    @staticmethod
    def _script_of(folder: ShortFolder) -> dict | None:
        try:
            data = json.loads((folder.path / storyboard.SCRIPT).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _new_problems(old: dict[str, Any], new: dict[str, Any], topic: str, banned: list[str]) -> list[str]:
        """The writer's `problems()` the changed script has and the saved one didn't. A problem the Short already
        had (noted in script.md) doesn't block a change to another line."""
        try:
            had = problems(parse_reply(json.dumps(old), topic), banned=banned)
            return [p for p in problems(parse_reply(json.dumps(new), topic), banned=banned) if p not in had]
        except ValueError:
            return ["the saved script is not in the agreed shape"]

    @staticmethod
    def _markdown(script: dict[str, Any], topic: str, banned: list[str]) -> str:
        """script.md for the changed script, with its Notes checked again, as the writer notes them."""
        parsed = parse_reply(json.dumps(script), topic)
        return render_markdown(parsed, problems(parsed, banned=banned))
