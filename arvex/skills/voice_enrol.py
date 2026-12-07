"""Guided voice enrolment (#255): "ARVEX, learn my voice" opens a step-by-step screen on the face.

Dilshan reads six sentences. Each clip is recorded by the backend's own microphone path (never the browser),
checked locally, and kept in memory only. After the sixth the clips are joined and saved once with
`voiceid.enrol_audio`, so cancelling or crashing earlier leaves the old voiceprint alone. Then he says
"Hello ARVEX" and sees Strong, OK or Weak. The face only ever gets step numbers, result words and the verdict
word: never audio, scores or embeddings, and none of it is logged or sent to Claude.
See docs/design/voice-id.md and docs/VOICE_COMMANDS.md.

The screen's face and voice side is in `_voice_enrol_screen`, its steps in `_voice_enrol_steps`; their names
are re-exported here.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re

import numpy as np

from ..tools import Tier
from ..voiceid import QualityConfig, VoiceIdError
from . import Skill, SkillContext
from ._voice_enrol_screen import (  # noqa: F401  (re-exported: callers import them from here)
    _COMMANDS,
    _FILLER,
    COMMAND_WAIT_SECONDS,
    TRANSCRIBE_TIMEOUT,
    EnrolScreen,
    _Closed,
    _plain,
    _Step,
    spoken_action,
)
from ._voice_enrol_steps import (  # noqa: F401  (re-exported: callers import them from here)
    CLIP_GAP,
    CLIP_WAIT_SECONDS,
    EXTRA_SENTENCES,
    MAX_STEP_TRIES,
    MAX_TESTS,
    SAID_OK,
    SAID_STRONG,
    SAID_WEAK,
    SENTENCES,
    TEST_MIN_SPEECH_SECONDS,
    EnrolSteps,
    _consume,
)

log = logging.getLogger(__name__)

IDLE_SECONDS = 90.0  # nothing done for this long closes the screen, saving nothing

SAID_UNAVAILABLE = "Voice ID isn't set up on this PC, so I can't learn your voice right now."
SAID_NOTHING_SAVED = "Stopped. Nothing saved."
SAID_KEPT = "Stopped. Your voiceprint is saved."
SAID_FAILED = "Something went wrong, so I stopped. Your old voiceprint is unchanged."

_OPEN = re.compile(r"(?:learn|enrol|enroll) my voice")


class EnrolSession(EnrolSteps):
    """One run of the screen. All state is here and in memory; it ends with `close()`."""

    def __init__(self, hub, assistant, verifier, voice_dir, cfg: QualityConfig) -> None:
        self.hub, self.assistant, self.verifier, self.voice_dir, self.cfg = hub, assistant, verifier, voice_dir, cfg
        self.idle_seconds = IDLE_SECONDS
        self.actions: asyncio.Queue[_Step] = asyncio.Queue(maxsize=8)
        self.clips: list[np.ndarray] = []
        self.saved = False  # the voiceprint was written (so cancelling later keeps it)
        self.finished = False  # ran to the end; the face closes itself after "done"
        self._take_upload = False
        self._warm: asyncio.Task | None = None


class VoiceEnrolSkill(Skill):
    name = "voice_enrol"
    run_timeout = 3600.0  # the session ends itself: cancel, idle, or the face going away

    def __init__(self) -> None:
        self.cfg = QualityConfig()
        self.active: EnrolSession | None = None  # not `session`: that name is the guided-session hook

    def tier_for(self, request) -> Tier:
        return Tier.CONFIRM  # a new voiceprint changes who voice lock trusts, so it is for the owner only

    def setup(self, ctx: SkillContext) -> bool:
        from . import env_bool, env_float

        if not env_bool("ARVEX_VOICE_ENROL", True):
            return False
        self.cfg = QualityConfig(
            min_speech_rms=env_float("ARVEX_ENROL_MIN_SPEECH_RMS", QualityConfig.min_speech_rms),
            min_snr_db=env_float("ARVEX_ENROL_MIN_SNR_DB", QualityConfig.min_snr_db),
            min_clip_seconds=env_float("ARVEX_ENROL_MIN_CLIP_SECONDS", QualityConfig.min_clip_seconds),
            strong=env_float("ARVEX_VOICE_STRONG", QualityConfig.strong),
            ok=env_float("ARVEX_VOICE_OK", QualityConfig.ok),
        )
        if ctx.hub is not None:
            ctx.hub.on_message(self._on_message)
        return True

    def _on_message(self, message: dict) -> None:
        if message.get("type") == "enrol" and self.active is not None:
            self.active.face_action(message)

    def match(self, text: str) -> str | None:
        return "open" if _OPEN.fullmatch(_plain(text)) else None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if self.active is not None:
            return "The voice screen is already open."
        assistant, hub = ctx.assistant, ctx.hub
        own = getattr(assistant, "own_voice", None)
        verifier = getattr(own, "verifier", None)  # None without torch and speechbrain, or without a microphone
        voice_dir = getattr(own, "voice_dir", None)
        session = EnrolSession(hub, assistant, verifier, voice_dir, self.cfg)
        self.active = session
        line = SAID_NOTHING_SAVED
        try:
            if verifier is None or voice_dir is None:
                log.info("Voice enrolment unavailable: no torch/speechbrain or no microphone "
                         "(docs/VOICE_SETUP.md, step 1)")
                return SAID_UNAVAILABLE  # said, not a popup: it's optional, and nothing here needs a click
            hub.enrol_upload = session.accept_upload
            line = await session.run()
            await session.send("done")
            session.finished = True
        except _Closed as closed:
            log.info("Voice enrolment %s", "cancelled" if closed.reason == "cancel" else f"closed ({closed.reason})")
            line = SAID_KEPT if session.saved else SAID_NOTHING_SAVED
        except VoiceIdError as exc:
            await session.send("error", message=str(exc))
            line = str(exc)
            await session.wait_close()
        except asyncio.CancelledError:  # the kill switch or a new trigger: nothing more is saved
            raise
        except Exception:
            log.exception("Voice enrolment failed")
            await session.send("error", message=SAID_FAILED)
            line = SAID_FAILED
            await session.wait_close()
        finally:
            hub.enrol_upload = None
            self.active = None
            session.stop_warming()
            if not session.finished:
                with contextlib.suppress(Exception):
                    await session.send("closed")
            await session.show_state("thinking")  # the line is spoken next
        return line
