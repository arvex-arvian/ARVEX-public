# On/off switches: web search, the wake word, desktop notifications, interruptions and the console.
# Part of arvex/commands.py (#1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS, _QUESTION_STARTS, _plain

SEARCH_ON_REPLY = "Web search is on."
SEARCH_OFF_REPLY = "Web search is off. I'll answer from what I know."
_SEARCH = (r"(?:the )?(?:web search|search(?:ing)? the (?:web|internet)|online search|searching online"
           r"|internet search)")
_SEARCH_OFF = (rf"(?:turn|switch|shut) off {_SEARCH}", rf"(?:turn|switch|shut) {_SEARCH} off",
               rf"(?:stop|disable|no more|no) {_SEARCH}", rf"{_SEARCH} off")
_SEARCH_ON = (rf"(?:turn|switch) on {_SEARCH}(?: again)?", rf"(?:turn|switch) {_SEARCH} (?:back )?on(?: again)?",
              rf"(?:start|enable|resume) {_SEARCH}(?: again)?", rf"{_SEARCH} (?:back )?on(?: again)?")


def web_search_command(text: str) -> bool | None:
    """True to turn web search on, False to turn it off, None if the request isn't about it.

    Strict: the whole utterance must be the switch (bar "ARVEX" and "please"), so "search the web
    for bus stop times" or "search the web for news on Mars" go to Claude as a search.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower())
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)  # the wake word, if it was heard
    t = re.sub(r"\b(please|can you|could you|will you|would you|now)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if any(re.fullmatch(p, t) for p in _SEARCH_OFF):
        return False
    if any(re.fullmatch(p, t) for p in _SEARCH_ON):
        return True
    return None


WAKE_OFF = "Wake word off. Use the hotkey when you need me."
WAKE_ALREADY_OFF = "The wake word is already off. The hotkey still works."
WAKE_ON = "I'm listening for my name again."
WAKE_ALREADY_ON = "I'm already listening for my name."
WAKE_NEVER_BUILT = (
    "The wake word was switched off when I started, so I can't turn it on from here. The hotkey still works."
)

_WAKE_OFF_PATTERNS = (
    r"stop listening for (your name|the wake word)",
    r"go quiet",
)
_WAKE_ON_PATTERNS = (
    r"listen for (your name|the wake word) again",
    r"start listening for (your name|the wake word)",
)


def wake_command(text: str) -> str | None:
    """"off" to stop answering to the wake word, "on" to start again, else None.

    Strict: the whole utterance must be the phrase (bar "ARVEX" and "please"), so
    "stop", "go quiet in the meeting" and "why did you stop listening" go elsewhere.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if any(re.fullmatch(p, t) for p in _WAKE_OFF_PATTERNS):
        return "off"
    if any(re.fullmatch(p, t) for p in _WAKE_ON_PATTERNS):
        return "on"
    return None


TOASTS_OFF = "Desktop notifications off. I'll still tell you out loud or on the face."
TOASTS_ALREADY_OFF = "Desktop notifications are already off."
TOASTS_ON = "Desktop notifications are back on."
TOASTS_ALREADY_ON = "Desktop notifications are already on."

_TOASTS = r"(desktop |windows )(notifications|pop ?ups|toasts)"
_TOASTS_OFF_PATTERNS = (
    rf"(turn|switch) off {_TOASTS}",
    rf"(turn|switch) {_TOASTS} off",
    rf"(stop|disable) (the )?{_TOASTS}",
)
_TOASTS_ON_PATTERNS = (
    rf"(turn|switch) on {_TOASTS}",
    rf"(turn|switch) {_TOASTS} (back )?on",
    r"(turn|switch) (desktop |windows )?(notifications|pop ?ups|toasts|them) back on",
    rf"(enable|start) (the )?{_TOASTS}",
)


def desktop_toasts_command(text: str) -> str | None:
    """"off" for "turn off desktop notifications", "on" for "turn them back on", else None.

    Strict like `wake_command`. Turning off needs the word "desktop" or "windows"; "turn them back on"
    is taken on its own because all it does is switch the pop-ups on.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if any(re.fullmatch(p, t) for p in _TOASTS_OFF_PATTERNS):
        return "off"
    if any(re.fullmatch(p, t) for p in _TOASTS_ON_PATTERNS):
        return "on"
    return None


def interruptions_command(text: str) -> bool | None:
    """True for "turn interruptions on", False for "turn interruptions off", None if it isn't one."""
    t = _plain(text)
    if len(t.split()) > _MAX_WORDS or not re.search(r"\b(interruptions?|barge in|bargein)\b", t):
        return None
    if t.startswith(_QUESTION_STARTS):
        return None
    if re.search(r"\b(off|disable|stop|no more|don ?t)\b", t):
        return False
    if re.search(r"\b(on|enable|allow|back)\b", t):
        return True
    return None


_CONSOLE = r"(?:the |your |my )?(?:console|terminal|log window|green window)"
_CONSOLE_OPEN = (
    rf"(?:open|show|bring up|bring back|put up|display|turn on|switch on|start|launch|give me) {_CONSOLE}"
    rf"(?: on screen \w+| on| up)?",
    rf"(?:turn|switch|put) {_CONSOLE} (?:on|up)",
    rf"{_CONSOLE} on",
)
_CONSOLE_HIDE = (
    rf"(?:close|hide|minimi[sz]e|put away|remove|clear away|turn off|switch off) {_CONSOLE}",
    rf"(?:turn|switch) {_CONSOLE} off",
    rf"{_CONSOLE} off",
)


def console_command(text: str) -> str | None:
    """"open" for "open console", "hide" for "hide the console", else None. Questions go to Claude."""
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+|ok\s+|okay\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|now|for me|again)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    if any(re.fullmatch(p, t) for p in _CONSOLE_OPEN):
        return "open"
    if any(re.fullmatch(p, t) for p in _CONSOLE_HIDE):
        return "hide"
    return None
