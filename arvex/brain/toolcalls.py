"""Running a tool: the one gate, its outcome and the result handed back to Claude.

Split (#1708): `_RaisedCall` and `ToolOutcome` live in `toolcall_types.py` and are re-exported here.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from types import SimpleNamespace

from ..guest import GUEST_ABOUT_TOPICS
from ..tools import Tier, Tool, ToolContext, wrap_untrusted
from ..tools.policy import Confirmer, Verdict
from ..voiceid import SpeakerCheck, SpeakerResult
from .argcheck import _check_args
from .helpers import _error_result, _text_of
from .phrases import VOICE_LOCK_RESULT, voice_lock_line
from .toolcall_types import ToolOutcome, _RaisedCall
from .toolset import MORE_TOOLS, more_tools_result

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

MAX_TOOL_RESULT_CHARS = 4000
ACTION_SOURCE = "voice"  # who asked for the tool call, as written in the action log
PAUSED_RESULT = ("tools are paused because the user pressed stop. Do not retry. "
                 "Say briefly that tools are paused until they say resume.")
MAX_IMAGE_B64_CHARS = 1_000_000  # about 750 KB of image; bigger is refused, not uploaded


class ToolCallMixin:
    """Brain methods that run a tool through the pause check, the gate and the action log."""

    async def _authorize(self, tool: Tool, args: dict, tainted: bool = False, safe_only: bool = False,
                         speaker: SpeakerCheck | None = None, source: str = ACTION_SOURCE,
                         confirm: Confirmer | None = None, proposer: str = "claude") -> Verdict:
        """The only gate before a tool runs; the rules live in ToolPolicy.

        After outside text was read this turn the tier is bumped first, so a SAFE tool needs a yes too.
        The voice check is awaited here, when the first tool call arrives, never before.
        """
        who = None
        if self.policy.voice_lock != "off" and speaker is not None:
            who = await speaker.result()
        verdict = await self.policy.check(tool, args, confirm or self.confirm, tainted, source, safe_only=safe_only,
                                          speaker=who, proposer=proposer)  # a local brain gets one more step (#172)
        if verdict.voice_locked:
            self._lock_refusal = who or SpeakerResult("unknown", "", None, "no_audio")
        return verdict

    async def run_tool(self, name: str, args: object, *, source: str = ACTION_SOURCE, user_text: str = "",
                       speaker: SpeakerCheck | None = None, tainted: bool = False, safe_only: bool = False,
                       guest: bool = False, confirm_prefix: str = "", proposer: str = "claude") -> ToolOutcome:
        """Run one tool through the only path there is: the pause check, the guest list, the arguments, the
        precheck, the gate, the timeout and the action log (as `source`). Every failure is an outcome, never an
        exception. `confirm_prefix` starts the spoken question ("From your phone: "); it is the caller's fixed
        text, never the request's. `proposer` is who asked for the call (#172). On a guest turn a name outside
        GUEST_TOOLS is refused before any lookup."""
        if guest:
            source = "guest"
        if self.pause is not None and self.pause.paused:  # the kill switch, before anything can run
            log.info("Refused tool %s: tools are paused", name)
            return ToolOutcome("paused", PAUSED_RESULT)
        if guest and name not in self.guest_tools:
            log.warning("Refused tool %r on a guest turn", name)
            return ToolOutcome("refused", "not allowed")
        tool = self.tools.get(name) if self.tools is not None else None
        if tool is None:
            log.warning("Claude asked for unknown tool %r", name)
            return ToolOutcome("refused", f"unknown tool {name!r}")
        problem = _check_args(tool.input_schema, args)
        if problem:
            log.warning("Bad arguments for tool %s: %s", name, problem)
            return ToolOutcome("refused", f"bad arguments: {problem}", tool=tool)
        assert isinstance(args, dict)
        if guest and name == "about_arvex" and args.get("topic") not in GUEST_ABOUT_TOPICS:
            return ToolOutcome("refused", "not allowed", tool=tool)  # docs and code mention the owner and his setup
        said = getattr(tool, "precheck", lambda _: None)(args)  # a call that can't work is explained, not asked about
        if said:
            return ToolOutcome("refused", said, tool=tool)
        ctx = ToolContext(user_text=user_text, notify=self.notify, guest=guest, source=source)

        async def confirm_more(tier: Tier, details: dict) -> bool:
            """A raised tier asked for by the tool while it runs, through the same gate (#893)."""
            try:
                raised = _RaisedCall(tool, tier, details)
                # The tool reads outside text while it runs, so its own question is asked as if it had already.
                return (await self._authorize(raised, args, tainted or tool.untrusted, safe_only, speaker, source,
                                              confirm, proposer)).allowed
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Confirmation inside tool %s failed", name)
                return False

        ctx.confirm = confirm_more
        ran = False
        verdict = Verdict(False, tool.tier)  # replaced by the gate; only a tool that ran is logged below
        confirm = self.confirm
        if confirm_prefix:
            def confirm(t, a, tier):  # noqa: E306 - the prefix is spoken before the tool's own phrase
                return self.confirm(t, a, tier, prefix=confirm_prefix)
        try:
            verdict = await self._authorize(tool, args, tainted, safe_only, speaker, source, confirm, proposer)
            if not verdict.allowed and verdict.answer:
                # The owner said no and asked for a change: it is data for a new call, never an approval.
                return ToolOutcome("declined", f"declined; the owner said: {verdict.answer}", tool=tool,
                                   verdict=verdict)
            if not verdict.allowed:
                if verdict.voice_locked:
                    return ToolOutcome("voice_locked", VOICE_LOCK_RESULT, tool=tool, verdict=verdict)
                status = "declined" if verdict.confirmed is False else "refused"
                return ToolOutcome(status, "not allowed", tool=tool, verdict=verdict)
            ran = bool(tool.untrusted)
            result = await asyncio.wait_for(tool.run(args, ctx), tool.timeout)
        except asyncio.TimeoutError:  # a separate class from TimeoutError on Python 3.10
            ctx.cancelled.set()
            log.warning("Tool %s timed out after %ss", name, tool.timeout)
            await self.policy.finish(tool, args, verdict, False, "timed out", source)
            return ToolOutcome("timeout", f"timed out after {tool.timeout:g} seconds", tool=tool, verdict=verdict,
                               ran=ran)
        except asyncio.CancelledError:
            ctx.cancelled.set()
            raise
        except Exception as exc:
            ctx.cancelled.set()
            # Details stay in the local log; only the type goes to the model.
            log.exception("Tool %s failed", name)
            await self.policy.finish(tool, args, verdict, False, f"failed ({type(exc).__name__})", source)
            return ToolOutcome("failed", f"failed ({type(exc).__name__})", tool=tool, verdict=verdict, ran=ran)
        await self.policy.finish(tool, args, verdict, result.ok, result.text, source)
        return ToolOutcome("done" if result.ok else "failed", result.text, list(result.images), tool=tool,
                           verdict=verdict, ran=ran, ok=result.ok, ran_tool=True)

    def _asks_first(self, block, tainted: bool = False) -> bool:
        """This call puts a spoken question first (Confirm or Strong), so no filler may talk over it (#1963)."""
        tool = self.tools.get(getattr(block, "name", "")) if self.tools is not None else None
        args = getattr(block, "input", None)
        if tool is None or _check_args(tool.input_schema, args):  # refused at once, never asked
            return False
        try:  # the gate reads the tier again and reports any failure; here it only decides the filler
            return self.policy.tier_of(tool, tainted, args) in (Tier.CONFIRM, Tier.STRONG)
        except Exception:
            return False

    async def _run_tool(self, block, user_text: str = "", tainted: bool = False, safe_only: bool = False,
                        speaker: SpeakerCheck | None = None, guest: bool = False,
                        proposer: str = "claude") -> tuple[dict, bool]:
        """Run one tool_use block; every failure becomes an is_error tool_result.

        Returns the result and whether an untrusted tool ran (so the turn is tainted from now on),
        even if it failed or timed out, since it may already have read outside text.
        """
        name = getattr(block, "name", "")
        if name == MORE_TOOLS and not guest:  # loads tools for this turn; runs nothing, so no gate (#1962)
            return more_tools_result(block, self._split_enabled()[1]), False
        out = await self.run_tool(name, getattr(block, "input", None), user_text=user_text, speaker=speaker,
                                  tainted=tainted, safe_only=safe_only, guest=guest, proposer=proposer)
        if not out.ran_tool:
            return _error_result(block, out.text), out.ran
        if not guest:
            self.last_turn_tools.append(name)  # the name only, never its inputs (#1120)
        tool = out.tool
        assert tool is not None
        # Cut first, then escape and wrap, so the closing label can never be cut off.
        text = out.text[:tool.max_result_chars or MAX_TOOL_RESULT_CHARS]
        if tool.untrusted:
            text = wrap_untrusted(text, name)
        if not out.images:
            return {"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": not out.ok}, out.ran
        content: list[dict] = [{"type": "text", "text": text}]
        for image in out.images:
            encoded = base64.b64encode(image.data).decode("ascii")
            if len(encoded) > MAX_IMAGE_B64_CHARS:
                log.warning("Tool %s returned an image that is too large (%d KB)", name, len(image.data) // 1024)
                return _error_result(block, "image too large"), out.ran
            content.append({"type": "image",
                            "source": {"type": "base64", "media_type": image.media_type, "data": encoded}})
        return {"type": "tool_result", "tool_use_id": block.id, "content": content, "is_error": not out.ok}, out.ran

    async def call_tool(self, name: str, args: dict, user_text: str,
                        speaker: SpeakerResult | None = None) -> tuple[str, bool]:
        """Run one tool for a spoken command that needs no model turn: same gate, pause check,
        timeout and action log as a call from Claude. Returns (text, ok); it starts "Error: not allowed"
        when refused, and `voice_lock_refusal()` then has the line to say if voice lock refused it.
        `speaker` is the turn's voice lock verdict (the skill's ctx.speaker); None counts as unknown."""
        block = SimpleNamespace(id="spoken", name=name, input=args)
        self._lock_refusal = None
        check = SpeakerCheck.done(speaker) if speaker is not None else None
        result, _ = await self._run_tool(block, user_text, speaker=check)
        content = result["content"]  # a list of blocks when the tool returned images, which stay out of this
        return (content if isinstance(content, str) else _text_of(content)), not result.get("is_error", False)

    def voice_lock_refusal(self) -> str | None:
        """The fixed line for the last `call_tool` that voice lock refused, else None."""
        if self._lock_refusal is None:
            return None
        return voice_lock_line(self.policy, self._lock_refusal, self.user_name)
