"""The ARVEX conversation loop: wake -> listen -> think -> speak -> (follow-up) -> idle.

While ARVEX speaks the user may barge in, and the words of that barge-in start the next turn.

The mic and listening methods (#1785), the routing, controls and speech out (#1786), the start-up helpers,
public triggers and main loop (#1853), the playback, voice lock and exchange handling (#1854) and, in stage 7
(#1855), `__init__`, sleep and ARVEX's own lines, the heard check, listening, thinking and speaking and `_reply`
live in `arvex/assistant_parts/`. This module keeps the constants the moved code reads through `_assistant()` (so
tests can patch them here), re-exports the names tests import, and puts `Assistant` together from the mixins.
"""

from __future__ import annotations

# Split out of this file (#1754, stage 1 of #1630) and imported back, so `from arvex.assistant import X` still works.
from .assistant_parts.approvals import ApprovalsMixin
from .assistant_parts.capture import CaptureMixin
from .assistant_parts.constants import (  # noqa: F401
    BARGE,
    CONFIRM_SPEAK_TIMEOUT,
    LISTEN,
    MIN_SESSION_CLIP,
    OFF,
    TALK,
    TRANSCRIBE_TIMEOUT,
    WAKE,
)
from .assistant_parts.construct import ConstructMixin, NotesRunnerFactory  # noqa: F401 - start-up imports the type
from .assistant_parts.controls import ControlsMixin
from .assistant_parts.events import EventsMixin
from .assistant_parts.heard_check import HeardCheckMixin
from .assistant_parts.helpers import (  # noqa: F401
    _cancel,
    _is_meaningful,
    _log_screens_failure,
    _log_task_failure,
    describe_error,
    log_face_speed,
)
from .assistant_parts.listen import ListenMixin
from .assistant_parts.main_loop import MainLoopMixin
from .assistant_parts.mic import MicMixin
from .assistant_parts.notes_end import NotesEndMixin
from .assistant_parts.notes_session import NotesSessionMixin
from .assistant_parts.own_commands import OwnCommandsMixin
from .assistant_parts.partials import PartialsMixin
from .assistant_parts.playback import PlaybackMixin
from .assistant_parts.reply import ReplyMixin
from .assistant_parts.respond import RespondMixin
from .assistant_parts.routing import RoutingMixin
from .assistant_parts.setup import SetupMixin
from .assistant_parts.sleep_say import SleepSayMixin
from .assistant_parts.speaker_lock import SpeakerLockMixin
from .assistant_parts.speech_out import SpeechOutMixin
from .assistant_parts.think import ThinkMixin
from .assistant_parts.triggers import TriggersMixin
from .assistant_parts.types import Capture, Event, TurnTiming, VoiceUnavailable  # noqa: F401
from .assistant_parts.urgent import UrgentStopMixin
from .assistant_parts.wake import WakeMixin
from .audio import (
    BargeInConfig,
    segment_levels,  # noqa: F401 - assistant_parts/listen.py reads it here; tests patch it
)
from .commands import SPOKEN_FACE  # noqa: F401 - assistant_parts/triggers.py reads it here
from .echo import DELAY_SWITCH_CONFIDENCE
from .guest import GUEST_WAIT_SECONDS  # noqa: F401 - assistant_parts/speaker_lock.py reads it here; tests patch it
from .intent import route as route_words  # noqa: F401 - assistant_parts/routing.py reads it here; tests patch it
from .voiceclone import (  # noqa: F401 - assistant_parts/controls.py and own_commands.py read these here
    NO_LOCAL_VOICE,
    NOT_SET_UP,
    USING_CLONE,
    USING_STOCK,
    WHICH_CLONE,
    WHICH_STOCK,
)

