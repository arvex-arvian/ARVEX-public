"""The types a tool call uses: a tool at a raised tier, and what one call came to."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..tools import ImagePart, Tier, Tool
from ..tools.policy import Verdict


class _RaisedCall(Tool):
    """One tool at a tier it asked for while running (ToolContext.confirm). Same name, so the
    enabled list, permissions.toml and the action log treat it as that tool; the question uses
    `details["describe"]` when the tool gave one."""

    def __init__(self, tool: Tool, tier: Tier, details: dict) -> None:
        self.name = tool.name
        self.description = tool.description
        self.input_schema = tool.input_schema
        self.tier = tier
        self.untrusted = tool.untrusted
        self.irreversible = getattr(tool, "irreversible", True)
        self.max_describe_words = getattr(tool, "max_describe_words", None)
        self._describe = str(details.get("describe") or "") or None
        self._inner = tool

    def tier_for(self, args: dict) -> Tier:
        base = self._inner.tier_for(args) if hasattr(self._inner, "tier_for") else self._inner.tier
        order = (Tier.SAFE, Tier.CONFIRM, Tier.STRONG, Tier.BLOCKED)
        return max(base, self.tier, key=order.index)  # never lower than the tool's own tier

    def describe(self, args: dict) -> str | None:
        return self._describe or self._inner.describe(args)


@dataclass
class ToolOutcome:
    """What one tool call came to (#115): the status, the tool's own text or a fixed line, and its images.

    status: done, failed, refused, paused, declined, timeout or voice_locked. `ran_tool` is True only when the
    tool ran to a result (then `ok` is the tool's own); `ran` is True when an untrusted tool started at all."""

    status: str
    text: str
    images: list[ImagePart] = field(default_factory=list)
    tool: Tool | None = None
    verdict: Verdict | None = None
    ran: bool = False
    ok: bool = False
    ran_tool: bool = False
