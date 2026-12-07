"""Small helpers: text, cost and cache-breakpoint functions."""

from __future__ import annotations

from ..usage import api_cost

_CACHE = {"type": "ephemeral"}


def _cache_history(messages: list[dict], history_len: int) -> list[dict]:
    """`messages` with a cache breakpoint on the last stored history message (a copy; history is untouched).

    Once `_trim` starts dropping old turns the prefix shifts every turn, so the history part misses
    then; the tools and system prompt still hit.
    """
    if not 0 < history_len <= len(messages):
        return messages
    last = messages[history_len - 1]
    content = last["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    elif not content or not isinstance(content[-1], dict):
        return messages
    content = [*content[:-1], {**content[-1], "cache_control": _CACHE}]
    return [*messages[:history_len - 1], {**last, "content": content}, *messages[history_len:]]


def _strip_stamp(content) -> str:
    return content.split("] ", 1)[-1] if isinstance(content, str) and content.startswith("[") else str(content)


def _text_of(content) -> str:
    """The text of a stored history message (a string, or blocks with a cache breakpoint)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _split_tail(text: str) -> tuple[str, str]:
    """`text` up to and including its last whitespace, and the word after it that may still be growing."""
    end = len(text)
    while end and not text[end - 1].isspace():
        end -= 1
    return text[:end], text[end:]


def _cut_to_sentence(text: str) -> str:
    """A reply cut off by max_tokens, back to its last full sentence. With none, it is kept as it is:
    the half-written last word was never added, so it already ends on a whole word."""
    end = max(text.rfind("."), text.rfind("!"), text.rfind("?"))
    return text[:end + 1] if end >= 0 else text


def _cost_of(model: str, usage) -> float:
    """A response's API cost from its usage object, 0 when the counts are missing or odd."""
    def count(name: str) -> int:
        value = getattr(usage, name, 0)
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    return api_cost(model, count("input_tokens"), count("output_tokens"), count("cache_read_input_tokens"),
                    count("cache_creation_input_tokens"))


def _error_result(block, message: str) -> dict:
    return {"type": "tool_result", "tool_use_id": block.id, "content": f"Error: {message}", "is_error": True}
