"""Start-up helpers `Assistant.__init__` calls: the audio set-up and the turn and confirmation state (#1853, stage 5
of #1630).

The lines are the ones `__init__` held, in the same order, so every attribute is still set in the same sequence.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

import numpy as np

from ..audio import BargeInDetector, NoiseFloor, SegmenterConfig, SpeechSegmenter
from ..confirm import SpokenConfirmer
from ..levels import LevelFeed
from ..media import NoMedia, make_probe
from ..ownvoice import OwnVoiceFilter
from ..speakergate import SpeakerGate
from ..tvduck import TvDuck
from .confirm_io import _ConfirmIO
from .constants import OFF
from .types import Event

if TYPE_CHECKING:
    from ..audio import BargeInConfig
    from ..echo import EchoCanceller
    from ..selfstate import SelfState
    from ..wake import WakeWordMatcher


class SetupMixin:
    """`Assistant.__init__` helpers; they hold no state of their own."""

    def _init_audio(
        self,
        segmenter_config: SegmenterConfig | None,
        own_voice: OwnVoiceFilter | None,
        speaker_gate: SpeakerGate | None,
        self_state: SelfState | None,
        echo: EchoCanceller | None,
        barge_config: BargeInConfig | None,
        wake: WakeWordMatcher | None,
    ) -> None:
        """The mic's noise floor and segmenters, own-voice and speaker gates, TV duck, echo, barge-in and mic state."""
        config = segmenter_config or SegmenterConfig()
        noise = NoiseFloor(config)  # one mic, one room: what the wake listener learns, listening uses too
        self._noise = noise
        self._wake_segmenter = SpeechSegmenter(config, noise)
        self._listen_segmenter = SpeechSegmenter(config, noise)
        self.own_voice = own_voice or OwnVoiceFilter()  # drops what the mic hears of ARVEX itself (#252)
        self.speaker_gate = speaker_gate or SpeakerGate()  # drops voices nobody enrolled (#253)
        # Turn the show down while we talk (#85): the tv_duck skill owns it; None = never duck.
        self.tv_duck: TvDuck | None = next(
            (s.duck for s in self.skills if isinstance(getattr(s, "duck", None), TvDuck)), None)
        if self.tv_duck is not None:
            if self.tv_duck.probe is None:  # the speaker gate's probe when it has a real one, else one of its own
                media = self.speaker_gate.media
                self.tv_duck.probe = media if not isinstance(media, NoMedia) else make_probe(
                    lambda: self.own_voice.in_window(self.own_voice.now(), self.own_voice.now()))
            if self_state is not None:
                self_state.tv_duck = self.tv_duck.on
        self.echo = echo  # takes ARVEX's own voice (and anything else the PC plays) out of the mic (#526)
        self._barge = BargeInDetector(noise, barge_config)  # set _barge.voice_check for voice ID (#252)
        self._plain_barge_config = self._barge.config
        if barge_config is None and echo is not None:
            self.use_echo_barge_config()
        self._barged = False
        self._stop_heard = False  # the last listen ended on the Stop hotkey or button
        self._mic_stalled = False  # the last listen ended because the mic stopped sending frames mid-speech
        self._barge_backlog: list[np.ndarray] = []  # heard after the barge-in, before listening took over
        # The face says when a clip really starts playing (it fetches and decodes it first, which takes a
        # while on a busy PC): until then the mic holds only the room, so barge-in waits for it (#764).
        self._face_reports_playing = False
        self._clip_playing = True
        self._heard_reply: list[str] = []  # sentences of the current reply that started playing
        self._turn_reply = ""  # the whole reply of the last turn that finished, for Skill.after_turn
        self._mode = OFF
        self._listen_future: asyncio.Future | None = None
        self._listen_deadline = 0.0
        self._wake_busy = False
        # Heard while a wake check ran: checked next, not dropped. Only the newest is kept: a wake is one word.
        self._wake_waiting: np.ndarray | None = None
        self._asleep = False  # while asleep a lone, roughly-heard "Arvex" is enough to wake it
        self._wake_on = wake is not None  # "go quiet" turns it off for this run only
        self._frame_count = 0
        self._ignore_mic_until = 0.0
        # HQ's live mic and echo chart (#923): numbers only, and nothing at all while nobody watches
        self.levels = LevelFeed(self._level_readings, lambda: self.hub.state)
        self._init_quick(self_state)  # quick listening (#1980): the saved switch, and Claude's feature line

    def _init_confirm(self, clock: Callable[[], float]) -> None:
        """The turn timing, the turn lock alerts wait on, and the spoken confirmation (#48)."""
        self._heard_at: float | None = None  # when the user's last utterance ended, for the turn timing log
        self._transcribed_at: float | None = None
        self._tasks: list[asyncio.Task] = []
        self._last_heard: float | None = None  # when the user last woke or typed to ARVEX (the "at the PC" signal)
        self._turn_lock = asyncio.Lock()  # held during a conversation, so alerts never cut into a reply
        self._says_waiting = 0
        # Spoken confirmation (#48): while a question is pending, hotkey, click, Escape and typed text
        # go to this queue instead of cutting the reply short; it is the only place they are read.
        self._confirm_events: asyncio.Queue[Event] | None = None
        self._question_started = False  # the question's own audio has begun; a tap counts only after that
        self._speak_inline: Callable[[str, asyncio.Future], None] | None = None  # queues a line in the reply
        self._flush_reply: Callable[[], None] | None = None  # speaks what the reply still holds back
        self.confirmer = SpokenConfirmer(_ConfirmIO(self), clock=clock, on_event=self._tell_confirmation,
                                         lock_on=lambda: self._lock_mode() != "off",
                                         on_lock_refused=self._log_lock_refused_yes)
