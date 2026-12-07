"""Options A to C for the newest Short (#1052): "read me the options", "go with option B", "change the Short: ...",
"show me the preview".

Every new Short comes with three openings (a hook and a title each). Nothing about it can be reviewed or uploaded
until Dilshan picks one, here or by a tap on the phone's preview page. A pick by voice is CONFIRM tier (the voice
lock holds it for Dilshan's voice) and asks once: "Use option B for password managers?". A pick never approves:
it makes any earlier approval stale. "Pick B" and "B please" only count while the newest Short has no pick, so a
stray "B" does nothing. A change note is kept in `review.json` and nothing is redrafted. No call to Claude.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from time import monotonic as _monotonic

from ..tools import Tier
from ..youtube import preview
from ..youtube.plan import ShortFolder
from . import Question, Skill, SkillContext, env_str, strip_fillers
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

ASK_SECONDS = 120.0  # a yes later than this to "Use option B?" asks again
CARD_NAME = "Short preview"
_EXTRA = ("can you", "could you", "will you", "would you", "now", "sir", "ok", "okay")
_LETTER = r"(?P<letter>a|b|c|bee|be|see|sea)"
_LETTERS = {"a": "A", "b": "B", "bee": "B", "be": "B", "c": "C", "see": "C", "sea": "C"}
_SHORT = r"(?:the |this |my |that )?(?:youtube )?short"
_READ = re.compile(rf"(?:read (?:me )?|what are |tell me |give me )(?:the )?(?:short )?options(?: for {_SHORT})?")
_PICK = re.compile(rf"(?:(?:go with|pick|choose|use|take|i ll take|lets go with|lets use) )?option {_LETTER}")
_PICK_SHORT = re.compile(rf"(?:(?:go with|pick|choose|take) )?{_LETTER}")
_CHANGE = re.compile(rf"change {_SHORT} (?P<note>.+)")
_PREVIEW = re.compile(rf"(?:show|open|send) (?:me )?(?:the )?(?:short )?preview(?: (?:of|for) {_SHORT})?")

SAID_NO_SHORT = "I can't find a Short with a script yet."
SAID_NO_OPTIONS = "This Short has no options A, B or C, sir. A new Short gets them."
SAID_OPTIONS = "Three openings, sir. {items} Which one?"
SAID_ASK = "Use option {letter} for {topic}?"
SAID_ALREADY = "Option {letter} is already the pick, sir."
SAID_PICKED = "Option {letter} it is. Say review the Short when you're ready."
SAID_PICKED_STALE = "Option {letter} it is. That clears the earlier approval, so review it again before upload."
SAID_NOT_NOW = "Okay, the pick stays as it was."
SAID_UPLOADED = "That Short is already uploaded, sir, so its opening stays as it is."
SAID_GONE ="That Short changed in the meantime, so I've left the pick alone."
SAID_NOTED = "Noted, sir. It stays a draft until you pick again or I redraft it."
SAID_NOTE_LONG = "That note is too long, sir. Keep it under {max} characters."
SAID_SAVE_FAILED = "I couldn't save that, sir, so nothing changed."
SAID_PREVIEW = "The link is on screen, sir. Open it on your phone."
SAID_NO_HOST = "The phone link needs ARVEX_PHONE_HOST set to the PC's Tailscale name, sir."


def _plain(text: str) -> str:
    return strip_fillers(text.replace("'", "").replace("’", ""), _EXTRA)


def _note(text: str) -> str:
    """The words after "change the Short", as said (case and punctuation kept)."""
    lowered = text.lower()
    start = lowered.find("short", max(lowered.find("change"), 0))
    return text[start + len("short"):].strip(" \t:,;.-–—") if start >= 0 else ""


class YoutubeOptionsSkill(Skill):
    name = "youtube_options"

    def __init__(self, root: Path | None = None, monotonic=None) -> None:
        self.root = root or ROOT
        self.monotonic = monotonic or _monotonic
        self.host = ""
        self._pending: tuple[ShortFolder, str, float] | None = None  # (folder, letter, asked at)
        self._question: Question | None = None

    def setup(self, ctx: SkillContext) -> bool:
        self.host = env_str("ARVEX_PHONE_HOST", "")
        try:
            preview.set_waiting(self.root, preview.waiting(ShortFolder.latest(self.root)))
        except OSError as exc:  # the short forms stay off until the next Short; the full forms still work
            log.warning("Couldn't read the newest Short's options (%s)", type(exc).__name__)
        return True

    def tier_for(self, request: tuple) -> Tier:
        return Tier.CONFIRM if request[0] == "pick" else Tier.SAFE  # a pick changes what can be approved

    def match(self, text: str) -> tuple | None:
        t = _plain(text)
        if _READ.fullmatch(t):
            return ("read",)
        if _PREVIEW.fullmatch(t):
            return ("preview",)
        if found := _PICK.fullmatch(t):
            return ("pick", _LETTERS[found.group("letter")])
        if preview.is_waiting(self.root) and (found := _PICK_SHORT.fullmatch(t)):
            return ("pick", _LETTERS[found.group("letter")])
        if _CHANGE.fullmatch(t):
            note = _note(text)
            return ("change", note) if note else None
        return None

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        return question

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        folder = await asyncio.to_thread(ShortFolder.latest, self.root)
        if folder is None:
            return SAID_NO_SHORT
        kind = request[0]
        if kind == "change":
            return await self._change(folder, request[1])
        script = await asyncio.to_thread(preview.script_of, folder)
        options = preview.options_of(script)
        if kind == "preview" and options is None:  # a storyboard Short (#1064) has no options, but still a page
            return await self._preview(ctx, folder, {})
        if options is None:
            return SAID_NO_OPTIONS
        if kind == "read":
            preview.set_waiting(self.root, await asyncio.to_thread(preview.waiting, folder))
            items = " ".join(f"{k}: {o['title']}. {o['hook']}." for k, o in options.items())
            return SAID_OPTIONS.format(items=items)
        if kind == "preview":
            return await self._preview(ctx, folder, options)
        letter = request[1]
        if await asyncio.to_thread(preview.picked, folder) == letter:
            return SAID_ALREADY.format(letter=letter)
        self._pending = (folder, letter, self.monotonic())
        self._question = Question("", self._answer)
        topic = " ".join(str(script.get("topic") or "this Short").split())[:80]
        return SAID_ASK.format(letter=letter, topic=topic)

    async def _answer(self, yes: bool) -> str:
        pending, self._pending = self._pending, None
        if not yes or pending is None:
            return SAID_NOT_NOW
        folder, letter, asked = pending
        if self.monotonic() - asked > ASK_SECONDS:
            return SAID_NOT_NOW
        if await asyncio.to_thread(ShortFolder.latest, self.root) != folder:
            return SAID_GONE  # a new Short came in between the question and the yes
        try:
            stale = await asyncio.to_thread(preview.choose, folder, letter)
        except preview.NoOptions:
            return SAID_NO_OPTIONS
        except preview.AlreadyUploaded:
            return SAID_UPLOADED
        except OSError as exc:
            log.warning("Couldn't save the Short pick (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED
        return (SAID_PICKED_STALE if stale else SAID_PICKED).format(letter=letter)

    async def _change(self, folder: ShortFolder, note: str) -> str:
        if len(note) > preview.NOTE_MAX:
            return SAID_NOTE_LONG.format(max=preview.NOTE_MAX)
        try:
            await asyncio.to_thread(preview.ask_changes, folder, note, "voice")
        except (OSError, ValueError) as exc:
            log.warning("Couldn't save the Short change note (%s)", type(exc).__name__)  # never the note
            return SAID_SAVE_FAILED
        return SAID_NOTED

    async def _preview(self, ctx: SkillContext, folder: ShortFolder, options: dict) -> str:
        link = preview.push_link(self.host, folder.path.name)
        if not link:
            return SAID_NO_HOST
        send = getattr(ctx.hub, "send_list", None)
        if send is not None:
            chosen = await asyncio.to_thread(preview.picked, folder)
            items = [{"text": f"{k}  {o['title']}", "done": k == chosen} for k, o in options.items()]
            try:
                await send(CARD_NAME, [*items, {"text": link, "done": False}])
            except Exception:  # the face is optional: the spoken line still says where to look
                log.warning("Couldn't show the Short preview card", exc_info=True)
        return SAID_PREVIEW
