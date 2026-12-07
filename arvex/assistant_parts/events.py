"""One exchange from the event that started it, with its follow-ups and cut-ins (#1854, stage 6 of #1630).

`TURN_FALLBACK` and `MAX_BARGE_TURNS` live on `arvex.assistant` and are read through `_assistant()` at run time,
so a test that patches them there still reaches this code.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..commands import is_stop_command, notes_command, stop_command
from ..heard import Checked, said_instead
from ..notes.session import END_STOPPED
from ..skills import find_session
from ..tools.base import Tier
from .helpers import _assistant
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class EventsMixin:
    """`Assistant` methods that run one exchange and tell skills about corrections."""

    async def _handle(self, event: Event) -> Event | None:
        """Run one exchange (plus follow-ups). Returns an event that interrupted it, if any."""
        self._turn_id = event.turn if event.kind == "ask" else ""
        self._turn_brief = event.brief and bool(self._turn_id)
        turn = self._turn_id
        try:
            return await self._handle_event(event)
        finally:
            if turn:  # an error, a cut-in or a stop never leaves the /api/ask caller waiting
                self.hub.turns.finish(turn, _assistant().TURN_FALLBACK)
            self._turn_id, self._turn_brief = "", False
            guest_history = getattr(self.brain, "guest_history", None)
            if guest_history:
                guest_history.clear()  # a guest's words are forgotten when the exchange ends (#132)

    async def _handle_event(self, event: Event) -> Event | None:
        # A pause left by an earlier listen with no turn (a filler, an echo) never times this one (#2004).
        self._heard_at = self._transcribed_at = None
        if event.kind in ("listen", "wake", "ask"):
            self._last_heard = time.monotonic()
            self._turn_trigger, self._sleep_in_words = event.trigger, False
        if event.kind == "notes_end":
            return await self._end_notes(event.text)
        if event.kind == "notes":
            return await (self._end_notes(END_STOPPED) if self.notes is not None else self._start_notes(""))
        if self.notes is not None:
            return await self._handle_in_notes(event)
        if event.kind in ("ask", "wake") and event.text:
            text, confidence = event.text, event.confidence
            if event.kind == "wake" and text.strip(" .!?,").lower() == "stop":
                text = "arvex stop"  # "ARVEX, stop" is the kill switch; the wake word was already removed
            speaker = self._event_check(event)
        else:
            text = await self._listen(self.listen_timeout, trigger="hotkey" if event.kind == "listen" else "wake")
            confidence = self._heard_confidence
            speaker = self._take_check()
        barges = 0
        previous: tuple[str, float | None] | None = None  # the last turn's words and confidence, for "no, I said ..."
        follow_up = False  # `text` came from the follow-up listen
        stops_asked = False  # the barge-in branch already asked the stops about `text`: never send one twice
        while text:
            # A stop for something physical (the desk, #1664) goes first: never behind the heard check's question.
            if not stops_asked and (stopped := await self._stopped_first(text)) is not None:
                return await self._say(stopped)
            stops_asked = False
            instead = said_instead(text) if follow_up and previous and previous[1] is not None else None
            # The one gate for every way in (hotkey, wake plus command, follow-up, barge-in), before routing.
            checked = await self._check_heard(text, confidence)
            if not isinstance(checked, Checked):
                if checked is not None and checked.kind == "stop":
                    await self._urgent_stop(None)  # Esc or "stop" in answer to the read-back
                return None if checked is None or checked.kind == "stop" else checked
            if checked.speaker is not None:  # the words came from a spoken correction: judge that voice
                speaker = checked.speaker
            if self._corrected_from is not None:
                await self._corrected(self._corrected_from, checked.text)
            elif instead is not None:
                await self._corrected(previous[0], instead)
            previous, follow_up = (checked.text, confidence), False
            text = checked.text
            # A guest voice skips every local command, skill and session: nothing personal can leak (#132).
            # Stop commands stay the same for everyone.
            guest = (not (is_stop_command(text) or stop_command(text) == "stop")
                     and await self._guest_turn(speaker))
            if guest:
                await self._log_guest_turn(speaker)
            else:
                notes_request = notes_command(text)
                if notes_request is not None:
                    return await self._notes_request(*notes_request)
                guided = find_session(self.skills, self.skill_context, text)
                if guided is not None:
                    held = await self._locked_line(guided.tier, speaker) if guided.tier is not Tier.SAFE else None
                    if held:
                        return await self._say(held)
                    return await self._run_session(guided)
            interrupted = await self._respond(text, limits=checked, speaker=speaker, guest=guest)
            if not guest:
                self._after_turn(text, interrupted)
            if interrupted is not None and interrupted.kind == "barge":
                barges += 1
                if barges > _assistant().MAX_BARGE_TURNS:
                    log.warning("Cut off %d times in a row; going idle in case it's ARVEX's own echo.", barges)
                    return None
                # The user talked over ARVEX: what they say is the next turn, unless it was just "stop".
                heard = await self._hear(self.listen_timeout, barge_in=True)
                text, confidence, speaker = heard.text, self._heard_confidence, self._take_check()
                if text and (stopped := await self._stopped_first(text)) is not None:
                    log.info("After barge-in: stopped the desk")
                    return await self._say(stopped)
                # One line for every outcome, so a quiet ARVEX after a cut-in can be explained (#920).
                # The face goes back to idle when the turn returns: _wait_for_activation sets it.
                log.info("After barge-in: %s", "stopped" if is_stop_command(text) else heard.reason or "turn")
                if is_stop_command(text):
                    return None
                stops_asked = True
                continue
            if interrupted is not None and interrupted.kind == "wake" and is_stop_command(interrupted.text):
                stopped = await self._urgent_stop(interrupted.text)  # and the desk, just after a desk command
                return await self._say(stopped) if stopped is not None else None  # else it just stops talking
            if interrupted is not None:
                return None if interrupted.kind == "stop" else interrupted
            if self._sleep_requested:
                self._sleep_requested = False
                return await self._sleep()
            if self._turn_id or self._turn_trigger == "remote" or not (self.follow_up_seconds > 0 and self.can_listen):
                break  # nobody is at the PC for /api/ask or a phone turn; the phone does its own follow-up (#1970)
            barges = 0
            interrupted, new_text = await self._ask_skill_question()
            if interrupted is not None:
                return None if interrupted.kind == "stop" else interrupted
            if new_text:  # the answer was a new request: it is the next turn
                text, confidence = new_text, self._heard_confidence
                speaker = self._take_check()  # the answer was heard by _listen, so its check is waiting
                continue
            text = await self._listen(self.follow_up_seconds, follow_up=True)
            confidence, follow_up = self._heard_confidence, True
            speaker = self._take_check()  # each follow-up is checked on its own audio, never on the last turn's
        return None

    async def _corrected(self, heard: str, meant: str) -> None:
        """Tell the skills that keep a note of mishears (#683). One that fails or hangs never breaks the turn."""
        for skill in self.skills:
            hook = getattr(skill, "on_correction", None)
            if hook is None:
                continue
            try:
                await asyncio.wait_for(hook(heard, meant), 1.0)
            except asyncio.TimeoutError:
                log.warning("Skill %s took too long to note a correction", skill.name)
            except Exception as exc:  # the words may be in the message, so only the type is logged
                log.warning("Skill %s couldn't note a correction (%s)", skill.name, type(exc).__name__)
