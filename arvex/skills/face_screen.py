""""Move to screen 2" and "which screen are you on?" (#237), answered by ARVEX itself with no call to Claude.

Screens are numbered like Windows Settings (ARVEX_SCREEN_NUMBERS). A move closes ARVEX's windows, opens the face
again on that screen and is remembered in data/screens.json (#236). Without a face window, it is only saved.

The TV (#82) is one more screen. "Go to the TV" moves the face to the screen nicknamed `tv`, from "screen 5 is the
TV" (saved in data/screens.json) or ARVEX_MONITOR_NAMES; every move reads the screens again, so a TV connected
after start-up is found. "Come back" (only while the face is on the TV) returns it to its earlier screen.

By place or nickname (#1964): "move your face to the top screen" uses `screen_by_name()`; a word that fits no
screen, or several, moves nothing. The face reopens in a task (_face_reopen.py); the reply waits, bounded, for it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

from ..monitors import Monitor, list_monitors, nicknames, parse_names, renumber, screen_by_name, which_screens
from ..screens import SAVED_FILE, load_saved_tv, parse_order, save_choice
from ..tvboard import board_of, configured_tv
from . import Skill, SkillContext
from ._face_reopen import EXITED_PAUSE, FaceReopen
from ._face_screen_text import (  # noqa: F401 - SAID_* are imported from here by callers and tests
    BACK,
    SAID_NO_SCREENS,
    SAID_ON_TV,
    SAID_ROUTE_FACE,
    SAID_TV_ALREADY,
    SAID_TV_MISSING,
    SAID_TV_UNKNOWN,
    TV_NAME,
    plain,
    request_in,
)
from .room_show import joined_show_on

log = logging.getLogger(__name__)

REOPEN_PAUSE = 1.0  # lets the browser let go of its profile before the face opens again


class FaceScreenSkill(Skill):
    name = "face_screen"

    def __init__(self, read_monitors: Callable[[], list[Monitor]] | None = None) -> None:
        self._read_monitors = read_monitors  # the screens as they are now; None = the start-up layout
        self._ctx: SkillContext | None = None
        self._env_tv: int | None = None  # ARVEX_MONITOR_NAMES' `tv`
        self._spoken_tv: int | None = None  # "screen 5 is the TV": beats the env value
        self._saved: Path | None = None  # data/screens.json, where the spoken TV is kept
        self._back: int | None = None  # the screen the face was on before it went to the TV
        self._names_text = ""  # ARVEX_MONITOR_NAMES as written
        self._nicknames: set[str] = set()  # its nicknames in plain_name form, but not the TV's: for match()
        self._reopen = FaceReopen()  # the face opening again on its new screen

    def setup(self, ctx: SkillContext) -> bool:
        self._ctx = ctx
        settings = ctx.settings
        self._env_tv = configured_tv(settings)
        self._names_text = str(getattr(settings, "monitor_names", "") or "")
        self._nicknames = nicknames(self._names_text) - {TV_NAME}
        db_path = getattr(settings, "db_path", None)
        self._saved = Path(db_path).parent / SAVED_FILE if db_path else None
        self._spoken_tv = load_saved_tv(self._saved)
        if self._read_monitors is None:
            order = parse_order(str(getattr(settings, "screen_numbers", "") or ""))
            self._read_monitors = lambda: renumber(list_monitors(), order)  # read fresh: a TV comes and goes
        return True

    @property
    def tv(self) -> int | None:
        """The TV's screen number, or None when nobody has said which it is."""
        return self._spoken_tv if self._spoken_tv is not None else self._env_tv

    def _face_on_tv(self, screens: object) -> bool:
        face = getattr(getattr(screens, "plan", None), "face", None)
        return face is not None and self.tv is not None and face.number == self.tv

    def match(self, text: str) -> str | tuple[str, int] | tuple[str, str] | None:
        t = plain(text)
        if (request := request_in(t, self._nicknames)) is not None:
            return request
        # "Come back" is only ours while the face is on the TV; otherwise it is left for other commands.
        assistant = self._ctx.assistant if self._ctx is not None else None
        if BACK.fullmatch(t) and self._face_on_tv(getattr(assistant, "screens", None)):
            return "back"
        return None

    async def run(self, ctx: SkillContext, request: str | tuple[str, int] | tuple[str, str]) -> str:
        screens = getattr(ctx.assistant, "screens", None)
        if screens is None:
            return SAID_NO_SCREENS
        if request == "which":
            if self._face_on_tv(screens):
                return SAID_ON_TV
            return screens.which_face(parse_names(self._names_text, list(screens.plan.monitors)))
        if isinstance(request, tuple) and request[0] == "place":
            return await self._to_place(ctx, screens, str(request[1]))
        if isinstance(request, tuple) and request[0] == "name_tv":
            return await self._name_tv(ctx, screens, request[1])
        if request == "tv":
            return await self._to_tv(ctx, screens)
        if request == "back":
            return await self._come_back(ctx, screens)
        return await self._move(ctx, screens, int(request[1]), await self._monitors(screens))

    async def _to_place(self, ctx: SkillContext, screens, word: str) -> str:
        """"Move your face to the top screen": the screen that word fits now, said back in Dilshan's words."""
        started, monitors = time.monotonic(), await self._monitors(screens)
        names = parse_names(self._names_text, monitors)
        target = screen_by_name(monitors, names, word)
        if target is None:  # no screen there, or several ("top" with two top screens)
            return which_screens(monitors, names)
        return await self._move(ctx, screens, target.number, monitors, place=f"the {word} screen", started=started)

    async def moved(self) -> None:
        """Wait (bounded) until the face has opened again after the last move. The next move and "close all
        screens" (`_sleep`) wait for it too, so the face never opens after the close."""
        await self._reopen.settled()

    async def close(self) -> None:
        self._reopen.cancel()  # shutdown: no face opens while ARVEX is closing

    async def _name_tv(self, ctx: SkillContext, screens, number: int) -> str:
        self._spoken_tv = number
        await asyncio.to_thread(save_choice, self._saved, tv=number)
        log.info("Screen %d is the TV (saved for next time).", number)
        board = board_of(ctx.notifier)
        if board is not None:
            await board.refresh(force=True)  # alerts go to the new TV straight away, not after the 30 s cache
        if not any(m.number == number for m in await self._monitors(screens)):
            return f"Saved. Screen {number} isn't connected right now, so I'll use it once it is."
        return f"Got it, screen {number} is the TV."

    async def _to_tv(self, ctx: SkillContext, screens) -> str:
        tv = self.tv
        if tv is None:
            return SAID_TV_UNKNOWN
        monitors = await self._monitors(screens)
        if not any(m.number == tv for m in monitors):
            return SAID_TV_MISSING
        if self._face_on_tv(screens):
            return SAID_TV_ALREADY
        return await self._move(ctx, screens, tv, monitors)

    async def _come_back(self, ctx: SkillContext, screens) -> str:
        monitors = await self._monitors(screens)
        if not monitors:
            return SAID_NO_SCREENS
        target = next((m for m in monitors if m.number == self._back), None)
        if target is None:  # that screen is gone, or ARVEX started on the TV: the main display
            target = next((m for m in monitors if m.primary), monitors[0])
        return await self._move(ctx, screens, target.number, monitors)

    async def _monitors(self, screens) -> list[Monitor]:
        """The screens as they are now, or the start-up layout when they can't be read."""
        if self._read_monitors is not None:
            try:
                fresh = await asyncio.to_thread(self._read_monitors)
            except Exception as exc:  # noqa: BLE001 - a failed read keeps the start-up layout
                log.warning("Couldn't read the screens again (%s); using the start-up layout.", type(exc).__name__)
            else:
                if fresh:
                    return list(fresh)
        return list(screens.plan.monitors)

    async def _move(self, ctx: SkillContext, screens, number: int, monitors: list[Monitor],
                    place: str | None = None, started: float | None = None) -> str:
        """Move the face to screen `number`, said back as `place` ("the top screen") once the new face is there."""
        started = time.monotonic() if started is None else started
        if getattr(screens, "route_face", ""):  # the joined wake show's route placed the face at start (#1961)
            if joined_show_on(os.environ):
                return SAID_ROUTE_FACE
            screens.route_face = ""  # the show was switched off since: the face goes where it's asked
        await self.moved()  # a move still opening the face finishes first
        before = screens.plan.face.number if screens.plan.face is not None else None
        said = await asyncio.to_thread(screens.move_face, number, monitors)
        if said is not None:
            return f"I'm already on {place}." if place is not None and before == number else said
        to_tv = number == self.tv
        if to_tv:
            self._back = before
        place = place or ("the TV" if to_tv else f"screen {number}")
        close = getattr(ctx.assistant, "close_windows", None)
        reopen = getattr(ctx.assistant, "open_windows", None)
        if not callable(close) or not callable(reopen):
            return f"Saved. I'll open on {place} next time."
        try:
            exited = await asyncio.to_thread(close)
        except Exception as exc:  # noqa: BLE001 - the choice is saved either way
            log.warning("Couldn't move the face window (%s)", type(exc).__name__)
            return f"I couldn't move my window, but I'll open on {place} next time."
        self._reopen.start(reopen, close, EXITED_PAUSE if exited is True else REOPEN_PAUSE, number, started)
        await self._reopen.face_back(ctx.hub)  # the face plays ARVEX's voice: without it the reply goes unheard
        return f"Moving to {place}."
