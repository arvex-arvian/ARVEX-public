"""When Claude can't answer: the lines said and how long the backup brain stands in."""

from __future__ import annotations

SAID_BACKUP = "Claude's budget is used up this month, so my backup brain is answering. "
SAID_CLAUDE_DOWN = "I can't reach Claude just now, so my backup brain is answering. "
# Offline fallback (#170): after Claude fails, the backup answers straight away for a while instead of every turn
# waiting for Claude to time out again. Then Claude is tried again.
SAID_BOTH_DOWN = "I can't reach Claude or my backup brain just now. My built-in commands still work."
RETRY_CLAUDE_SECONDS = 60.0  # no connection, overloaded, rate limited
RETRY_CLAUDE_KEY_SECONDS = 600.0  # a refused key or no credit doesn't fix itself in a minute
SAID_NO_KEY = "I can't answer that: there's no Claude key and no backup brain set up. My built-in commands still work."


def _key_or_credit(exc: Exception) -> bool:
    """A refused key or an empty credit balance, as opposed to a network or server problem."""
    status = getattr(exc, "status_code", 0) or 0
    return status in (401, 402, 403) or (status == 400 and "credit balance" in str(exc).lower())


def claude_unavailable(exc: Exception) -> bool:
    """Whether a Claude error means Claude can't answer now (no connection, a server or overload error, a
    rate limit, a rejected key or no credit left), rather than a mistake in the request."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return False
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return True
    if isinstance(exc, anthropic.APIStatusError):
        status = getattr(exc, "status_code", 0) or 0
        if status in (401, 402, 403, 429) or status >= 500:
            return True
        return status == 400 and "credit balance" in str(exc).lower()
    return False
