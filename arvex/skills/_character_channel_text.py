"""The character channel's constants: paths, what ARVEX says, the command patterns and the video outcomes
(split out of `character_channel.py`, #1746)."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..autopilot.routine import RUN_TIMEOUT
from ..config import PROJECT_ROOT

KEY = "character_short"  # the autopilot job
OK_PREFIX = "character:"  # the final-OK items this skill finishes: "character:<slug>/<folder>"
ROOT = PROJECT_ROOT / "data" / "earning" / "character"
POSES = Path("data") / "earning" / "ai-character" / "poses"
STATE = "state.json"
BATCH_SECONDS = 480.0  # no new video starts after this
HARD_STOP = RUN_TIMEOUT - 30.0  # a video still being made then is cut short, before the routine fails the job

SAID_MAKING = "Making this week's {n} videos for {name} now. I'll tell you when they're waiting for your OK."
SAID_FINISHING = "{name} has {made} of {n} done this week. Making the other {left} now."
SAID_NEW_BATCH = "This week's videos are all made. Starting a fresh batch of {n} now."
SAID_RUNNING = "{name}'s videos are already being made. I'll tell you when they're done."
SAID_IS_OFF = "The character channel is off. Say 'turn the character channel on' first."
SAID_ON = "The character channel's on until ARVEX restarts. {name}'s next batch starts {when}."
SAID_ON_NO_AUTO = ("The character channel's on, but the autopilot is off, so nothing runs by itself. "
                   "Say 'start the autopilot' as well.")
SAID_OFF = "The character channel's off. {name} makes nothing until you turn it back on."
SAID_STATUS_ON = "Yes, it's on. {name}'s next batch starts {when}."
SAID_STATUS_NO_AUTO = "Yes, it's on, but the autopilot is off, so nothing runs by itself."
SAID_STATUS_OFF = "No, the character channel is off."
SAID_VOICE_SET = "{name} now speaks in the {voice} voice. The next videos use it."
SAID_VOICE_IS = "{name} speaks in the {voice} voice."
SAID_VOICE_NONE = "I don't have a {asked} voice for {name}. The choices are {choices}."
SAID_VOICE_MINE = "That's my voice, so {name} can't have it. The choices are {choices}."
SAID_VOICE_YOURS = "{name} never uses your voice. The choices are {choices}."
SAID_NO_NUMBERS = "I don't read {name}'s numbers. Check them in each app."
SAID_CANT_START = "I can't start jobs right now."
DONE_ALL = "{name}'s videos, {n} made, waiting for your OK."
DONE_TIME = ("{name}'s videos, {made} of {n} made before time ran out. "
             "Say 'make this week's character videos' to finish.")
DONE_NO_POSES = "{name}'s poses not found, so I kept the script and voice but made no videos."
DONE_ALREADY = "{name}'s videos for this week are already made."
DONE_UNREACHABLE = "I couldn't reach my writing service, so {name} has no new videos."
OK_SUMMARY = "{name}'s video, {title}"
SAID_OPENED = "It's open on the PC. You post it yourself, with the AI label on."
SAID_GONE = "That video isn't there any more."
SAID_CANT_OPEN = "I couldn't open it on this PC, so it stays on the list."

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_MAKE = re.compile(r"(?:make|do) (?:this weeks |the weeks |todays )?byte (?:videos|shorts)"
                   r"|make (?:this weeks )?videos for byte")
_VOICE_NEXT = re.compile(r"(?:change|switch|swap) byte voice|give byte (?:a )?(?:different|new|another) voice"
                         r"|(?:next|another|a different|different|a new|new) voice for byte")
_VOICE_TO = re.compile(r"(?:(?:change|switch|set) )?byte voice to (?:the )?(?P<a>[a-z]+)(?: voice)?"
                       r"|use (?:the )?(?P<b>[a-z]+)(?: voice)? for byte")
_ON = re.compile(r"(?:turn|switch|put) (?:on byte channel|byte channel on)|byte channel on"
                 r"|(?:start|enable|resume) byte channel")
_OFF = re.compile(r"(?:turn|switch) (?:off byte channel|byte channel off)|byte channel off"
                  r"|(?:stop|disable|pause) byte channel")
_STATUS = re.compile(r"is byte channel (?:on|off|running)|byte channel status")
_NUMBERS = re.compile(r"how(?:s| is) byte(?: channel)? doing|byte(?: channel)? (?:stats|numbers|views)")
_VOICE_IS = re.compile(r"(?:what|which) voice (?:does byte (?:use|have)|is byte (?:using|in))"
                       r"|(?:whats|what is) byte voice")
_YOURS = ("my", "mine", "clone", "dilshan", "dilshans")  # the owner's voice, never the character's
_MINE = ("your", "yours", "ryan", "british", "arvex")  # ARVEX's own voice
_VOICE_NAME = re.compile(r"^[a-z]{2}-[a-z]{2}-([a-z]+?)(?:multilingual)?neural$")

Draft = Callable[[str, str], Awaitable[str]]  # (system, user prompt) -> reply text
MADE, SKIPPED, FAILED, NO_POSES, UNREACHABLE, TIMED_OUT = (
    "made", "skipped", "failed", "no poses", "unreachable", "timed out")
