"""Tool calls from the local brain (#50): a few SAFE tools, a JSON reply in plain text, and a strict check.

The local brain (Ollama qwen2.5:3b and the like) may call only `allowed()`: `LOCAL_TOOLS`, all SAFE, all
reversible, none reading private data, plus the screen and webcam tools when a local vision model is set (#35;
the picture is described on this PC and only the description reaches the brain).
It replies with one JSON object `{"tool": ..., "args": {...}}`, a list of at most
`MAX_CALLS` of them, or plain words. Every call is checked before any of them runs: on the list, registered and
switched on, and its arguments match the tool's schema exactly (`_check_args(strict=True)`). Text that is only
almost a call (a code fence, single quotes, a trailing comma) is cleaned up once. A call that is still wrong
goes back to the model once with the error; if the answer is still wrong, nothing runs and the caller hands
over (to Claude in local first, a plain "I can't" in backup mode).

Off by default: `ARVEX_LOCAL_TOOLS`, or "let the free brain use tools" / "keep tools with Claude", saved with
the brain sources (`arvex.sources`). Never for a free cloud brain or a guest; the brain checks both.
"""

from __future__ import annotations

import asyncio
import logging

from .brain import CHARS_PER_TOKEN, _check_args, _context_chars
from .local_tools_parse import MAX_CALLS, Call, Parsed, parse, starts_call  # noqa: F401  re-exported (#1733)
from .providers import ProviderError
from .providers.base import collect

log = logging.getLogger(__name__)

# Hard-coded, in prompt order. Only a local vision model (`allowed()`, #35) widens it, and only to the screen and
# webcam. Email, memory, contacts and PC control are never offered to a local brain.
LOCAL_TOOLS = ("get_weather", "lists", "set_face", "set_voice", "sleep", "about_arvex")
MAX_BLOCK_CHARS = 900  # the tool block in the system prompt, about 300 tokens of a 2048-token context
REPAIR_MAX_TOKENS = 200
PASS_WORD = "PASS"
# Short descriptions for a small model; the full ones are written for Claude and are too long here.
DESCRIPTIONS = {
    "get_weather": "the weather now and today's high and low. Leave city out for the home city",
    "lists": "shopping, to-do and other lists. add needs items, complete needs item",
    "set_face": "change your face on screen",
    "set_voice": "change how you sound",
    "sleep": "you go to sleep until called, never the PC",
    "about_arvex": "look up your own settings, changelog, roadmap or docs",
}
# Tighter than the tool's own schema for a local brain: about_arvex's code topics return text written for Claude.
NARROWER_ENUMS = {"about_arvex": {"topic": ("settings", "changelog", "roadmap", "docs")}}
# Calls the schema allows but that can't mean anything: "add nothing to the list".
_NEEDS = {("lists", "add"): "items", ("lists", "complete"): "item"}


def enabled() -> bool:
    """The saved voice choice, else ARVEX_LOCAL_TOOLS (default off). An unreadable switch file means off."""
    from .sources import switches

    try:
        return switches().local_tools
    except Exception as exc:  # noqa: BLE001 - tools stay with Claude when in doubt
        log.warning("The brain sources couldn't be read (%s); local tools stay off", type(exc).__name__)
        return False


def allowed() -> tuple[str, ...]:
    """LOCAL_TOOLS, plus looking at the screen and through the webcam when a local vision model is set (#35)."""
    from .vision_local import VISION_TOOLS, vision_from_env

    return LOCAL_TOOLS + (VISION_TOOLS if vision_from_env() is not None else ())


def offered(registry, policy) -> list:
    """The allowlisted tools that are registered and switched on, in prompt order."""
    if registry is None:
        return []
    tools = (registry.get(name) for name in allowed())
    return [t for t in tools if t is not None and policy.is_enabled(t.name)]


def _vision_line(name: str) -> str:
    from .vision_local import DESCRIPTIONS as VISION

    return VISION.get(name, name)


def _schema(tool) -> dict:
    """The tool's schema, with the narrower enums for a local brain."""
    narrower = NARROWER_ENUMS.get(tool.name)
    schema = tool.input_schema
    if not narrower:
        return schema
    props = {k: ({**v, "enum": list(narrower[k])} if k in narrower else v)
             for k, v in schema.get("properties", {}).items()}
    return {**schema, "properties": props}


