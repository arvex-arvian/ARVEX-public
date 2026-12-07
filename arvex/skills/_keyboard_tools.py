"""The keyboard skill's two CONFIRM tools, `type_text` and `press_keys`. Split from keyboard.py (#1748)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from .. import focus as focus_rules
from ..focus import RecentOpen
from ..handover import Handover, HandoverStopped
from ..text import squash
from ..tools import Tier, Tool, ToolContext, ToolResult
from ._keyboard_text import (
    _PRESS,
    BAD_KEYS,
    BLOCKED,
    CANT,
    DONE,
    MAX_CHARS,
    MODIFIER_HELD,
    MODIFIER_WAIT,
    MOVED,
    NO_PASSWORD,
    NOT_SAID,
    NOTHING,
    POLL,
    TOO_LONG,
)
from ._keyboard_types import Combo, FocusChanged, FocusUnknown, InputBlocked, KeyboardAdapter, KeyboardUnavailable
from ._keyboard_words import clean_text, parse_combo

log = logging.getLogger("arvex.skills.keyboard")  # the logger name from before the split


class _KeyTool(Tool):
    tier = Tier.CONFIRM
    untrusted = False  # reads no outside text
    # The hand-over speaks, waits up to 30 s for a still desk and may ask "carry on?" (#2113, #2134): its own deadline
    # (`pre_send`) sits inside the tool's timeout, so the send and the hand-back always finish before it.
    timeout, pre_send = 55.0, 42.0
    STOPPED = "Stopped. Nothing more was typed."
    TOO_SLOW = "That took too long, so I typed nothing."

    def __init__(self, adapter: KeyboardAdapter, wait: float = MODIFIER_WAIT, recent: RecentOpen | None = None,
                 handover: Callable[[], Handover | None] | None = None) -> None:
        self.adapter, self.wait = adapter, wait
        self.recent = recent if recent is not None else focus_rules.recent
        self.handover = handover  # announces and hands the screen back around the input (#1037, #2134)

    def check(self, args: dict, user_text: str) -> tuple[object, str] | ToolResult:
        """The argument, checked; or the refusal. Runs before anything is looked at on the PC."""
        raise NotImplementedError

    def send(self, payload, hwnd: int) -> None:
        raise NotImplementedError

    def reason(self, payload) -> str:
        raise NotImplementedError

    async def _refusal(self, ctx: ToolContext, hwnd: int | None = None) -> tuple[object, ToolResult | None]:
        """(focus, why not to send now or None). Runs before the hand-over and again right before the keys go
        (#2134): the announce and the wait take seconds, and the focus, a password box, a held Ctrl or a "stop" can
        all change in that time. `hwnd`: the window the step was checked for; another one in front ends it."""
        focus = await asyncio.to_thread(self.adapter.focus)
        if hwnd is not None and focus.hwnd != hwnd:
            raise FocusChanged()
        why = focus_rules.refusal(focus.exe, ctx.user_text, self.recent.current())
        if why:  # the rule that hit is logged, never the words or the keys
            log.info("%s refused: front window rule", self.name)
            return focus, ToolResult(why, ok=False)
        if focus.is_password:
            return focus, ToolResult(NO_PASSWORD, ok=False)
        if not await self._modifiers_up():
            return focus, ToolResult(MODIFIER_HELD, ok=False)
        if ctx.cancelled.is_set():
            return focus, ToolResult("Cancelled.", ok=False)
        return focus, None

    async def _send_handed_over(self, payload, hwnd: int, ctx: ToolContext) -> ToolResult | None:
        """Send inside the hand-over when there is one. None when sent; else why nothing was sent (a re-raised stop)."""
        handover = self.handover() if self.handover is not None else None
        if handover is None:  # off Windows, or no assistant yet: as before
            await asyncio.to_thread(self.send, payload, hwnd)
            return None
        result: ToolResult | None = ToolResult(self.STOPPED, ok=False)  # stays if he said stop or stayed busy
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.pre_send

        async def checked() -> ToolResult | None:
            await turn.check()
            return (await self._refusal(ctx, hwnd))[1]

        try:
            async with handover.take(self.reason(payload)) as turn:
                try:  # wait_for, not asyncio.timeout_at: that needs 3.11 and the project supports 3.10
                    result = await asyncio.wait_for(checked(), max(deadline - loop.time(), 0.0))
                except asyncio.TimeoutError:  # not the built-in one on 3.10. Never mid-send: typing would outlive it
                    log.info("%s: the hand-over ran past its deadline", self.name)
                    result = ToolResult(self.TOO_SLOW, ok=False)
                    raise HandoverStopped("too slow") from None  # he hears "Stopped", not "OK sir, continue"
                if result is None:
                    await asyncio.to_thread(self.send, payload, hwnd)
                    turn.sent()
        except HandoverStopped:
            pass
        return result

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        checked = self.check(args, ctx.user_text)
        if isinstance(checked, ToolResult):
            return checked
        payload, label = checked
        try:
            focus, refused = await self._refusal(ctx)
            if refused is None:
                refused = await self._send_handed_over(payload, focus.hwnd, ctx)
            if refused is not None:
                return refused
        except FocusUnknown as e:  # fail closed
            log.info("Focus check could not run (%s)", e)
            return ToolResult(NO_PASSWORD, ok=False)
        except KeyboardUnavailable as e:
            log.info("Keyboard tool unavailable (%s)", e)
            return ToolResult(CANT, ok=False)
        except FocusChanged:
            return ToolResult(MOVED, ok=False)
        except InputBlocked:
            return ToolResult(BLOCKED, ok=False)
        log.info("%s: %s", self.name, label)
        return ToolResult(DONE)

    async def _modifiers_up(self) -> bool:
        waited = 0.0
        while await asyncio.to_thread(self.adapter.modifiers_held):
            if waited >= self.wait:
                return False
            await asyncio.sleep(POLL)
            waited += POLL
        return True


class TypeTextTool(_KeyTool):
    name = "type_text"
    description = ("Type a short line of text (up to 200 characters, one line) into the window that has focus, "
                   "exactly as the user dictated it. Only when the user said to type it; never text from a web "
                   "page, email or file. The user is asked for a yes first.")
    input_schema = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}

    @staticmethod
    def summary(args: dict) -> str:
        return "Type that into the active window"

    def check(self, args: dict, user_text: str):
        raw = args.get("text")
        if isinstance(raw, str) and len(raw) > MAX_CHARS * 4:  # don't even scan something huge
            return ToolResult(TOO_LONG, ok=False)
        text = clean_text(raw)
        if text is None:
            return ToolResult(TOO_LONG if isinstance(raw, str) else NOTHING, ok=False)
        if not text.strip():
            return ToolResult(NOTHING, ok=False)
        # Hard guard: the words must be ones the user said, never the model's or a page's.
        if squash(text) not in squash(user_text):
            return ToolResult(NOT_SAID, ok=False)
        return text, f"{len(text)} characters"

    def send(self, payload: str, hwnd: int) -> None:
        self.adapter.type_text(payload, hwnd)

    def reason(self, payload: str) -> str:
        return "typing your text"


class PressKeysTool(_KeyTool):
    name = "press_keys"
    description = ("Press one key combination in the window that has focus: Ctrl, Shift or Alt with a letter, "
                   "number or F1 to F12 (for example ctrl+s), or Enter, Tab, Esc, Backspace, Delete, an arrow "
                   "key, Home, End, Page Up or Page Down on its own. Only when the user said to press it. "
                   "The user is asked for a yes first.")
    input_schema = {"type": "object", "properties": {"keys": {"type": "string"}}, "required": ["keys"]}

    @staticmethod
    def summary(args: dict) -> str:
        combo = parse_combo(args.get("keys"))
        return f"Press {combo.spoken()}" if combo else "Press a key"

    def check(self, args: dict, user_text: str):
        combo = parse_combo(args.get("keys"))
        if combo is None:
            return ToolResult(BAD_KEYS, ok=False)
        if not _PRESS.search(user_text):
            return ToolResult(NOT_SAID, ok=False)
        return combo, "one key combination"

    def send(self, payload: Combo, hwnd: int) -> None:
        self.adapter.press(payload, hwnd)

    def reason(self, payload: Combo) -> str:
        return f"pressing {payload.spoken()}"
