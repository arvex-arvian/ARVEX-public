"""`Assistant._own_command`: ARVEX's own answer to a command it handles itself, moved out of `_reply` (#1870, part
of #1630). The commands are checked in the same order as before; `_reply` still runs the skills, jobs, routing and
the brain after them.

`WHICH_CLONE` and `WHICH_STOCK` live on `arvex.assistant` and are read through `_assistant()` at run time: only the
assistant and main may import `arvex.voiceclone` (test_voiceclone).
"""

from __future__ import annotations

import logging

from ..commands import (
    SEARCH_OFF_REPLY,
    SEARCH_ON_REPLY,
    actions_command,
    console_command,
    desktop_toasts_command,
    face_command,
    interruptions_command,
    meeting_recap_question,
    memory_command,
    notes_local_only_command,
    notes_source_command,
    preset_command,
    screenshot_command,
    screenshot_reply,
    sleep_command,
    stop_command,
    summary_command,
    voice_command,
    voice_question,
    wake_command,
    web_search_command,
)
from ..commands_quick import quick_listening_command
from ..notes.messages import NO_RECAP, SOURCE_BUSY, SOURCE_REPLIES
from ..opening import opening_command
from ..screens import screens_command
from ..tools.base import Tier
from ..voiceid import SpeakerCheck
from .helpers import _assistant

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class OwnCommandsMixin:
    """`Assistant._own_command` and nothing else."""

    async def _own_command(self, text: str, speaker: SpeakerCheck | None) -> str | None:
        """ARVEX's own line for a command it handles itself, or None when `text` is none of them.

        Any line, even an empty one, ends the turn: `_reply` checks the result with `is not None`.
        """
        interruptions = interruptions_command(text)
        if interruptions is not None:
            log.info("Interruptions command: %s", "on" if interruptions else "off")
            return await self.control_interruptions(interruptions)
        voice = voice_command(text) if hasattr(self.synthesizer, "use") else None
        if voice is not None:
            log.info("Voice command: %s", voice)
            return await self.control_voice("own" if voice == "clone" else "normal")
        wake_request = wake_command(text)
        if wake_request is not None:
            log.info("Wake command: %s", wake_request)
            return self._set_wake(wake_request == "on")
        toasts_request = desktop_toasts_command(text)
        if toasts_request is not None:
            log.info("Desktop notifications command: %s", toasts_request)
            return self._set_desktop_toasts(toasts_request == "on")
        preset_request = preset_command(text) if hasattr(self.synthesizer, "use_preset") else None
        if preset_request is not None:
            log.info("Voice preset command: %s", preset_request)
            return await self.control_voice(preset_request)
        if hasattr(self.synthesizer, "use") and voice_question(text):
            describe = getattr(self.synthesizer, "describe", None)
            if describe is not None:
                return describe()
            else:
                return _assistant().WHICH_CLONE if getattr(self.synthesizer, "engine", "edge") == "clone" \
                    else _assistant().WHICH_STOCK
        local_only = notes_local_only_command(text)
        if local_only is not None:
            return self._set_notes_local_only(local_only)
        if meeting_recap_question(text):
            return self._last_meeting[1] if self._last_meeting is not None else NO_RECAP
        notes_source = notes_source_command(text)
        if notes_source is not None:
            if self.notes_running():
                return SOURCE_BUSY  # the source is fixed for a running meeting
            else:
                self.notes_source = notes_source  # for the next meeting only
                log.info("Meeting notes source for the next meeting: %s", notes_source)
                return SOURCE_REPLIES[notes_source]
        wipe = memory_command(text)
        if wipe is not None and wipe[0] == "forget_all" and (held := await self._locked_line(Tier.CONFIRM, speaker)):
            return held
        answer = await self._memory_answer(text)
        if answer is not None:
            return answer
        if sleep_command(text):
            log.info("Sleep command")
            self._sleep_in_words = True
            return await self.control_sleep()
        opening_request = opening_command(text) if self.opening is not None else None
        if opening_request is not None:
            log.info("Opening music command: %s", opening_request)
            return await self.control_opening(opening_request)
        console_request = console_command(text) if self.console is not None else None
        if console_request is not None:
            log.info("Console command: %s", console_request)
            return await self.control_console(console_request)
        screens_request = screens_command(text)
        if screens_request is not None:
            log.info("Screens command: %s", screens_request)
            return await self.control_screens(screens_request)
        design = face_command(text)
        if design is not None:
            log.info("Face command: %s", design)
            return await self.control_face(design)
        quick_request = quick_listening_command(text)
        if quick_request is not None:
            log.info("Quick listening command: %s", "on" if quick_request else "off")
            return self._switch_quick(quick_request)
        enabled = web_search_command(text)
        if enabled is not None:
            log.info("Web search command: %s", "on" if enabled else "off")
            await self._set_web_search(enabled)
            return SEARCH_ON_REPLY if enabled else SEARCH_OFF_REPLY
        switch = stop_command(text)
        if switch is not None:
            # "stop" is never locked; turning tools back on is.
            if switch == "resume" and (held := await self._locked_line(Tier.CONFIRM, speaker)):
                return held
            return await self._kill_switch(switch)
        shots = screenshot_command(text) if self.screenshot_prefs is not None else None
        if shots is not None:
            if shots != "ask":
                self.screenshot_prefs.save = shots == "on"
                log.info("Saving screenshots: %s", "on" if self.screenshot_prefs.save else "off")
            return screenshot_reply(shots, self.screenshot_prefs.save)
        notes_action = summary_command(text)
        if notes_action is not None:
            if notes_action == "forget" and (held := await self._locked_line(Tier.CONFIRM, speaker)):
                return held
            log.info("Chat notes command: %s", notes_action)
            return await self.brain.handle_summary_command(notes_action)
        if self.actions is not None and actions_command(text):
            log.info("Action summary command")
            return await self.actions.summary_today()
        return None
