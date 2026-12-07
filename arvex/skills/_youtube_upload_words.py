"""What `youtube_upload` says and the words it answers to, and its "what's ready to upload?" answer."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, time

from ..youtube.plan import ShortFolder
from ..youtube.review import approved_shorts, has_choice
from ..youtube.slots import CHANNEL_NAMES
from ..youtube.upload import DEFAULT_PUBLISH_TIME, UPLOADED, NoTimeZone, UploadError, next_upload, ready

log = logging.getLogger("arvex.skills.youtube_upload")  # the skill's own logger, as before the split


class NotConnected(UploadError):
    """No sign-in with the upload permission."""


SAID_ASK = "Ready to upload {title} as private. YouTube makes it public {when}. Upload it?"
SAID_ASK_CHANNEL = ("Ready to upload {title} for {channel} as private. YouTube makes it public {when}, "
                    "Melbourne time{slot}. Upload it?")
SAID_UPLOADING = "Uploading it now, as private. I'll tell you when it's up."
SAID_ALREADY = "It's already uploading. I'll tell you when it's up."
SAID_REVO_WAITS = ("Another Revo Short is still half uploaded. Say 'upload the Short' to finish it first, then "
                   "this one can go.")
SAID_DONE = "The Short is uploaded. It stays private until {when}, then YouTube makes it public."
SAID_DONE_CHANNEL = ("The {channel} Short is uploaded. It stays private until {when}, Melbourne time, then YouTube "
                     "makes it public.")
SAID_NO_TIME_ZONE = ("I can't work out Melbourne time on this PC, so I haven't uploaded anything. The time zone "
                     "data needs installing; the YouTube setup guide says how.")
SAID_NOT_NOW = "Okay, I haven't uploaded it."
SAID_NONE = "There's no approved Short to upload. Say 'review the Short' first."
SAID_WHY = "I can't upload the latest Short: {why}."
SAID_QUEUE = "{n} approved Short{s} ready. The next goes public {when} if you upload it now."
SAID_QUEUE_CHANNEL = ("{n} approved Short{s} ready. The next, for {channel}, goes public {when}, Melbourne time, "
                      "if you upload it now.")
SAID_NOT_CONNECTED = "YouTube isn't connected for uploads. Say 'connect YouTube', and tick all four boxes."
SAID_FAILED = "The upload didn't go through: {why}. Nothing is public."
SAID_AT_THE_PC = "Do that at the PC, please."
SAID_REVIEW_FIRST = ("It's open. Watch it, then say 'review the Short'. Once you've approved it, say "
                     "'upload the Short'.")
SAID_REVIEW_NEXT = "Say 'review the Short' first. Once you've approved it, say 'upload the Short'."
SAID_GONE = "That Short isn't there any more."
SAID_UP_ALREADY = "That Short is already uploaded."
SAID_PICK_FIRST = "Pick option A, B or C first."
SAID_NOT_PUBLIC = ("I only upload Shorts privately, sir, with a set time to go public, and only once you've "
                   "approved that exact version.")
ASK_SECONDS = 120.0  # a yes later than this asks again

_FILLER = re.compile(r"\b(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\b")
_NOW = re.compile(r"\bnow\b")
_SHORT = r"(?:the |this |my |that )?(?:(?:approved|next|latest) )?(?:youtube )?short"
_UPLOAD = re.compile(rf"(?:upload|post|schedule) {_SHORT}(?: to youtube)?")
# Asks to go public at once: turned down, nothing is uploaded. A bare "publish it" stays the autopilot's.
_PUBLIC = re.compile(
    rf"(?:post|publish|put out|release) (?:{_SHORT}|it) (?:right now|now|straight away|immediately|today)"
    rf"|(?:post|publish|upload) (?:{_SHORT}|it) (?:as )?public(?:ly)?(?: now)?"
    rf"|(?:make|set) (?:{_SHORT}|it) public(?: now| right now)?|publish {_SHORT}")
_QUEUE = re.compile(r"(?:whats|what is|anything) ready to upload|(?:how many|which) shorts are (?:approved|ready)"
                    r"|when does the next short go (?:out|live|public)")


def _plain(text: str, keep_now: bool = False) -> str:
    t = _FILLER.sub(" ", re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")))
    return " ".join((t if keep_now else _NOW.sub(" ", t)).split())


def spoken_when(slot: datetime, now: datetime) -> str:
    """"today at 6 PM", in the slot's own time zone (Melbourne for a channel Short)."""
    now = now.astimezone(slot.tzinfo)
    days = (slot.date() - now.date()).days
    clock = slot.strftime("%I:%M %p").lstrip("0").replace(":00", "")
    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    return f"on {slot.strftime('%A')} at {clock}"


def _publish_time(raw: str) -> time:
    try:
        hour, minute = (int(x) for x in raw.strip().split(":"))
        return time(hour, minute)
    except (ValueError, TypeError):
        if raw.strip():
            log.warning("ARVEX_YOUTUBE_PUBLISH_TIME must look like 18:00; using 18:00.")
        return DEFAULT_PUBLISH_TIME


class UploadQueue:
    """`YoutubeUploadSkill`'s answers about what is (not) ready to upload."""

    def _why_not(self) -> str | None:
        latest = ShortFolder.latest(self.root)
        if latest is None:
            return None
        if not (latest.path / UPLOADED).exists() and not has_choice(latest):
            return SAID_PICK_FIRST  # no pick A, B or C (#1052), old Shorts included
        if not (latest.path / "review.json").is_file():
            return None
        why = ready(latest)
        return SAID_WHY.format(why=why) if why else None

    async def _queue(self, now: datetime) -> str:
        try:
            item = await asyncio.to_thread(next_upload, self.root, now, self.at)
            queue = await asyncio.to_thread(approved_shorts, self.root)
        except NoTimeZone:
            return SAID_NO_TIME_ZONE
        except UploadError:
            item, queue = None, []
        waiting = await asyncio.to_thread(lambda: [f for f in queue if ready(f) is None])  # hashes each video
        if item is None or not waiting:
            return SAID_NONE
        n = len(waiting)
        when = spoken_when(item.publish_at, now)
        if item.channel is None:
            return SAID_QUEUE.format(n=n, s="" if n == 1 else "s", when=when)
        return SAID_QUEUE_CHANNEL.format(n=n, s="" if n == 1 else "s", channel=CHANNEL_NAMES[item.channel], when=when)
