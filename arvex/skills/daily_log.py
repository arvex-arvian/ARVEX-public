"""The daily log by voice (#1120): switch it on (after a yes), search it, delete a day or all of it.

The log itself lives in `arvex/daylog.py`. This skill is the voice side and the one write point: once each
owner turn is spoken, `after_turn` queues it on the memory worker, so the voice never waits. Guest turns,
ARVEX's own lines and the log's own commands are never kept. Search results are spoken and shown on the
memory page; they never go to Claude. `ARVEX_DAILY_LOG_DAYS` (default 90) sets how long rows are kept.

Split (#1751): the background housekeeping and the search live in `_daily_log_work.py`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from collections.abc import Callable

from ..daylog import (
    DEFAULT_KEEP_DAYS,
    SAID_DAYLOG_ALREADY_OFF,
    SAID_DAYLOG_ALREADY_ON,
    SAID_DAYLOG_ASK,
    SAID_DAYLOG_AT_PC,
    SAID_DAYLOG_EMPTY,
    SAID_DAYLOG_FAILED,
    SAID_DAYLOG_FORGOT_DAY,
    SAID_DAYLOG_NONE_DAY,
    SAID_DAYLOG_OFF,
    SAID_DAYLOG_ON,
    SAID_DAYLOG_WIPE_ASK,
    SAID_DAYLOG_WIPED,
    SAID_DAYLOG_WIPED_STILL_ON,
    DayLog,
    keep_days,
    log_command,
    parse_day,
    split_search,
    spoken_day,
)
from ..memory import SAID_WIPE_CANCELLED, WIPE_ARMED_SECONDS, is_wipe_confirm
from ..tools import Tier
from . import Skill, SkillContext, Turn, env_int
from ._daily_log_consent import DailyLogConsent
from ._daily_log_work import DailyLogWork, _log_failure  # noqa: F401  (_log_failure: re-exported)

log = logging.getLogger(__name__)

DAY_SECONDS = 24 * 3600
SHORT_ANSWER_WORDS = 4  # a longer reply to a pending question may be a new request: it goes on as usual


class DailyLogSkill(DailyLogConsent, DailyLogWork, Skill):
    name = "daily_log"
    order = 20  # before the other skills: the yes/no to its own questions must reach it first

    def __init__(self, today: Callable[[], dt.date] = dt.date.today, clock: Callable[[], float] = time.monotonic,
                 day_seconds: float = DAY_SECONDS) -> None:
        self.log: DayLog | None = None
        self.ctx: SkillContext | None = None
        self._today = today
        self._clock = clock
        self._day_seconds = day_seconds
        self._enabled: bool | None = None  # None until read from the database
        self._rows = 0  # roughly how many rows there are; only decides whether a search falls through to Claude
        self._turn = 0
        self._pending: tuple[str, int, float] | None = None  # ("consent" | "wipe", turn asked on, when)
        self._task: asyncio.Task | None = None  # loads the state, then expires old rows once a day

    def setup(self, ctx: SkillContext) -> bool:
        memory = ctx.memory
        if memory is None:
            log.info("Daily log is off: there is no local database")
            return False
        self.ctx = ctx
        self.log = DayLog(memory.store, memory.run, keep_days(env_int("ARVEX_DAILY_LOG_DAYS", DEFAULT_KEEP_DAYS)))
        self._start()
        return True

    # --- each turn ---

    def on_turn(self) -> None:
        self._start()
        self._turn += 1
        if self._pending is not None and (self._pending[1] < self._turn - 1
                                          or self._clock() - self._pending[2] > WIPE_ARMED_SECONDS):
            self._pending = None
        brain = getattr(self.ctx.assistant, "brain", None) if self.ctx is not None else None
        if brain is not None and self._enabled is not None:
            brain.daylog_on = self._enabled  # Claude's one prompt line about the log follows the switch

    def tier_for(self, request) -> Tier:
        kind = request[0]
        if kind in ("off", "wipe_no") or (kind == "consent" and request[1] is not True):
            return Tier.SAFE  # stopping, saying no or an unclear answer always works
        return Tier.CONFIRM  # switching on, reading out past chats and deleting are for the owner's voice only

    def match(self, text: str):
        if self._pending is not None:
            kind = self._pending[0]
            short = len(text.split()) <= SHORT_ANSWER_WORDS
            if kind == "consent":
                request = self._consent_request(text, short)
                if request is not None:
                    return request
            else:
                if is_wipe_confirm(text):
                    return ("wipe_yes", None)
                if short:
                    return ("wipe_no", None)
            self._pending = None  # a longer answer is a new request: the question lapses and it goes on as usual
        command = log_command(text)
        if command is None:
            return None
        kind, arg = command
        if kind == "search":
            search = split_search(arg or "", text)
            if search is None:
                return None
            if not (self._enabled or self._rows or search.explicit):
                return None  # no log and nothing in it: Claude and the chat notes answer, as before
            return (kind, search)
        return command

    async def run(self, ctx: SkillContext, request) -> str:
        kind, arg = request
        try:
            return await self._run(ctx, kind, arg)
        except Exception as exc:  # sqlite3.Error, OSError...; never the chat text
            log.warning("Daily log: %s failed (%s)", kind, type(exc).__name__)
            return SAID_DAYLOG_FAILED

    async def _run(self, ctx: SkillContext, kind: str, arg) -> str:
        daylog = self.log
        assert daylog is not None
        log.info("Daily log command: %s", kind)
        if kind == "on":
            if await daylog.enabled():
                self._enabled = True
                return SAID_DAYLOG_ALREADY_ON
            if getattr(ctx.assistant, "current_turn", ""):  # a phone Shortcut can't hear the question
                return SAID_DAYLOG_AT_PC
            self._ask_consent()
            return SAID_DAYLOG_ASK.format(days=daylog.keep_days)
        if kind == "consent":
            said = self._consent_reply(arg)
            if said is not None:
                return said
            await daylog.set_enabled(True)
            self._enabled = True
            return SAID_DAYLOG_ON
        if kind == "off":
            self._pending = None
            if not await daylog.enabled():
                self._enabled = False
                return SAID_DAYLOG_ALREADY_OFF
            await daylog.set_enabled(False)
            self._enabled = False
            return SAID_DAYLOG_OFF
        if kind == "search":
            return await self._search(ctx, arg)
        if kind == "forget_day":
            today = self._today()
            day = parse_day(arg, today)
            if day is None:
                return SAID_DAYLOG_FAILED
            gone = await daylog.delete_day(day)
            self._forgotten(gone)
            said = spoken_day(day, today)
            return (SAID_DAYLOG_FORGOT_DAY if gone else SAID_DAYLOG_NONE_DAY).format(day=said)
        if kind == "wipe":
            total = await daylog.count()
            self._rows = total
            if total == 0:
                return SAID_DAYLOG_EMPTY
            self._pending = ("wipe", self._turn, self._clock())
            return SAID_DAYLOG_WIPE_ASK.format(total=total)
        if kind == "wipe_yes":
            self._pending = None
            gone = await daylog.delete_all()
            self._forgotten(gone)
            self._rows = 0
            log.info("Daily log: deleted all %d entries", gone)
            return SAID_DAYLOG_WIPED_STILL_ON if await daylog.enabled() else SAID_DAYLOG_WIPED
        self._pending = None  # wipe_no
        return SAID_WIPE_CANCELLED

    def after_turn(self, turn: Turn) -> None:
        if self.log is None or not self._enabled:  # also before the switch was read: nothing is kept
            return
        if turn.handled_by == self.name or log_command(turn.user_text) is not None:
            return  # the log's own commands and questions are not kept
        if self.log.record_soon(turn.user_text, turn.reply_text, turn.tools, turn.source):
            self._rows += 1
