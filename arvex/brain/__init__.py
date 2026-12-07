"""ARVEX's brain: Claude with a running conversation history, streamed for low latency.

This file only re-exports, so `from arvex.brain import X` works as it did when the brain was one module. New
code goes in the module for its job (see docs/engineering-handbook.md): never put logic here.
"""

from .argcheck import _JSON_TYPES, _check_args, _type_problem
from .backup import BackupReplyMixin
from .claude import (
    _FALLBACK_BETA,
    _FALLBACK_MODELS,
    _WEB_FETCH_BETA,
    MAX_PAUSE_CONTINUES,
    WEB_FETCH_TOOL,
    WEB_SEARCH_TOOL,
    ClaudeMixin,
    create_client,
)
from .context import PromptMixin
from .core import MEMORY_TIMEOUT, Brain
from .fallbacks import (
    RETRY_CLAUDE_KEY_SECONDS,
    RETRY_CLAUDE_SECONDS,
    SAID_BACKUP,
    SAID_BOTH_DOWN,
    SAID_CLAUDE_DOWN,
    SAID_NO_KEY,
    _key_or_credit,
    claude_unavailable,
)
from .helpers import (
    _CACHE,
    _cache_history,
    _cost_of,
    _cut_to_sentence,
    _error_result,
    _split_tail,
    _strip_stamp,
    _text_of,
)
from .local import (
    BACKUP_HISTORY_TURNS,
    BACKUP_MAX_TOKENS,
    BACKUP_PROMPT,
    BACKUP_TOOLS_PROMPT,
    CHARS_PER_TOKEN,
    CONTEXT_ENV,
    DEFAULT_CONTEXT_TOKENS,
    LOCAL_RESULT_CHARS,
    LOCAL_WORDS_MAX_TOKENS,
    MAX_TURN_CHARS,
    SAID_LOCAL_CANT,
    SAID_LOCAL_PAUSED,
    LocalBrainMixin,
    _context_chars,
)
from .phrases import (
    BRIEF_NOTE,
    REFUSAL_REPLY,
    TOOL_BLOCKED,
    TOOL_DECLINED,
    TOOL_FAILURES,
    TOOL_FILLERS,
    TOOL_TIMEOUT,
    VOICE_LOCK_CANT_CHECK,
    VOICE_LOCK_CANT_CHECK_AGAIN,
    VOICE_LOCK_LOWER,
    VOICE_LOCK_NO_AUDIO,
    VOICE_LOCK_NO_MATCH,
    VOICE_LOCK_NO_PRINT,
    VOICE_LOCK_RESULT,
    VOICE_LOCK_TOO_SHORT,
    VOICE_LOCK_TOO_SHORT_HOTKEY,
    pick_phrase,
    voice_lock_line,
)
from .prompts import (
    BROWSER_PROMPT,
    DAYLOG_OFF_PROMPT,
    DAYLOG_ON_PROMPT,
    LANGUAGE_LINES,
    LANGUAGE_NOTES,
    MAIL_READ_ONLY_LINE,
    MAIL_SEND_NOTE,
    OFFICE_LESSONS_PROMPT,
    OWNER_RULES_PROMPT,
    REPLY_LENGTH_LINES,
    SUMMARY_PROMPT,
    SYSTEM_PROMPT,
    WEB_FETCH_NOTE,
    WEB_SEARCH_OFF,
    WEB_SEARCH_ON,
)
from .sources import MAX_SOURCES, SourcesMixin
from .toolcalls import (
    ACTION_SOURCE,
    MAX_IMAGE_B64_CHARS,
    MAX_TOOL_RESULT_CHARS,
    PAUSED_RESULT,
    ToolCallMixin,
    ToolOutcome,
    _RaisedCall,
)

__all__ = [
    "ACTION_SOURCE", "BACKUP_HISTORY_TURNS", "BACKUP_MAX_TOKENS", "BACKUP_PROMPT", "BACKUP_TOOLS_PROMPT",
    "BROWSER_PROMPT", "BRIEF_NOTE", "BackupReplyMixin", "Brain", "CHARS_PER_TOKEN", "CONTEXT_ENV", "ClaudeMixin",
    "DAYLOG_OFF_PROMPT", "DAYLOG_ON_PROMPT", "DEFAULT_CONTEXT_TOKENS", "LOCAL_RESULT_CHARS",
    "LOCAL_WORDS_MAX_TOKENS", "LANGUAGE_LINES", "LANGUAGE_NOTES", "LocalBrainMixin", "MAIL_READ_ONLY_LINE",
    "MAIL_SEND_NOTE", "MAX_IMAGE_B64_CHARS",
    "MAX_PAUSE_CONTINUES", "MAX_SOURCES", "MAX_TOOL_RESULT_CHARS", "MAX_TURN_CHARS", "MEMORY_TIMEOUT",
    "OFFICE_LESSONS_PROMPT", "OWNER_RULES_PROMPT", "PAUSED_RESULT", "PromptMixin", "REFUSAL_REPLY",
    "REPLY_LENGTH_LINES",
    "RETRY_CLAUDE_KEY_SECONDS", "RETRY_CLAUDE_SECONDS", "SAID_BACKUP", "SAID_BOTH_DOWN", "SAID_CLAUDE_DOWN",
    "SAID_LOCAL_CANT", "SAID_LOCAL_PAUSED", "SAID_NO_KEY", "SUMMARY_PROMPT", "SYSTEM_PROMPT", "SourcesMixin",
    "TOOL_BLOCKED", "TOOL_DECLINED", "TOOL_FAILURES", "TOOL_FILLERS", "TOOL_TIMEOUT", "ToolCallMixin",
    "ToolOutcome", "VOICE_LOCK_CANT_CHECK", "VOICE_LOCK_CANT_CHECK_AGAIN", "VOICE_LOCK_LOWER",
    "VOICE_LOCK_NO_AUDIO", "VOICE_LOCK_NO_MATCH", "VOICE_LOCK_NO_PRINT", "VOICE_LOCK_RESULT",
    "VOICE_LOCK_TOO_SHORT", "VOICE_LOCK_TOO_SHORT_HOTKEY", "WEB_FETCH_NOTE", "WEB_FETCH_TOOL", "WEB_SEARCH_OFF",
    "WEB_SEARCH_ON", "WEB_SEARCH_TOOL", "_CACHE", "_FALLBACK_BETA", "_FALLBACK_MODELS", "_JSON_TYPES",
    "_RaisedCall", "_WEB_FETCH_BETA", "_cache_history", "_check_args", "_context_chars", "_cost_of",
    "_cut_to_sentence", "_error_result", "_key_or_credit", "_split_tail", "_strip_stamp", "_text_of",
    "_type_problem", "claude_unavailable", "create_client", "pick_phrase", "voice_lock_line",
]
