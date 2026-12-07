"""The spoken lines, the phrases and the small shared pieces of the Flow clips skill (`shorts_clips.py`)."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

from ..tools import Tier, Tool, ToolContext, ToolResult
from ..youtube import channels, flow
from ..youtube.flow import ClipPlan
from ..youtube.plan import ShortFolder
from . import strip_fillers

CL_ACK = "Checking Flow, sir."
# Balance and cost are read from Flow; "after" is worked out, so it is "about" in speech and "(estimate)" on the phone.
CL_PLAN = ("For {topic}: {n} clips, about {seconds} seconds, at {cost} credits each, {total} in all. "
           "Flow shows {balance} now, so about {after} left after")
CL_PLAN_PARTIAL = ("For {topic}: only {n} of {want} clips fit today, at {cost} credits each, {total} in all. "
                   "Flow shows {balance} now, so about {after} left after")
CL_NONE_FIT = "There are {left} credits left today and a clip costs {cost}, sir, so I've made nothing."
CL_STARTED = "Making them now. Your phone gets a note when they're done. Say stop the clips at any time."
CL_NOTHING_SPENT = "No clips made, no credits spent."
CL_NOT_APPROVED = "That storyboard isn't approved yet, sir. Say read me the storyboard, then approve it."
CL_STALE = "The storyboard has changed since your OK, sir, so I haven't started. Say read me the storyboard."
CL_OFF = "Flow clips are switched off, sir."
CL_SETTING_UP = "I'm already setting up the clips, sir. Answer that question first."
CL_BUSY ="The clips are already under way, sir: clip {n} of {total}."
CL_STOPPING = "Stopping after this clip, sir."
CL_NOT_RUNNING = "No clips are being made just now, sir."
CL_PROGRESS = "Clip {n} of {total}, sir. {spent} credits spent so far."
CL_DONE = "All {n} clips are done, sir: {real} credits, {diff_said}. Flow shows {after_real} left."
CL_DONE_UNREAD = "All {n} clips are done, sir: {real} credits, {diff_said}. I couldn't read the balance at the end."
CL_CREDITS = "{left} Flow credits left today, sir. At {cost} a clip, that's {clips} clips."
CL_CREDITS_RUNNING = "{left} left after clip {n}, sir."
CL_CREDITS_UNREAD = "I couldn't read the credits in Flow, sir."
CL_ALL_DONE = "Every shot of that storyboard already has a clip or a ledger row, sir, so there's nothing to make."
CL_CHAIN_BROKEN = ("The clip before the next shot didn't come out, sir, so the chain can't carry on from it. "
                   "Remove that shot's row from flow_log.json if you want it made again.")
CL_LOG_UNREADABLE = "I can't read the clip ledger, sir, so I don't know what's been spent. I've made nothing."
CL_NO_JOBS = "I can't start jobs right now, sir. Nothing was made."
CL_SIGNED_OUT = "Flow wants a sign-in, sir. Please sign in to Flow in my Chrome, then ask again."
CL_PAGE_CHANGED = "Flow's page has changed and I can't find my way round it, sir, so I've stopped."
CL_COST_UNREAD = "I couldn't see what a clip costs in Flow, sir, so I haven't started."
CL_COST_JUMPED = "A clip costs {cost} credits now, not {planned}, so I've stopped, sir."
CL_PAID_DIALOG = "Flow is asking for payment, sir. I've stopped without touching it."
CL_HUMAN_CHECK = "Flow wants a human check, sir. I've stopped, and I won't try to get past it."
CL_CLIP_FAILED = "Clip {n} didn't come out, sir, so I've stopped there. I won't retry it."
CL_CLIP_TIMEOUT = "Clip {n} ran past six minutes, sir, so I've stopped there. I won't retry it."
CL_FRAME_FAILED = "I couldn't grab the last frame of clip {n}, sir, so I've stopped there."
CL_BOARD_CHANGED = "The storyboard changed mid-run, sir, so I've stopped."
CL_CAP_REACHED = "That's today's free credits used, sir."
CL_UNREACHABLE = "I can't reach Flow just now, sir."
CL_KILLED = "The clips were stopped at once, sir."
CL_STOPPED = "Stopped after the clip I was making, sir."
CL_TALLY = "{made} of {total} clips kept, {spent} credits spent, {diff_said}."
CL_TALLY_BARE = "{made} of {total} clips kept, {spent} credits spent."  # the ledger couldn't be read at the end
CL_BREAKDOWN =" The breakdown's on your phone."
CL_LAST = "The last video used {real} credits for {clips}, sir, {diff_said}."
CL_LAST_NONE = "I've no clips on record yet, sir, so nothing's been spent."
CL_LAST_UNREAD = "I can't read the clip ledger, sir, so I can't say."
PUSH_PLAN = ("{name} plan: {topic}. Balance {balance}. {n} clips × {cost} = {total}. After: {after} (estimate). "
             "Nothing spent yet; waiting for your go-ahead.")
PUSH_REPORT = ("{name} clips {outcome}: {topic}.\n{shots}\nRetries: 0.\n"
               "Real {real}{part} for {attempted} of {planned} clips; estimate {est}. {diff}\n"
               "Balance after: {after_real}.{link}")

# Each stop code, to its line. {n} is the shot, {cost} and {planned} come from the run.
STOP_LINES = {
    "stopped": CL_STOPPED, "signed_out": CL_SIGNED_OUT, "page_changed": CL_PAGE_CHANGED, "cost_unread": CL_COST_UNREAD,
    "cost_jumped": CL_COST_JUMPED, "paid_dialog": CL_PAID_DIALOG, "human_check": CL_HUMAN_CHECK,
    "failed": CL_CLIP_FAILED, "timeout": CL_CLIP_TIMEOUT, "frame_failed": CL_FRAME_FAILED,
    "board_changed": CL_BOARD_CHANGED, "cap_reached": CL_CAP_REACHED, "unreachable": CL_UNREACHABLE,
    "log_unreadable": CL_LOG_UNREADABLE, "killed": CL_KILLED,
}

_EXTRA = ("can you", "could you", "will you", "would you", "now", "sir", "for me")
_MAKE = re.compile(r"(?:make|start) (?:the )?(?:(?:revo|flow)(?: flow)? )?clips(?: for (?:the )?(?:revo )?storyboard)?")
_CREDITS = re.compile(r"how many (?:flow )?credits(?: are| do i have| have i got)?(?: left| got| have)?(?: today)?|"
                      r"what does a clip cost")
_STOP = re.compile(r"(?:stop|cancel) (?:making )?(?:the )?clips")
_PROGRESS = re.compile(r"how are the clips going|are the clips done|how far are the clips(?: going)?")
_LAST = re.compile(r"how many (?:flow )?credits did (?:the last|that) (?:video|clips) (?:use|take)|"
                   r"what did (?:the last|the|that) (?:video|clips) cost")


def _plain(text: str) -> str:
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"\bstory board\b", "storyboard", strip_fillers(text, _EXTRA))
    return re.sub(r"\bflo\b", "flow", text)


class FlowClipsTool(Tool):
    """Only a handle for the policy's gate (CONFIRM): the plan read back, and a spoken yes before any credit is spent.
    Never returned from `tools()`, so Claude can't call it."""

    name = "flow_clips"
    tier = Tier.CONFIRM
    untrusted = False
    max_describe_words = 80  # the plan, with its numbers, must be read back whole
    irreversible = True  # credits can't be given back

    def describe(self, args: dict) -> str | None:
        return str(args.get("line") or "") or None

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError  # the skill runs the chain itself, after the yes


@dataclass
class ActiveRun:
    folder: ShortFolder
    chain: ClipPlan
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    job_id: str = ""


def _diff_said(tally: flow.CreditTally) -> str:
    d = tally.difference
    return "as estimated" if d == 0 else f"{abs(d)} {'more' if d > 0 else 'fewer'} than estimated"


def _shot_note(shot: flow.ShotCost) -> str:
    mark = " (estimate)" if shot.estimate else ""
    return f"Shot {shot.shot}: {'failed, ' if shot.failed else ''}{shot.credits}{mark}."


def _channel_name(board: dict) -> str:
    found = channels.by_id(board.get("channel"))
    return found.name if found else "Short"


def _push_topic(board: dict) -> str:
    return " ".join(str(board.get("topic") or "a new Short").split())[:80].rstrip(".")
