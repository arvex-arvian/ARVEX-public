"""Nova's long video: its settings, phrases and spoken lines. Split from youtube_long.py (#1747)."""

from __future__ import annotations

import re

from ..config import PROJECT_ROOT
from ..hub import IDLE, SLEEPING

LONG_ROOT = PROJECT_ROOT / "data" / "youtube" / "nova" / "long"
HOST_IMAGE = PROJECT_ROOT / "data" / "private" / "characters" / "nova" / "host.png"  # git-ignored (#1042)
DRAFT_CAP = 20  # live long-video drafts that may sit on disk; nothing is ever deleted for the user
SCRIPT = "script.json"
REJECTED_SCRIPT = "script.rejected.json"  # the script of a draft that failed a length, chapter or size check
REJECTED = "rejected.json"  # why, and the hint for the next script
FREE_STATES = (IDLE, SLEEPING)  # a sleeping ARVEX is not in a conversation: the render may go on
MAX_TOPIC_WORDS = 12
MAX_TOKENS = 8000
PUSH_BUDGET = "shorts"  # notify/notifier.py BUDGET_PER_HOUR
PUSH_TIMEOUT = 30.0
IDLE_POLL = 5.0
CARD_NAME = "Long video review"
LABEL = "Nova long video"

_LEAD = re.compile(r"^(?:(?:hey|ok|okay|please|arvex|arvix|arvis)\s+)+", re.I)
_MAKE = re.compile(r"(?:make|create|build|start|do) (?:me )?(?:a |the )?(?:nova s |novas )?(?:weekly )?long video"
                   r"(?: for nova)? (?:about|on) (?P<topic>.+)", re.I)
_STATUS = re.compile(r"(?:how s|how is|what s) (?:the |nova s |novas )?long video (?:going|doing|coming along)"
                     r"|is (?:the |nova s |novas )?long video ready", re.I)
_CHAPTERS = re.compile(r"(?:read|read me|tell me|what are) (?:me )?the chapters(?: of the long video)?", re.I)
_REVIEW = re.compile(r"(?:review|approve|check) (?:(?:the|this|my) )?(?:nova s |novas )?long video", re.I)

SAID_ON_IT = ("On it, sir. Nova's long video on {topic}. I'll ping your phone when it's ready, "
              "in about half an hour.")
SAID_RUNNING = "Nova's long video is already in the works, sir. {progress}"
SAID_CANT = "I can't make long videos on this PC yet, sir: {reason}. I've switched long videos off."
SAID_FULL = "There are already {n} long-video drafts, sir. I don't delete any, so clear some out by hand first."
SAID_NO_JOBS = "I can't run background jobs right now, sir."
SAID_BUSY_JOBS = "Too many things are running at once, sir. Ask me again in a bit."
SAID_PAUSED = "Tools are paused, sir, so I can't start that."
SAID_NONE_RUNNING = "No long video is being made right now, sir."
SAID_NO_LONG = "There's no long video yet, sir."
SAID_READY = "It's ready, sir. I sent the link to your phone."
SAID_FAILED = ("Nova's long video stopped at {stage}, sir: {note}. The finished parts are kept, "
               "so asking again picks up from there.")
SAID_REJECTED = "Nova's long video didn't pass, sir: {note}. Asking again starts a fresh script."
REJECTED_STAGE = "rejected"  # the progress line after a length, chapter or size check fails
NOTE_NOTHING_SAVED = "nothing saved, the script still broke the rules after one fix ({problems})"
SAID_LONG_APPROVED = "Approved, sir. Nothing uploads yet. If it changes at all, I'll ask again."
SAID_KEPT = "Kept as a draft."
SAID_FIX_FIRST = "It stays a draft until that's fixed."
SAID_AUTO_OK = "My checks passed."
SAID_ASK_APPROVE = "Approve it? Nothing uploads yet."
SAID_SAVE_FAILED = "I couldn't save the review, so nothing changed."
SAID_REVIEW_AGAIN_STALE = "It changed while we went through it, so it stays a draft. Say review the long video again."
_PROGRESS = (("scripting", "Writing the script, sir."), ("voicing", "Recording the voice, sir."),
             ("rendering", "Rendering scene {a} of {b}, sir."), ("assembling", "Putting it together, sir."),
             ("checking", "Checking it, sir."), ("ready", SAID_READY))
_STAGE_NAMES = {"scripting": "the script", "voicing": "the voice", "rendering": "scene {a}",
                "assembling": "putting it together", "checking": "the checks"}


def _plain(text: str) -> str:
    return _LEAD.sub("", " ".join(re.sub(r"[^\w\s]", " ", text).split()))
