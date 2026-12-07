"""Read and write the clipboard (#74), only when Dilshan asks.

Nothing polls or watches the clipboard. `clipboard_read` runs inside a turn he started, hands plain text
to Claude (the brain wraps it as untrusted and taints the turn), cuts it short and never reads an item a
password manager marked private. Writing is three tools: `clipboard_write` (SAFE) takes only ARVEX's own
last reply or words Dilshan said, and `clipboard_write_outside` (CONFIRM) is the way for text from a web
page, an email, a file or the clipboard. Clipboard text never goes to a log, the action log, memory or the
face; only "read N chars" and "wrote N chars" are logged.

Everything that touches Windows sits behind `ClipboardAdapter`, so tests use a fake. Off Windows,
`make_adapter()` gives an adapter that raises `ClipboardUnavailable`.

Split into small modules (#1748): the lines, limits, phrases and `spoken_read` in `_clipboard_text`, the adapter
interface, its errors and `UnavailableAdapter` in `_clipboard_adapter`, `make_adapter` and the Windows adapter in
`_clipboard_windows`, the tools' base and `clipboard_read` in `_clipboard_tools`, the two write tools in
`_clipboard_write`, and the skill's setup, tools and spoken commands in
`_clipboard_skill`. To swap `make_adapter` in a test, patch `arvex.skills._clipboard_skill.make_adapter`:
patching it here changes nothing.
"""

from __future__ import annotations

import asyncio  # noqa: F401
import logging
import re  # noqa: F401
import sys  # noqa: F401
import time  # noqa: F401
from typing import Protocol  # noqa: F401

from ..actionlog import mask_text  # noqa: F401
from ..text import squash  # noqa: F401
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext
from ._clipboard_adapter import (  # noqa: F401
    ClipboardAdapter,
    ClipboardBusy,
    ClipboardPrivate,
    ClipboardUnavailable,
    UnavailableAdapter,
)
from ._clipboard_skill import _SkillMixin
from ._clipboard_text import (  # noqa: F401
    _CLEAR,
    _CLOSE_QUOTES,
    _COPY_THAT,
    _COPY_WORDS,
    _LEAD,
    _OPEN_QUOTES,
    _REFERENCES,
    _TAIL,
    BUSY,
    CANT,
    CUT_NOTE,
    CUT_OFF_MARK,
    DONE,
    MAX_READ,
    MAX_REQUEST,
    MAX_WRITE,
    NO_REPLY,
    NO_TEXT,
    NO_YES,
    NOT_SAID,
    NOTHING,
    OUTSIDE_REPLY,
    PRIVATE,
    RETRIES,
    RETRY_WAIT,
    TOO_LONG,
    spoken_read,
)
from ._clipboard_tools import ClipboardReadTool, _ClipboardTool, _last_reply  # noqa: F401
from ._clipboard_windows import WindowsClipboardAdapter, make_adapter  # noqa: F401
from ._clipboard_write import ClipboardWriteOutsideTool, ClipboardWriteTool  # noqa: F401

log = logging.getLogger(__name__)


# --- the skill (setup, tools, match and run are in _clipboard_skill) -----------------------


class ClipboardSkill(_SkillMixin, Skill):
    name = "clipboard"
    needs_speaker = True  # the voice lock verdict goes to the gate with each spoken command

    def __init__(self, adapter: ClipboardAdapter | None = None) -> None:
        self.adapter = adapter
        self._ctx: SkillContext | None = None
