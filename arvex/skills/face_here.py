""""Show your face here" and "where is your face?" while the joined wake show is on (#1996), answered by ARVEX
itself with no call to Claude.

With the show on both laptops the route gives the face to one of them, and the other waits for that one's ARVEX
before it opens a solo face (`arvex/startup/face_wait.py`, `assistant.face_wait`). "Show your face here" opens the
face on the waiting laptop at once, and it stays for this run. "Where is your face?" says which laptop has it and
why. With the show off there is no wait, so the face is already on this PC.
"""

from __future__ import annotations

import re

from . import Skill, SkillContext, strip_fillers

SAID_OPENING = "Opening my face here."
SAID_ALREADY = "My face is already here."
SAID_HERE = "My face is on this PC."
SAID_CANT_OPEN = "I couldn't open my face here."

_ME = r"(?:your face|the face|yourself)"
_PLACE = r"(?:here|on this (?:pc|laptop|computer|screen))"
_HERE = re.compile(rf"(?:show|open|put|bring)(?: me)? {_ME} {_PLACE}|(?:show|open) {_ME} (?:on )?here too")
_WHERE = re.compile(rf"where(?: is|s) {_ME}|which (?:pc|laptop|computer) (?:is {_ME} on|has {_ME})")


class FaceHereSkill(Skill):
    name = "face_here"

    def match(self, text: str) -> str | None:
        t = strip_fillers(text.replace("'", ""), ("can you", "could you", "will you", "would you", "for me", "now"))
        if _HERE.fullmatch(t):
            return "here"
        if _WHERE.fullmatch(t):
            return "where"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        wait = getattr(ctx.assistant, "face_wait", None)
        if request == "where":
            return wait.where() if wait is not None else SAID_HERE
        if wait is None or not await wait.show_here():
            return SAID_ALREADY
        return SAID_OPENING if wait.face_open else SAID_CANT_OPEN
