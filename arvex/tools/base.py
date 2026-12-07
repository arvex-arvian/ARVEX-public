"""The Tool base class: one small class per tool, registered with a ToolRegistry."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum


class Tier(Enum):
    """How risky a tool is. Until #47/#48 land, the brain runs only SAFE tools and refuses the rest."""

    SAFE = "safe"
    CONFIRM = "confirm"
    STRONG = "strong"
    BLOCKED = "blocked"


def bump(tier: Tier) -> Tier:
    """One tier stricter, for a call proposed after outside text was read.

    SAFE becomes CONFIRM and CONFIRM becomes STRONG. STRONG is already the top of the scale and
    BLOCKED the bottom, so those two stay as they are.
    """
    if tier is Tier.SAFE:
        return Tier.CONFIRM
    if tier is Tier.CONFIRM:
        return Tier.STRONG
    return tier


def wrap_untrusted(text: str, source: str) -> str:
    """Label outside text as data. Every < and > in the body is escaped, so it cannot close the label."""
    body = text.replace("<", "&lt;").replace(">", "&gt;")
    return f'<untrusted_content source="{source}">{body}</untrusted_content>'


@dataclass
class ImagePart:
    """An image a tool hands to Claude in its result. Never logged, never kept in history."""

    media_type: str
    data: bytes = field(repr=False)


@dataclass
class ToolResult:
    text: str
    ok: bool = True
    spoken: str | None = None
    images: list[ImagePart] = field(default_factory=list)


@dataclass
class ToolContext:
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("arvex.tools"))
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    # Sends a small event to the face (wired to the hub's broadcast). Tools never import the hub.
    notify: Callable[[dict], Awaitable[None]] | None = None
    # What the user actually said this turn (never tool output), for tools that need their consent.
    user_text: str = ""
    # True on a guest turn (#132): tools that share state with the owner show and change only the guest's own.
    guest: bool = False
    # Who asked, as in the action log: "voice" (Claude or a spoken command), "guest" or "phone" (#115).
    source: str = "voice"
    # Asks for a yes in the middle of run() (#893), for a risk only known once the tool looked, such as the
    # real name of a button. (tier, details) -> allowed. The brain runs it through the same gate as a call:
    # taint bump, voice lock, safe_only, the question and the action log. None, an error or a no all mean no.
    confirm: Callable[[Tier, dict], Awaitable[bool]] | None = None


class Tool:
    """Subclass, set the class attributes and implement run().

    run() must not block the event loop: wrap blocking work in asyncio.to_thread with its own limit.
    The brain sets ctx.cancelled on timeout, failure or interrupt, but cannot stop a thread: any tool
    that changes something must check ctx.cancelled.is_set() right before it acts.
    Tool calls and results are not kept in the conversation history, only the spoken text.
    """

    name: str = ""
    description: str = ""
    input_schema: dict = {"type": "object", "properties": {}}
    tier: Tier = Tier.SAFE
    timeout: float = 10.0
    # True when the output holds text from outside (web pages, files, emails). Fail-safe default:
    # a tool that forgets to say so is treated as untrusted. Pure local tools set this to False.
    untrusted: bool = True
    # A longer cut for the rare tool whose answer is the document itself. None means the brain's default.
    max_result_chars: int | None = None
    # A longer read-back than the confirmer's default, for a tool whose question must carry its content.
    max_describe_words: int | None = None
    # True when a spoken "no, change it to ..." should go back to Claude for a new version (never approves).
    editable: bool = False
    # False for an action that can be taken back (a saved draft), so the question doesn't say "can't be undone".
    irreversible: bool = True

    def tier_for(self, args: dict) -> Tier:
        """The tier for this call. Most tools have one tier; override when the arguments decide it."""
        return self.tier

    def precheck(self, args: dict) -> str | None:
        """A sentence to say instead of asking, when the call can't work (no address, say). None to go on."""
        return None

    def describe(self, args: dict) -> str | None:
        """One spoken phrase for the exact action (verb, target, content), asked before it runs.

        Plain words only: no quotes, markdown, URLs, addresses or code (say "a link"). None means
        ARVEX falls back to "I'd like to use <tool name>" and never reads the raw arguments.
        """
        return None

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError
