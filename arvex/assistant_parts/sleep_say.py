"""Going to sleep, ARVEX's own lines, dropping a turn, guided sessions and a skill's question (#1855, stage 7 of
#1630)."""

from __future__ import annotations

import asyncio
import logging

from ..commands import is_stop_command, wake_up_command
from ..heard import Verdict, judge, read_answer
from ..hub import IDLE, SLEEPING
from ..skills import SKILL_FAILED, Session, find_skill
from ..skills._desk_wake import desk_auto_of
from ..skills._show_desk_rules import sleeping_may_move, waking_may_move
from ..skills._show_room import room_show_of
from .constants import OFF, WAKE
from .helpers import _log_screens_failure
from .session_io import _SessionIO
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class SleepSayMixin:
    """`Assistant` methods that put ARVEX to sleep and speak its own short lines."""

    async def _sleep(self) -> Event:
        """Dim the face and ignore everything but the wake word, hotkey, a click or typing; return what woke it."""
        log.info("Going to sleep")
        await self._tv_duck_call("restore")  # the turn that woke ARVEX ends here, not when it wakes again (#85)
        await self.hub.set_state(SLEEPING)  # the side screens dim with the face (web/screen.js)
        show = room_show_of(self.skills)
        if show is not None:
            show.sleep(sleeping_may_move(self._turn_trigger, self._sleep_in_words))  # in the background (#1719)
        desk = desk_auto_of(self.skills)
        if desk is not None and self._turn_trigger not in ("remote", "internal"):
            desk.sleep()  # the desk to its sitting preset, if switched on: a background task (#1666)
        self._set_mode(WAKE if self.wake is not None and self._wake_on else OFF)  # "go quiet" holds while asleep
        if self._hide_requested and self.close_windows is not None:
            self._hide_requested = False
            if self._screens_task is not None and not self._screens_task.done():
                await asyncio.wait({self._screens_task})  # windows still opening would open after the close
            for skill in self.skills:  # a face still opening after "move to screen 2" (#1964), bounded
                settled = getattr(skill, "moved", None) if getattr(skill, "name", "") == "face_screen" else None
                if settled is not None:
                    await settled()
            await asyncio.to_thread(self.screens.close)
            await asyncio.to_thread(self.close_windows)  # the face too; ARVEX keeps listening for its name
            self.hub.sand = None  # the windows opened on waking get their sand in their address
            self._hidden = True
        self._asleep = True
        try:
            while True:
                event = await self.events.get()
                if event.kind != "stop":  # Esc while asleep doesn't wake it
                    break
        finally:
            self._asleep = False
        log.info("Waking up")
        self._set_mode(OFF)
        if show is not None:
            show.wake("wake", waking_may_move(event.trigger, event.text))  # "ARVEX, stop" never lifts the desk
        if desk is not None and event.trigger != "remote" and waking_may_move(event.trigger, event.text):
            desk.rise()  # the desk to its standing preset, if switched on (#1666)
        if self._hidden:
            # Every window was closed: open them again with the startup sequence, in the background
            # so ARVEX listens straight away.
            self._hidden = False
            await self.hub.set_state(IDLE)
            self._screens_task = asyncio.create_task(asyncio.to_thread(self.open_windows))
            self._screens_task.add_done_callback(_log_screens_failure)
            self._face_reopening = True  # the first reply waits for the face, which plays ARVEX's voice
        elif self.screens.all:
            # The sand sweeps the side screens again and flows into the face, which forms as it
            # arrives. No opening music here: ARVEX listens straight away, and music would only
            # delay that and be heard by the mic. The side screens stayed open (dimmed), so
            # nothing reopens and waking is quick.
            await self.hub.set_state(IDLE, "waking-sand")
            if show is None or not show.replaces_side_screens:  # the room show plays the sand itself (#1719)
                self._screens_task = asyncio.create_task(self._replay_screens())
                self._screens_task.add_done_callback(_log_screens_failure)
        else:
            await self.hub.set_state(IDLE, "waking")  # the face forms again, like at launch
        # "Arvex, wake up" (said or typed) just wakes it and listens. A skill that takes the words gets them:
        # "I'm back" while Meetingport covers him (#1473).
        if event.kind in ("wake", "ask") and wake_up_command(event.text) and not find_skill(self.skills, event.text):
            return Event("wake")
        return event

    async def _ask_skill_question(self) -> tuple[Event | None, str]:
        """Ask the one yes/no question a skill has waiting, after the turn's reply (#683).

        Returns the event that cut in, if any, and the text of a new request given as the answer. Only a clear,
        confident "yes" counts as yes: anything else is a no, because the skills' questions change things.
        """
        busy = " ".join(self._heard_reply).rstrip().endswith("?")
        question = None
        for skill in self.skills:
            take = getattr(skill, "take_question", None)
            question = take(busy) if take is not None else None
            if question is not None:
                break
        if question is None:
            return None, ""
        if question.line:
            interrupted = await self._say(question.line)
            if interrupted is not None:
                return interrupted, ""
        answer = await self._listen(self.follow_up_seconds, follow_up=True)
        confidence = self._heard_confidence
        yes, new_text = False, ""
        guest_answer = await self._guest_turn(self._turn_check)  # peeked: the main loop takes the check itself
        if answer and not is_stop_command(answer):
            kind, rest = read_answer(answer)
            if kind == "yes":  # a guest's "yes" never answers the owner's question (#132)
                yes = not guest_answer and judge(answer, confidence, self.heard_check) is Verdict.ACT
            elif kind == "new":
                new_text = rest
        try:
            line = await asyncio.wait_for(question.answer(yes), 5.0)
        except Exception as exc:  # includes the timeout; never the words
            log.warning("A skill's question failed (%s)", type(exc).__name__)
            line = ""
        if new_text or not line:
            return None, new_text
        return await self._say(line), ""

    async def _drop(self, line: str) -> Event | None:
        """Say `line`, and drop the turn (nothing runs). The event that cut in, if any."""
        interrupted = await self._say(line)
        return None if interrupted is not None and interrupted.kind == "stop" else interrupted

    async def _say(self, line: str) -> Event | None:
        """Speak one of ARVEX's own lines (never sent to Claude). Returns the event that cut in, if any."""
        interrupted = await self._respond("", line)
        return None if interrupted is not None and interrupted.kind == "stop" else interrupted

    async def _run_session(self, session: Session) -> Event | None:
        """Run a skill's guided session, then say its closing line. Returns the event that cut in, if any."""
        io = _SessionIO(self)
        closing = ""
        try:
            closing = await asyncio.wait_for(session.run(io), session.max_seconds)
        except asyncio.TimeoutError:
            log.warning("A guided session ran longer than %.0f s; ended", session.max_seconds)
        except Exception:
            log.exception("A guided session failed")
            closing = SKILL_FAILED
        finally:
            self._set_mode(OFF)
            await self.hub.show_guide(None)
        interrupted = await self._say(closing) if closing else None
        if not closing:
            await self.hub.set_state(IDLE)
        return io.event or interrupted
