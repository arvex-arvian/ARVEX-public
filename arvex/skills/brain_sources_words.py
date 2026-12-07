"""What the brain sources skill hears and says (#963, #47, #50): its commands and spoken lines.

Moved out of `brain_sources.py` (#1752); `from arvex.skills.brain_sources import X` still works for every name here.
"""

from __future__ import annotations

import re

from ..usage import API, FREE, MAX

NAMES = {API: "the API", MAX: "the Max plan", FREE: "free models"}
SAID_ON = {API: "Okay, I'll use the API again.",
           MAX: "Okay, work jobs will use the Max plan, up to the daily cap.",
           FREE: "Okay, I'll use free models where one is set up."}
SAID_OFF = {API: "Okay, I've stopped using the API.",
            MAX: "Okay, work jobs won't use the Max plan. They'll use the API instead.",
            FREE: "Okay, free models are off."}
SAID_ALREADY = "{name} is already {state}."
SAID_LAST_API = ("I can't stop using the API yet: no free brain is set up to answer you instead. "
                 "I'll keep using it.")
SAID_TOOL_ON = "To turn a brain source on, please say it yourself, for example \"use the Max plan\"."
SAID_MAX_OFF = "The Max plan is off, so work jobs use the API."
SAID_LAST_FREE = "I can't stop using free models while the API is off, or I couldn't answer you."
# Local tools (#50): the local brain may use a few safe tools. Answered here, so it works with no Claude key.
LOCAL_TOOLS = "local_tools"
SAID_TOOLS_ON = ("Okay, my free brain on this PC may now use a few safe tools: the weather, your lists, "
                 "my face, my voice and sleep.")
SAID_TOOLS_OFF = "Okay, I'll keep tools with Claude."
SAID_TOOLS_ALREADY_ON = "My free brain can already use those tools."
SAID_TOOLS_ALREADY_OFF = "Tools are already kept with Claude."
# Local first (#47): easy questions go to the local brain, harder ones to Claude. Saved in .env by `router.save`.
LOCAL_FIRST = "local_first"
SAID_LF_ON = "Okay, local first is on. Easy questions stay on this PC, harder ones go to Claude."
SAID_LF_OFF = "Okay, local first is off."
SAID_LF_NO_LOCAL = "There's no local brain on this PC, so I can't. Run the local brain setup first."
SAID_LF_FREE_OFF = ("Local first is on, but free models are off, so Claude still answers. "
                    "Say 'use free models' when you want it.")
SAID_LF_NO_KEY = "There's no Claude key, so I'm already answering from this PC."
SAID_LF_OFF_NO_KEY = "Okay, local first is off. With no Claude key, I still answer from this PC."
SAID_LF_NOT_SAVED = " I couldn't save it, though, so it goes back after a restart."
SAID_NO_KEY_STATUS = "I'm using the free brain on this PC. There's no Claude key."
LF_STATUS_ON = "Local first is on, so easy questions stay on this PC."
LF_STATUS_PAUSED = "Local first is on but paused, because free models are off."
LF_STATUS_OFF = "Local first is off."

_MAX_WORDS = 10
_LEAD = re.compile(r"^(?:(?:hey|ok|okay|arvex|arvix|arvis|please|can you|could you|will you|would you)\s+)+")
_NAME = (r"(?P<name>(?:the )?(?:claude )?api(?: credit)?|claude max|(?:the )?max (?:plan|subscription)"
         r"|(?:the )?free (?:models?|brains?|ai))")
# Whole commands only: "use the API to check the weather" is a question for Claude, not a switch.
_OFF = (re.compile(rf"^(?:stop using|dont use|do not use|turn off|switch off|disable|pause) {_NAME}(?: please)?$"),
        re.compile(rf"^(?:turn|switch) {_NAME} off(?: please)?$"))
_ON = (re.compile(rf"^(?:start using|use|turn on|switch on|enable|resume|go back to) {_NAME}(?: again| back)?"
                  rf"(?: please)?$"),
       re.compile(rf"^(?:turn|switch) {_NAME}(?: back)? on(?: please)?$"))
_FREE_BRAIN = r"(?:the )?(?:free|local|backup) (?:brains?|models?|ai)"
_TOOLS_ON = re.compile(rf"^let {_FREE_BRAIN} use (?:the )?tools(?: again)?(?: please)?$")
_TOOLS_OFF = re.compile(rf"^(?:keep (?:the )?tools with claude|stop {_FREE_BRAIN} (?:from )?using tools)(?: please)?$")
_LEFT = re.compile(r"^(?:how much (?:of (?:the |my )?)?(?:the |my )?max(?: plan)? (?:is )?left(?: today)?"
                   r"|(?:the |my )?max plan left(?: today)?)$")
_STATUS = re.compile(r"^(?:which|what) (?:brains?|brain sources?|sources?|models?) (?:are|is) (?:on|in use)"
                     r"|^(?:are you|am i) using the (?:api|max plan)$"
                     r"|^(?:which|what) brains? are you using$|^(?:is local first on|are you using local first)$")
_LF_ON = re.compile(r"^(?:(?:use|turn on|switch on|start using) local first|(?:turn|switch) local first on"
                    r"|use the local brain first|local first on)(?: please)?$")
_LF_OFF = re.compile(r"^(?:(?:stop using|dont use|do not use|turn off|switch off) local first"
                     r"|(?:turn|switch) local first off|local first off)(?: please)?$")


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "")).split())
    return _LEAD.sub("", t)


def _source_of(name: str) -> str:
    if "api" in name:
        return API
    return MAX if "max" in name else FREE


def sources_command(text: str) -> tuple[str, bool] | str | None:
    """("api", False) for "stop using the API", ("local_first", True) for "use local first", "status" for "which
    brains are on?", "left" for "how much Max plan is left today?", ("local_tools", True) for "let the free
    brain use tools", None otherwise."""
    t = _plain(text)
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if _STATUS.search(t):
        return "status"
    if _LEFT.match(t):
        return "left"
    if _TOOLS_ON.match(t) or _TOOLS_OFF.match(t):
        return LOCAL_TOOLS, bool(_TOOLS_ON.match(t))
    if _LF_ON.match(t) or _LF_OFF.match(t):
        return LOCAL_FIRST, bool(_LF_ON.match(t))
    for patterns, on in ((_OFF, False), (_ON, True)):
        for pattern in patterns:
            m = pattern.match(t)
            if m:
                return _source_of(m.group("name")), on
    return None