def _arg_line(key: str, spec: dict, required: bool) -> str:
    if "enum" in spec:
        kind = "|".join(str(v) for v in spec["enum"])
    elif spec.get("type") == "array":
        kind = "list of text"
    else:
        kind = "text" if spec.get("type") == "string" else str(spec.get("type", "text"))
    return f"{key} ({kind}{'' if required else ', optional'})"


def tool_block(registry, policy) -> str:
    """The tools part of the local system prompt, one line per tool; '' when none is offered. The same every
    turn, so Ollama can reuse the prompt prefix."""
    lines = []
    for tool in offered(registry, policy):
        schema = _schema(tool)
        required = set(schema.get("required", []))
        props = schema.get("properties", {})
        if tool.name == "about_arvex":  # depth is for the explain topic only
            props = {k: v for k, v in props.items() if k != "depth"}
        args = ", ".join(_arg_line(k, v, k in required) for k, v in props.items()) or "none"
        lines.append(f"- {tool.name}: {DESCRIPTIONS.get(tool.name) or _vision_line(tool.name)}. args: {args}")
    if not lines:
        return ""
    return ("To use a tool, reply with only JSON, for example "
            '{"tool": "lists", "args": {"action": "add", "items": ["milk"]}}, '
            f"or a list of at most {MAX_CALLS} of those. Otherwise reply in plain words. Tools:\n" + "\n".join(lines))


def validate(call: Call, registry, policy) -> str:
    """'' when the call may go to the gate, else the problem (safe to send back to the model)."""
    if call.name not in allowed():
        return f"there is no tool called {call.name[:40]!r}"
    tool = registry.get(call.name) if registry is not None else None
    if tool is None or not policy.is_enabled(call.name):
        return f"the tool {call.name!r} is not available"
    problem = _check_args(_schema(tool), call.args, strict=True)
    if problem:
        return f"{call.name}: {problem}"
    needed = _NEEDS.get((call.name, call.args.get("action")))
    if needed and not call.args.get(needed):
        return f"{call.name}: {call.args['action']} needs {needed!r}"
    return ""


def _problem(parsed: Parsed, registry, policy) -> str:
    if parsed.problem:
        return parsed.problem
    return next((p for p in (validate(c, registry, policy) for c in parsed.calls) if p), "")


def follow_up(system: str, messages: list[dict], extra: list[dict], max_tokens: int) -> list[dict]:
    """`messages` then `extra`, cut to fit the local brain's context with room for a `max_tokens` reply: the oldest
    turns are dropped first, and the question (the last of `messages`) is always kept."""
    budget = (_context_chars() - len(system) - max_tokens * CHARS_PER_TOKEN
              - sum(len(m["content"]) for m in extra))
    kept = list(messages)
    while len(kept) > 1 and sum(len(m["content"]) for m in kept) > budget:
        kept.pop(0)
        while len(kept) > 1 and kept[0]["role"] != "user":
            kept.pop(0)
    return [*kept, *extra]


async def propose(backup, system: str, messages: list[dict], raw: str, registry, policy,
                  seconds: float) -> tuple[Parsed, str]:
    """The checked calls in the local brain's reply `raw`, after at most one repair try, and the raw reply they
    came from. Plain words come back as `text`. A call that is still wrong comes back with no calls and the
    problem: the caller hands over and nothing runs. All calls are checked before any runs, so a pair is never
    half run. `seconds` caps the repair call."""
    parsed = parse(raw)
    if parsed.text is not None:
        return parsed, raw
    problem = _problem(parsed, registry, policy)
    if not problem:
        return parsed, raw
    log.info("Local tools: the call was refused; asking the local brain once more")
    log.debug("Local tools: %s", problem)
    retry = follow_up(system, messages, [
        {"role": "assistant", "content": raw.strip()},
        {"role": "user", "content": f"Error: {problem}. Reply with a corrected call, or {PASS_WORD}."}],
        REPAIR_MAX_TOKENS)
    try:
        raw = await asyncio.wait_for(collect(backup.stream(system, retry, REPAIR_MAX_TOKENS)),
                                     timeout=max(seconds, 0.0))
    except (ProviderError, asyncio.TimeoutError) as exc:
        return Parsed([], None, f"no repair ({type(exc).__name__})"), raw
    parsed = parse(raw)
    if parsed.text is not None:  # a pass, or words instead of the corrected call
        return Parsed([], None, "no corrected call"), raw
    problem = _problem(parsed, registry, policy)
    if problem:
        log.debug("Local tools: still wrong after the repair: %s", problem)
        return Parsed([], None, problem), raw
    return parsed, raw