MAX_ASK_CHARS = 2000  # typed questions longer than this are cut, to bound the cost of one request
TTS_TIMEOUT = 20.0  # seconds to wait for one sentence of speech
TTS_RETRY_SECONDS = 1.0  # wait before the one retry when the voice service fails
TV_DUCK_TIMEOUT = 1.0  # seconds for turning the other apps down or back up (#85); a hung COM call never holds a turn
VOICE_FAILED = "I couldn't reach the voice service, so here's my answer in text."
SAID_SLEEP = "Going to sleep. Say Arvex when you need me."
SAID_SPOKEN_SECRET = "I've dropped that. Type passwords with vault add."
# Asleep, ARVEX is waiting for one word, so a short utterance that only roughly sounds like "Arvex"
# wakes it (#525: on the PC two of three tries were missed); longer speech still needs the usual match.
SLEEP_WAKE_THRESHOLD = 75.0
SLEEP_WAKE_MAX_WORDS = 3
TTS_PREFETCH = 3  # sentences synthesised ahead of the one playing
MIC_RETRY_SECONDS = 1.0  # pause before reading the mic again after it failed
FIRST_CLAUSE_WORDS = 6  # the voice may start on a first clause this long, before the sentence is done
NOTES_POLL_SECONDS = 1.0  # how often a notes session checks its time limit and quiet clock
TURN_FALLBACK = "Sorry, I couldn't finish that."  # an /api/ask turn that ended with no words (error, cut in, stop)
SAY_WAIT_SECONDS = 30.0  # an alert waits this long for a running conversation to end, then falls back
MAX_SAYS_WAITING = 3  # more alerts than this waiting at once are not all spoken
# With echo cancelling only a faint echo is left, so cut in sooner and keep more of the first words.
ECHO_BARGE_CONFIG = BargeInConfig(ignore_seconds=0.25, pre_roll_seconds=0.5, early_seconds=1.2,
                                  unsure_below=DELAY_SWITCH_CONFIDENCE)
UNMUTE_GUARD_SECONDS = 0.5  # speakers still play ARVEX's last words for a moment after the browser says done
LISTEN_STALL_GRACE = 2.0  # s past the longest possible utterance before a silent mic ends the turn (#1398)
OPENING_WAIT_SECONDS = 15.0  # how long the opening music waits for the face to open at launch
FACE_REOPEN_WAIT_SECONDS = 15.0  # after "close all screens": the startup sequence takes about 8 s
OPENING_PLAY_TIMEOUT = 30.0  # the longest opening sound is about 12 s
MAX_BARGE_TURNS = 3  # cut-ins in a row before ARVEX goes idle, in case its own echo keeps cutting it off
SAID_INTERRUPTIONS_ON = "Interruptions are on. Just start talking to cut me off."
SAID_INTERRUPTIONS_OFF = "Interruptions are off. Press Escape or the hotkey to stop me."
SAID_VOICE_FIXED = "My voice can't be changed while ARVEX runs with this voice setting."
SAID_NO_CONSOLE = "There's no console window for me to move on this PC."
SAID_NO_OPENING = "My opening music is switched off in the settings."
SAID_ROUTE_LEFT = "Right, I've left it."  # a guessed command (#926) that got no clear yes
SAID_ROUTE_PAUSED = "My tools are paused, so I've left it alone."


class Assistant(ConstructMixin, SleepSayMixin, HeardCheckMixin, RespondMixin, ListenMixin, ThinkMixin, ReplyMixin,
                OwnCommandsMixin, NotesSessionMixin, NotesEndMixin, CaptureMixin, MicMixin, WakeMixin, RoutingMixin,
                ControlsMixin, ApprovalsMixin, SpeechOutMixin, SetupMixin, TriggersMixin, MainLoopMixin, PlaybackMixin,
                SpeakerLockMixin, EventsMixin, UrgentStopMixin, PartialsMixin):
    """Runs the conversation loop, including the new turn after a barge-in.

    The transcriber also hears every speech segment while waiting for the wake word,
    so it must run on this PC: no audio may leave it before the wake word or hotkey.
    """
