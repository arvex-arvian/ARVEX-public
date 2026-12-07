"""`Assistant.__init__` and the notes runner factory type (#1855, stage 7 of #1630).

The lines are the ones `arvex/assistant.py` held, in the same order, so every attribute is still set in the same
sequence. `NotesRunnerFactory` is re-exported from `arvex.assistant`, where start-up imports it.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from ..actionlog import ActionLog
from ..audio import BargeInConfig, SegmenterConfig
from ..console import ConsoleControl
from ..echo import EchoCanceller
from ..heard import CheckSetting
from ..hub import UIHub
from ..intent import Target
from ..jobs import JobManager
from ..memory import MemoryStore
from ..notes.capture import RouterMicSource
from ..notes.runner import NotesRunner
from ..notes.session import NotesSession
from ..notes.summarize import MeetingSummary
from ..opening import OpeningSound
from ..ownvoice import OwnVoiceFilter
from ..pause import ToolPause
from ..screens import ScreenPlan, Screens
from ..skills import Skill, SkillContext
from ..slowness import SpeedLog
from ..speakergate import SpeakerGate
from ..voiceid import SpeakerCheck, VoiceLockVerifier
from ..wake import WakeWordMatcher
from .types import Event

# (session, mic feed, source, on_notice, on_crash) -> the runner for that meeting. The source is mic, pc or
# both, as chosen by voice ("take notes from my mic only") or the settings.
NotesRunnerFactory = Callable[
    [NotesSession, RouterMicSource, str, Callable[[str], None], Callable[[], None]], NotesRunner]


class ConstructMixin:
    """`Assistant.__init__`: every attribute the loop starts with, then the audio and confirmation set-up."""

    def __init__(
        self,
        hub: UIHub,
        brain,
        synthesizer,
        transcriber=None,
        mic=None,
        wake: WakeWordMatcher | None = None,
        segmenter_config: SegmenterConfig | None = None,
        follow_up_seconds: float = 6.0,
        listen_timeout: float = 8.0,
        jobs: JobManager | None = None,
        pause: ToolPause | None = None,
        notes_source: str = "both",
        screenshot_prefs=None,
        memory: MemoryStore | None = None,
        notes_enabled: bool = True,
        notes_local_only: bool = False,
        summary_model: str = "",
        notes_max_seconds: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
        opening: OpeningSound | None = None,
        screens: Screens | None = None,
        console: ConsoleControl | None = None,
        barge_in: bool = True,
        barge_config: BargeInConfig | None = None,
        self_state=None,
        skills: list[Skill] | None = None,
        skill_context: SkillContext | None = None,
        controls=None,
        actions: ActionLog | None = None,
        desktop_toasts: bool = True,
        voice_lock: VoiceLockVerifier | None = None,
        notes_runner_factory: NotesRunnerFactory | None = None,
        echo: EchoCanceller | None = None,
        own_voice: OwnVoiceFilter | None = None,
        speaker_gate: SpeakerGate | None = None,
    ) -> None:
        self.hub = hub
        self.voice_lock = voice_lock  # scores each turn's voice; used only while the policy's voice lock is not off
        self._turn_check: SpeakerCheck | None = None  # handed from _listen to _handle straight away, never kept
        self._typed_trigger: str | None = None  # how the text that cut into listening arrived, if it did
        self.speed = SpeedLog()  # the last replies' step times, for "why are you slow?" and the phone Dashboard
        self._turn_what = "brain"
        self._turn_router_ms: int | None = None  # this turn's command router time, for the Turn timing line (#1962)
        self._router_targets: list[Target] | None = None  # the commands the router may pick (#926), built on first use
        self.actions = actions  # the action log "what did you do today?" reads; None = no such answer
        self.desktop_toasts_on = desktop_toasts  # Windows pop-ups for alerts; "turn off desktop notifications"
        self.screenshot_prefs = screenshot_prefs
        self.brain = brain
        self.synthesizer = synthesizer
        self.transcriber = transcriber
        self.mic = mic
        self.wake = wake
        self.follow_up_seconds = follow_up_seconds
        self.listen_timeout = listen_timeout
        self.jobs = jobs
        self.guest_heard_at: float | None = None  # time.time() of the last guest voice: keeps alert text off the TV
        self.on_guest: Callable[[], None] | None = None  # the TV board hides cards already up (#84)
        self.pause = pause if pause is not None else ToolPause()
        self.notes_source = notes_source  # mic, pc or both: read when the next meeting starts
        self.notes_running = lambda: False  # the notes worker replaces this while a meeting runs
        self.memory = memory
        self.opening = opening
        self.screens = screens if screens is not None else Screens("", ScreenPlan(None, ()), lambda *_: None)
        self.console = console  # "open console" / "hide console"; None where there is no window to move
        self.barge_in = barge_in  # keep the mic open while ARVEX talks, so the user can cut in
        self.self_state = self_state  # what ARVEX tells Claude about itself; kept up to date here
        self.skills = list(skills or [])  # voice commands from arvex/skills/, asked after the built-in ones
        self.skill_context = skill_context or SkillContext(hub=hub, memory=memory)
        self.skill_context.assistant = self
        # "Did you mean ...?" (#680): the heard_check skill owns the saved setting; None = never ask.
        self.heard_check: CheckSetting | None = next(
            (s.setting for s in self.skills if isinstance(getattr(s, "setting", None), CheckSetting)), None)
        self._corrected_from: str | None = None  # what ARVEX heard, when "no, ..." just corrected it (#683)
        self._heard_confidence: float | None = None  # of the last thing _listen returned; None for typed text
        self._turn_trigger = ""  # trigger of the exchange now running ("remote" = phone), for needs_speaker skills
        self._turn_id = ""  # id of the /api/ask caller waiting on the exchange now running; "" for every other turn
        self._turn_brief = False
        self._preview_opening = False  # play the new opening music once the reply about it is spoken
        self._sleep_in_words = False  # this exchange said "go to sleep" itself, not a tool or another ask
        self._sleep_requested = False  # go to sleep once the goodnight reply is spoken; reset each turn
        self._hide_requested = False  # "close all screens": sleep with every window closed, the face too
        self._hidden = False  # every window is closed until ARVEX wakes
        self._face_reopening = False  # woken from hidden: the face window is still opening
        # main.py sets these when ARVEX opens its own windows: close them all, and the startup sequence.
        self.close_windows: Callable[[], bool | None] | None = None  # True: they have exited (#1964)
        self.open_windows: Callable[..., None] | None = None  # wait_sand=False: no wake show sand to wait for
        self._screens_task: asyncio.Task | None = None  # the side screens replaying on waking
        self.notes_enabled = notes_enabled
        self.notes_local_only = notes_local_only  # read when a meeting stops, so a toggle mid-meeting still applies
        self.summary_model = summary_model
        self._last_meeting: tuple[MeetingSummary, str] | None = None  # the last summary and what was said of it
        self.notes_max_seconds = notes_max_seconds
        self.notes: NotesSession | None = None  # the open meeting-notes session, if any
        self.notes_runner_factory = notes_runner_factory  # None = a session only keeps its clocks (no transcript)
        self._notes_runner: NotesRunner | None = None
        self._notes_mic: RouterMicSource | None = None  # fed by _mic_router only while a runner exists
        self._notice_tasks: set[asyncio.Task] = set()
        self._clock = clock
        self.events: asyncio.Queue[Event] = asyncio.Queue()
        if controls is not None:  # arvex.tools.controls.ControlLink: Claude's tools for ARVEX's own controls
            controls.target = self

        self._init_audio(segmenter_config, own_voice, speaker_gate, self_state, echo, barge_config, wake)
        self._init_confirm(clock)

        hub.on_message(self._on_ui_message)
