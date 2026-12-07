"""Reading a local brain's reply as tool calls (#50), moved out of local_tools.py (#1733).

Pure text handling, no tools: `parse` turns a reply into calls, a plain answer or a problem. Import these names
from `arvex.local_tools`, which re-exports them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

MAX_CALLS = 2
_FENCE = re.compile(r"```[a-zA-Z]*\s*(.*?)(?:```|$)", re.S)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")
_PY_WORDS = re.compile(r"\b(True|False|None)\b")
_JSON_WORDS = {"True": "true", "False": "false", "None": "null"}
_CALL_KEYS = frozenset(("tool", "args", "name", "arguments"))  # "name"/"arguments" is Qwen's own shape


@dataclass
class Call:
    name: str
    args: dict


@dataclass
class Parsed:
    """A reply: calls to check, or a plain answer (`text`), or a problem to send back once."""

    calls: list[Call]
    text: str | None
    problem: str | None


def starts_call(text: str) -> bool:
    """Whether a reply's first visible character opens a call: a JSON object or list, or a code fence."""
    return text.lstrip()[:1] in ("{", "[", "`")


def _cleanup(text: str) -> str:
    """One repair of almost-JSON: single quotes, trailing commas, Python's True/False/None."""
    if '"' not in text:
        text = text.replace("'", '"')
    text = _TRAILING_COMMA.sub(r"\1", text)
    return _PY_WORDS.sub(lambda m: _JSON_WORDS[m.group(1)], text)


def _load(text: str):
    """The first JSON value in `text`, cleaned up once if it doesn't parse. ValueError if it still doesn't."""
    decoder = json.JSONDecoder()
    try:
        return decoder.raw_decode(text)[0]
    except ValueError:
        pass
    end = max(text.rfind("}"), text.rfind("]"))
    return decoder.raw_decode(_cleanup(text[:end + 1] if end >= 0 else text))[0]


def parse(reply: str) -> Parsed:
    """A reply as calls, a plain answer or a problem. A reply that doesn't start like a call is a plain
    answer, unless it holds a fenced block or a `"tool"` object (a small model's "Sure! ```json ...```")."""
    text = reply.strip()
    fenced = _FENCE.search(text)
    if not starts_call(text) and fenced is None and not re.search(r"""\{\s*["']tool["']""", text):
        return Parsed([], text, None)
    body = fenced.group(1) if fenced is not None else text
    start = min((i for i in (body.find("{"), body.find("[")) if i >= 0), default=-1)
    if start < 0:
        return Parsed([], None, "the reply is not JSON")
    try:
        value = _load(body[start:])
    except ValueError:
        return Parsed([], None, "the reply is not valid JSON")
    items = value if isinstance(value, list) else [value]
    if not items:
        return Parsed([], None, "the list of calls is empty")
    if len(items) > MAX_CALLS:
        return Parsed([], None, f"at most {MAX_CALLS} calls")
    calls = []
    for item in items:
        if not isinstance(item, dict) or not (set(item) <= _CALL_KEYS):
            return Parsed([], None, 'each call must be an object with only "tool" and "args"')
        name = item.get("tool", item.get("name"))
        args = item.get("args", item.get("arguments"))
        if not isinstance(name, str) or not name.strip():
            return Parsed([], None, 'each call needs a "tool" name')
        calls.append(Call(name.strip(), {} if args is None else args))
    return Parsed(calls, None, None)
