"""Dilshan's answers and the checklist results of a review (#845), moved out of `review.py` (#1766).

`Review` itself stays in `review.py` with `approved`, `approve` and `save`, so a test that patches
`review.video_hash` still reaches the approval check.
"""

from __future__ import annotations

import json
import os

from .policy import CHECKLIST, LONG_OWNER_ITEMS, REQUIRED_IDS, Check, PolicyItem
from .review_checks import AUTO, clips
from .review_long import LONG_AUTO
from .review_model import CHANGES_KEPT, SHORT, CheckResult


class ReviewAnswersMixin:
    """The answers half of `Review`: it uses the class's ``folder``, ``kind``, ``path``, ``answers``, ``status``,
    ``video``, ``at``, ``print``, ``choice``, ``chosen_at``, ``changes`` and ``save``."""

    def owner_items(self) -> list[PolicyItem]:
        """The questions for Dilshan. "Is the screen free of names" only when there is a screen clip. A long video
        asks `kind.owner_ids` in that order, "did you test every tool" first."""
        if self.kind.owner_ids is not None:
            known = {i.id: i for i in (*LONG_OWNER_ITEMS, *CHECKLIST)}
            return [known[i] for i in self.kind.owner_ids]
        screen = "screen" in clips(self.folder).values()
        return [i for i in CHECKLIST if i.check is Check.NEEDS_OWNER and (i.id in REQUIRED_IDS or screen)]

    def results(self) -> list[CheckResult]:
        owner = {i.id for i in self.owner_items()}
        auto = AUTO if self.kind is SHORT else LONG_AUTO
        out = []
        for item in (*CHECKLIST, *LONG_OWNER_ITEMS):  # LONG_OWNER_ITEMS are in `owner` for a long video only
            if item.check is Check.AUTO:
                out.append(auto[item.id](self.folder))
            elif item.id in owner:
                out.append(CheckResult(item.id, self.answers.get(item.id)))
        return out

    def needs_rereview(self) -> bool:
        """Approved before ARVEX kept the video's hash, so it can't tell which video was approved."""
        return self.status == "approved" and self.video is None

    def answer(self, item_id: str, yes: bool) -> None:
        self.answers[item_id] = yes
        if self.status == "approved":
            self.status = "draft"  # a changed answer needs a fresh approval
        self.save()

    def write_locked(self) -> None:
        """Write everything as held here. Call with `folder_lock` held."""
        data = {"status": self.status, "at": self.at, "fingerprint": self.print, "answers": self.answers,
                "choice": self.choice, "chosen_at": self.chosen_at, "changes": self.changes[-CHANGES_KEPT:]}
        if self.video is not None:
            data["video_sha256"] = self.video  # the approved video's exact bytes (#1053)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)  # a crash mid-write keeps the old review
