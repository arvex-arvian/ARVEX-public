"""Approve a YouTube Short (#845): "review the Short", "read me the credits", "is the Short approved?".

"Review the Short" is a guided session: the checklist goes on the face as a list card, ARVEX says what its own
checks found, then asks Dilshan each of his questions. Only a clear yes counts; a no, silence or stop keeps the
Short a draft. When everything passes ARVEX asks once more, "Approve it for upload?", and saves the answer in the
Short's `review.json` (`arvex/youtube/review.py`). Nothing is uploaded here. The session is CONFIRM tier, so with
the voice lock on only Dilshan's voice can start it. Off with ARVEX_YOUTUBE_REVIEW=0.

Split (#1753): the card rows and the credits line live in `_youtube_review_lines.py` and are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from ..memory import is_confirm_no, is_confirm_yes
from ..tools import Tier
from ..youtube.plan import ShortFolder
from ..youtube.policy import Check, item
from ..youtube.review import (
    CheckResult,
    Review,
    choice_of,
    cut_blocker,
    has_choice,
    long_folder,
    media_matches,
)
from . import Heard, Session, SessionIO, Skill, SkillContext, env_bool
from ._youtube_review_lines import SAID_NO_CREDITS, card_items, credits_line  # noqa: F401  (re-exported)
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

ANSWER_SECONDS = 10.0
CARD_NAME = "Short review"
_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_SHORT = r"(?:the|this|my) (?:youtube )?short"
_REVIEW = re.compile(rf"(?:review|approve|check) {_SHORT}")
_CREDITS = re.compile(rf"(?:read me |read |what are )?the credits(?: for {_SHORT})?")
_STATUS = re.compile(rf"is {_SHORT} approved")

SAID_NO_SHORT = "I can't find a Short with a script yet."
SAID_AUTO_OK = "My checks passed."
SAID_FIX_FIRST = "It stays a draft until that's fixed."
SAID_KEPT = "Kept as a draft."
SAID_ASK_APPROVE = "Everything passes. Approve it for upload?"
SAID_APPROVED = "Approved. It's in the upload queue, and it goes up private first."
SAID_SAVE_FAILED = "I couldn't save the review, so nothing changed."
SAID_PICK_FIRST = "Pick option A, B or C first."  # no pick, no review (#1052); old Shorts without options too
SAID_PICK_CHANGED = "The option changed while we went through it, so it stays a draft. Say review the Short again."
SAID_REMAKE = ("The voiceover or the video still has the old opening. Make the voiceover and put the Short together "
               "again, then review it.")  # a pick that changed the hook after they were made (#1052)
SAID_REMAKE_CUT = ("The video still shows the old opening. Say edit the Short to put it together again, "
                   "then review it.")  # a pick of B or C on a cut (#1115)
SAID_CUT_BLOCKED = "This Short can't be approved yet: {why}."  # a Short cut from a long video (#1115)
SAID_REVIEW_AGAIN = "It was approved before I checked the exact video, so review it again."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


class ReviewSession(Session):
    tier = Tier.CONFIRM  # it can approve a Short for upload: the voice lock applies, as for any action
    card_name = CARD_NAME

    def __init__(self, root: Path, hub) -> None:
        self.root = root
        self.hub = hub

    async def run(self, io: SessionIO) -> str:
        folder = await asyncio.to_thread(ShortFolder.latest, self.root)
        if folder is None:
            return SAID_NO_SHORT
        if not await asyncio.to_thread(has_choice, folder):
            return SAID_PICK_FIRST
        if not await asyncio.to_thread(media_matches, folder):
            return SAID_REMAKE_CUT if await asyncio.to_thread(long_folder, folder) else SAID_REMAKE
        if blocked := await asyncio.to_thread(cut_blocker, folder):  # a cut waits for its long video (#1115)
            return SAID_CUT_BLOCKED.format(why=blocked)
        review = await asyncio.to_thread(Review, folder)
        picked = review.choice
        results = await asyncio.to_thread(review.results)
        await self._show(review, results)
        failed = [r for r in results if item(r.item_id).check is Check.AUTO and r.passed is not True]
        if failed:
            notes = " ".join(r.note for r in failed if r.note)
            return f"{notes} {SAID_FIX_FIRST}".strip()
        if not await io.say(SAID_AUTO_OK):
            return ""
        for owner in review.owner_items():
            if not await io.say(owner.question):
                return SAID_KEPT
            yes = await self._answer(io)
            try:
                await asyncio.to_thread(review.answer, owner.id, yes is True)
            except OSError:
                log.warning("Couldn't save the Short review", exc_info=True)
                return SAID_SAVE_FAILED
            await self._show(review, await asyncio.to_thread(review.results))
            if yes is not True:
                return SAID_KEPT
        if not await io.say(SAID_ASK_APPROVE) or await self._answer(io) is not True:
            return SAID_KEPT
        try:
            # approve() checks the pick under the folder lock: a phone tap during the review means what was checked
            # isn't what would be approved
            ok = await asyncio.to_thread(review.approve, picked)
        except OSError:
            log.warning("Couldn't save the Short approval", exc_info=True)
            return SAID_SAVE_FAILED
        if ok:
            return SAID_APPROVED
        return SAID_PICK_CHANGED if await asyncio.to_thread(choice_of, folder) != picked else SAID_KEPT

    async def _answer(self, io: SessionIO) -> bool | None:
        """True for a clear yes, False for a clear no, None for anything else (silence, stop, a new request)."""
        heard: Heard = await io.listen(ANSWER_SECONDS)
        if heard.stopped or not heard.text:
            return None
        if is_confirm_yes(heard.text):
            return True
        return False if is_confirm_no(heard.text) else None

    async def _show(self, review: Review, results: list[CheckResult]) -> None:
        send = getattr(self.hub, "send_list", None)
        if send is None:
            return
        try:
            await send(self.card_name, card_items(results))
        except Exception:  # the face is optional: the spoken review still works
            log.warning("Couldn't show the review card", exc_info=True)


class YoutubeReviewSkill(Skill):
    name = "youtube_review"
    run_timeout = 300.0  # the guided review waits for up to five spoken answers

    def __init__(self) -> None:
        self.root: Path = ROOT
        self._hub = None

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_YOUTUBE_REVIEW", True):
            return False
        self._hub = ctx.hub
        return True

    def match(self, text: str):
        t = _plain(text)
        if _CREDITS.fullmatch(t):
            return "credits"
        if _STATUS.fullmatch(t):
            return "status"
        return None

    def session(self, ctx: SkillContext, request: str) -> Session | None:
        if not _REVIEW.fullmatch(_plain(request)):
            return None
        return ReviewSession(self.root, ctx.hub or self._hub)

    async def run(self, ctx: SkillContext, request) -> str:
        folder = await asyncio.to_thread(ShortFolder.latest, self.root)
        if folder is None:
            return SAID_NO_SHORT
        if request == "credits":
            return await asyncio.to_thread(credits_line, folder)
        review = await asyncio.to_thread(Review, folder)
        if await asyncio.to_thread(review.approved):
            return "Yes, it's approved and waiting to upload."
        if review.needs_rereview():
            return SAID_REVIEW_AGAIN
        if review.status == "approved":
            return "It was approved, but it changed since, so it needs a fresh review."
        return "Not yet. Say 'review the Short' to go through the checklist."
