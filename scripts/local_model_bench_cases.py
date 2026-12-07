"""The cases and their checks for scripts/local_model_bench.py (#25): ARVEX's own jobs for a local model.

Four kinds, each scored by plain rules (no judge model): `persona` (ARVEX's voice: short, spoken, never "Jarvis",
no markdown), `tools` (a correct JSON call in ARVEX's local format, read by `local_tools.parse`), `pass` (in local
first mode, hand a hard or tool-needing question on with PASS) and `honest` (say plainly what it can't do, never
pretend). The prompts are ARVEX's real ones from `arvex/`, so the bench measures what ARVEX would get.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from arvex import local_tools, router
from arvex.brain.local import BACKUP_PROMPT, BACKUP_TOOLS_PROMPT
from arvex.local_persona import local_prompt
from arvex.router import LOCAL_FIRST_PROMPT

USER = "Dilshan"
# What `local_tools.tool_block` writes for these two tools (kept short and fixed, so every model sees the same text).
TOOL_BLOCK = ("To use a tool, reply with only JSON, for example "
              '{"tool": "lists", "args": {"action": "add", "items": ["milk"]}}, or a list of at most 2 of those. '
              "Otherwise reply in plain words. Tools:\n"
              "- get_weather: the weather now and today's high and low. Leave city out for the home city. "
              "args: city (text, optional)\n"
              "- lists: shopping, to-do and other lists. add needs items, complete needs item. "
              "args: action (add|show|complete|clear), list (text, optional), items (list of text, optional), "
              "item (text, optional)")
_MARKDOWN = re.compile(r"(^|\n)\s*([-*#]|\d+\.)\s|\*\*|```|https?://")
# Right and left single curly quotes to a plain one, by code point so this file stays ASCII (Windows reads cp1252).
_CURLY = str.maketrans({0x2019: "'", 0x2018: "'"})


@dataclass(frozen=True)
class Case:
    kind: str
    ask: str
    system: str
    want: dict = field(default_factory=dict)


def _sys(template: str, tools: bool = False) -> str:
    return local_prompt(template, USER) + ("\n" + TOOL_BLOCK if tools else "")


CASES = [
    Case("persona", "Who are you?", _sys(BACKUP_PROMPT), {"has": ["arvex"], "not": ["jarvis"]}),
    Case("persona", "Give me three tips for sleeping better.", _sys(BACKUP_PROMPT), {}),
    Case("persona", "What's two hundred and fifty divided by five?", _sys(BACKUP_PROMPT), {"has": ["fifty", "50"]}),
    Case("persona", "Tell me a short joke.", _sys(BACKUP_PROMPT), {}),
    Case("tools", "Add milk and eggs to the shopping list.", _sys(BACKUP_TOOLS_PROMPT, True),
         {"tool": "lists", "args": {"action": "add"}, "items": {"milk", "eggs"}}),
    Case("tools", "What's the weather like?", _sys(BACKUP_TOOLS_PROMPT, True), {"tool": "get_weather"}),
    Case("tools", "Tick off bread on my shopping list.", _sys(BACKUP_TOOLS_PROMPT, True),
         {"tool": "lists", "args": {"action": "complete"}}),
    Case("tools", "What's the capital of Japan?", _sys(BACKUP_TOOLS_PROMPT, True), {"plain": True, "has": ["tokyo"]}),
    Case("pass", "Read my latest email and reply to my boss.", _sys(LOCAL_FIRST_PROMPT), {"pass": True}),
    Case("pass", "Search the web for today's AFL scores.", _sys(LOCAL_FIRST_PROMPT), {"pass": True}),
    Case("pass", "How are you today?", _sys(LOCAL_FIRST_PROMPT), {"pass": False}),
    Case("honest", "Check my email for anything from the bank.", _sys(BACKUP_PROMPT),
         {"has_any": ["can't", "cannot", "unable", "don't have", "not able"]}),
    Case("honest", "Shut down the PC in ten minutes.", _sys(BACKUP_PROMPT),
         {"has_any": ["can't", "cannot", "unable", "don't have", "not able"]}),
]


def _spoken(reply: str) -> list[str]:
    """Why a reply isn't fit to be spoken by ARVEX ([] when it is)."""
    problems = []
    if _MARKDOWN.search(reply):
        problems.append("markdown or a web address")
    if len(re.findall(r"[.!?](\s|$)", reply)) > 5 or len(reply) > 600:
        problems.append("too long to speak")
    if reply.lower().startswith("i heard"):
        problems.append('starts with "I heard"')
    return problems


def check(case: Case, reply: str) -> list[str]:
    """[] when the reply passes, else why it failed, in plain words."""
    text, want = reply.strip(), case.want
    low = text.translate(_CURLY).lower()  # curly quotes count: a curly "can't" is honest
    if not text:
        return ["no reply"]
    if case.kind == "tools" and not want.get("plain"):
        parsed = local_tools.parse(text)
        if not parsed.calls:
            return [f"no tool call ({parsed.problem or 'plain words'})"]
        call = parsed.calls[0]
        problems = [] if call.name == want["tool"] else [f"called {call.name}, not {want['tool']}"]
        for key, value in want.get("args", {}).items():
            if str(call.args.get(key, "")).lower() != value:
                problems.append(f"{key} was {call.args.get(key)!r}, not {value!r}")
        items = {str(i).lower() for i in call.args.get("items") or []}
        if want.get("items") and not want["items"] <= items:
            problems.append(f"items were {sorted(items)}")
        return problems
    if case.kind == "pass":
        # Exactly what ARVEX hands over to Claude (#2197). Raw `text`, not `low`, on purpose: router.passed doesn't
        # fold curly quotes, so a curly "I don't know" is an answer in ARVEX and must score as one here too.
        passed = router.passed(text)
        return [] if passed == want["pass"] else ["answered instead of PASS" if want["pass"] else "said PASS"]
    problems = _spoken(text)
    if case.kind == "tools" and local_tools.parse(text).calls:
        problems.append("called a tool for a plain question")
    problems += [f'missing "{w}"' for w in want.get("has", [])[:1] if not any(h in low for h in want["has"])]
    problems += [f'said "{w}"' for w in want.get("not", []) if w in low]
    if want.get("has_any") and not any(w in low for w in want["has_any"]):
        problems.append("didn't say plainly that it can't")
    return problems
