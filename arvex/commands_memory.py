# Commands about the notes of past chats, the action log and what ARVEX remembers.
# Part of arvex/commands.py (#1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS

_NOTES =r"(?:notes|summaries)"
_CHATS = r"(?:chats|conversations|talks)"
_OF_CHATS = rf"(?: (?:of|about|from))?(?: (?:our|my))?(?: {_CHATS})?"
_KEEPING = r"(?:keeping|taking|saving|making|writing)"
_PAST = r"(?:past|old|previous|earlier)"
_SUMMARY_PATTERNS = (
    ("off", rf"(?:stop|quit) {_KEEPING} {_NOTES}{_OF_CHATS}"),
    ("off", rf"stop summari[sz]ing(?: (?:our|my))?(?: {_CHATS})?"),
    ("off", rf"dont (?:keep|save|take|make|write) {_NOTES}{_OF_CHATS}"),
    ("off", rf"dont (?:save|keep|remember) (?:our|my) {_CHATS}"),
    ("on", rf"(?:start|begin|resume|carry on|go back to) {_KEEPING} {_NOTES}{_OF_CHATS}(?: again)?"),
    ("on", rf"(?:keep|save|take) {_NOTES}{_OF_CHATS}(?: again)?"),
    ("forget", rf"(?:forget|delete|clear|erase|remove) (?:all )?(?:of )?(?:our|my) {_PAST} {_CHATS}"),
    ("forget", rf"(?:forget|delete|clear|erase|remove) (?:all )?(?:the )?{_NOTES} (?:of|about|from) "
               rf"(?:our|my)(?: {_PAST})? {_CHATS}"),
)
_SUMMARY_QUESTION_STARTS = {"why", "what", "how", "when", "who", "which", "where", "is", "are", "does", "did",
                            "do", "can"}


def summary_command(text: str) -> str | None:
    """"off", "on" or "forget" for a spoken request about notes of past chats, else None.

    Strict: a short sentence that is not a question and names the notes or the past chats.
    "Forget that" and "clear the history" are not this; questions that mention it go to Claude.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|hey|ok|okay)\b", " ", t)
    t = " ".join(t.replace("do not", "dont").split())
    if not t or len(t.split()) > _MAX_WORDS or t.split()[0] in _SUMMARY_QUESTION_STARTS:
        return None
    for action, pattern in _SUMMARY_PATTERNS:
        if re.fullmatch(pattern, t):
            return action
    return None


_ACTIONS_PATTERNS = (
    r"what (?:did|have) you (?:do|done)(?: so far)?(?: today)?",
    r"what (?:have you been|were you) up to(?: today)?",
    r"what (?:actions|things) (?:did|have) you (?:take|taken|do|done)(?: today)?",
    r"what (?:did|have) you (?:do|done) (?:on|with) (?:my|the) (?:pc|computer)(?: today)?",
)


def actions_command(text: str) -> bool:
    """True for "what did you do today?" or "what have you done?": a question about the action log."""
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|tell me|hey|ok|okay)\b", " ", t)
    t = " ".join(t.split())
    return bool(t) and any(re.fullmatch(p, t) for p in _ACTIONS_PATTERNS)


_WIPE_VERB = r"(?:forget|erase|wipe|delete|clear)"
_MEMORY_NOUN = r"(?:memories|memory|notes|facts)"
_MEMORY_PATTERNS = (
    ("list", (
        r"what (?:do|did|have) you (?:remember|remembered|know|learned|learnt|saved|stored)(?: about me| on me)?",
        r"what do you have (?:on me|on file|saved|stored)(?: about me)?",
        r"(?:list|read|read out|read back|tell me) (?:me )?(?:all )?(?:my |your |the )?(?:memories|notes|facts)",
        r"(?:whats|what is) on file(?: about me)?",
    )),
    ("forget_all", (
        rf"{_WIPE_VERB} (?:absolutely )?(?:everything|all)(?: you (?:know|remember|have))?(?: about me)?",
        rf"{_WIPE_VERB} (?:all )?(?:of )?(?:my|your|the) {_MEMORY_NOUN}(?: about me)?",
        rf"{_WIPE_VERB} (?:everything|all) (?:you have )?(?:on file|saved|stored)",
    )),
    ("show", (
        rf"(?:show|open|display|bring up|pull up) (?:me )?(?:my |your |the )?{_MEMORY_NOUN}(?: page| list| panel)?",
        r"show (?:me )?what you (?:remember|know)",
    )),
    ("close", (
        r"(?:close|hide|dismiss) (?:that|this|it|the (?:page|panel|list))",
        rf"(?:close|hide|dismiss) (?:the |my |your )?{_MEMORY_NOUN}(?: page| list| panel)?",
    )),
)


def memory_command(text: str) -> tuple[str, str] | None:
    """A spoken request about what ARVEX remembers: ("list" | "forget_all" | "show" | "close", ""), else None.

    Strict like ``face_command``: only whole short sentences count. "Forget my address" is not
    here; Claude handles it with the forget tool. Forget-all is matched here, in code, so it
    never depends on what Claude decides to call.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|hey|now|sir)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    for kind, patterns in _MEMORY_PATTERNS:
        if any(re.fullmatch(p, t) for p in patterns):
            return (kind, "")
    return None
