"""The Brain: its state and the conversation history, with the rest of its methods in mixins."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from collections.abc import Awaitable, Callable

from ..config import _env_bool, _env_int
from ..guest import GUEST_TOOLS
from ..language import EN, normalise
from ..memory import MemoryStore
from ..owner_rules import load_office_lessons, load_owner_rules
from ..pause import ToolPause
from ..reply_length import ReplyLength
from ..summaries import (
    SAID_SUMMARY_DISABLED,
    SAID_SUMMARY_FAILED,
    SAID_SUMMARY_FORGOT,
    SAID_SUMMARY_NONE,
    SAID_SUMMARY_OFF,
    SAID_SUMMARY_ON,
    Summariser,
)
from ..tools import ToolRegistry
from ..tools.policy import Confirmer, ToolPolicy, deny_all
from ..usage import ledger as usage_ledger
from ..voiceid import SpeakerResult
from .backup import BackupReplyMixin
from .chat_turn import ChatTurnMixin
from .claude import ClaudeMixin
from .context import PromptMixin
from .local import LocalBrainMixin
from .sources import SourcesMixin
from .toolcalls import ToolCallMixin
from .toolset import tool_set as _tool_set

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

MEMORY_TIMEOUT = 0.1  # a voice turn never waits longer than this for memory


class Brain(PromptMixin, LocalBrainMixin, BackupReplyMixin, SourcesMixin, ToolCallMixin, ChatTurnMixin, ClaudeMixin):
    def __init__(self, client, model: str, effort: str = "low", user_name: str = "Dilshan",
                 max_history_turns: int = 40, max_tokens: int = 8000,
                 tools: ToolRegistry | None = None, max_tool_calls: int = 8,
                 tool_filler_delay: float = 0.5, policy: ToolPolicy | None = None,
                 confirm: Confirmer = deny_all, memory: MemoryStore | None = None,
                 memory_budget_chars: int = 600, memory_timeout: float = MEMORY_TIMEOUT,
                 notify: Callable[[dict], Awaitable[None]] | None = None,
                 web_search: bool = False, summaries: Summariser | None = None,
                 summary_budget_chars: int = 500, summary_idle_seconds: float = 1800.0,
                 self_state=None, pause: ToolPause | None = None,
                 web_search_max_uses: int = 3, web_fetch: bool | None = None,
                 reply_length: ReplyLength | None = None, spend_cap=None, backup=None,
                 local_first: bool = False, language: str = EN) -> None:
        self.client = client
        self.model = model
        self.effort = effort
        self.max_history_turns = max_history_turns
        self.user_name = user_name
        self.max_tokens = max_tokens
        self.summaries = summaries
        self.summary_budget_chars = summary_budget_chars
        self.summary_idle_seconds = summary_idle_seconds
        self._idle_handle: asyncio.TimerHandle | None = None
        self.tools = tools
        self.max_tool_calls = max_tool_calls
        self.tool_filler_delay = tool_filler_delay
        self.notify = notify
        self.policy = policy or ToolPolicy()
        self.confirm = confirm
        self.web_search = web_search
        self.web_search_max_uses = web_search_max_uses
        # Reading a page is part of web access: switching web search off switches it off too.
        self.web_fetch = _env_bool("ARVEX_WEB_FETCH", True) if web_fetch is None else web_fetch
        self.web_fetch_max_uses = max(1, min(_env_int("ARVEX_WEB_FETCH_MAX_USES", 2), 5))
        self.sources: list[dict] = []  # the pages the last reply used
        self.memory = memory
        self.memory_budget_chars = memory_budget_chars
        self.pause = pause
        self.memory_timeout = memory_timeout
        self.history: list[dict] = []
        self.guest_history: list[dict] = []  # guest turns only (#132): in RAM, never summarised, cleared per exchange
        # A non-owner turn's tools and an extra prompt line: guest by default, longer for family (#254).
        self.guest_tools: frozenset[str] = GUEST_TOOLS
        self.guest_line: str = ""
        self._lock_refusal: SpeakerResult | None = None  # set while a turn's tool was refused by voice lock
        self.last_reply_tainted = False  # the last stored reply came from a turn that read outside text
        self.last_turn_tools: list[str] = []  # names of the tools that ran in the last reply, for the daily log
        self.last_turn_calls: list[float | None] = []  # the last reply's seconds to first token, per call (#1962)
        self.last_turn_kind: str | None = None  # "chat" (one call, no tools) or "tools"; None when Claude wasn't asked
        self.tool_set = _tool_set()  # "core": rarely used tools behind more_tools; "all": every tool (#1962)
        self.daylog_on: bool | None = None  # the daily log skill (#1120) keeps this up to date; None = no such skill
        self.self_state = self_state  # arvex.selfstate.SelfState: live settings, sent with each turn
        self.reply_length = reply_length  # None: the saved setting the reply_length skill changes
        self.language = normalise(language)  # en, si or auto (#73); a plain attribute so #286 can switch it live
        self.spend_cap = spend_cap  # arvex.spendcap.SpendCap (#223); None = no monthly cap
        self.backup = backup  # an arvex.providers.Provider (#167) used when Claude can't be; None = none
        self._backup_told: set[tuple] = set()  # which notices were said: the cap once a month, Claude down hourly
        # Local first (#171): easy questions go to a backup brain on this PC; only a local one, never a cloud one.
        self.local_first = local_first and backup is not None and backup.kind == "local"
        self.turns_by_brain: dict[str, int] = {"local": 0, "claude": 0}  # this run, for the log and the goal check
        self._warming: asyncio.Task | None = None  # keeps the local model loaded after a use (#222)
        self._claude_retry_at = 0.0  # monotonic time before which the backup answers without trying Claude (#170)
        self.last_brain = ""  # who answered the last owner turn: claude, local or backup; the face shows it (#40)
        self.monotonic = time.monotonic
        self.owner_rules = load_owner_rules()  # read once, so the system prompt stays the same all run
        self.office_lessons = load_office_lessons()  # the same (#1502)

    def reset(self) -> None:
        """End the conversation: its note is written in the background, then the history is cleared."""
        self._cancel_idle()
        if self.summaries is not None:
            self.summaries.end_conversation(list(self.history))
        self.history.clear()
        self.guest_history.clear()
        self.last_reply_tainted = False
        self.sources = []
        if self.memory is not None:
            self.memory.reset()

    def _remember_turn(self, user_text: str, reply_text: str, when: dt.datetime) -> None:
        self.history.append({"role": "user", "content": f"[{when.strftime('%A %d %B %Y, %H:%M')}] {user_text}"})
        self.history.append({"role": "assistant", "content": reply_text})
        self._trim()
        self._touch()

    def history_for(self, guest: bool = False) -> list[dict]:
        """The history a turn uses: guest turns and owner turns never share one."""
        return self.guest_history if guest else self.history

    def _touch(self) -> None:
        """Restart the idle timer; a conversation left alone this long is ended like a reset."""
        self._cancel_idle()
        if self.summaries is None or self.summary_idle_seconds <= 0:
            return
        try:
            self._idle_handle = asyncio.get_running_loop().call_later(self.summary_idle_seconds, self.reset)
        except RuntimeError:  # no event loop, e.g. a synchronous test
            self._idle_handle = None

    def _cancel_idle(self) -> None:
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None

    async def close(self) -> None:
        """Shutdown: note the open conversation, give the background calls a moment, stop the timer."""
        self._cancel_idle()
        if self._warming is not None and not self._warming.done():
            self._warming.cancel()
        self.guest_history.clear()
        await usage_ledger.flush()
        if self.summaries is not None:
            self.summaries.end_conversation(list(self.history), force=True)
            self.history.clear()
            await self.summaries.close()

    async def handle_summary_command(self, action: str) -> str:
        """Carry out "off", "on" or "forget" (see ``summary_command``) and return what to say."""
        if self.summaries is None:
            return SAID_SUMMARY_OFF if action == "off" else SAID_SUMMARY_DISABLED
        try:
            if action == "off":
                await self.summaries.turn_off()
                return SAID_SUMMARY_OFF
            if action == "on":
                await self.summaries.turn_on()
                return SAID_SUMMARY_ON
            # The chat in progress goes too, unsummarised, or its note would be saved later.
            self._cancel_idle()
            self.history.clear()
            return SAID_SUMMARY_FORGOT if await self.summaries.forget() else SAID_SUMMARY_NONE
        except Exception as exc:
            log.warning("Chat notes command failed (%s)", type(exc).__name__)
            return SAID_SUMMARY_FAILED

    def _trim(self) -> None:
        limit = self.max_history_turns * 2
        if len(self.history) > limit:
            self.history = self.history[-limit:]
        while self.history and self.history[0]["role"] != "user":
            self.history.pop(0)
