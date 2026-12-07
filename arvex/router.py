"""Local first (#171): easy questions go to the brain on this PC, hard ones and anything needing a tool to Claude.

Off unless ARVEX_LOCAL_FIRST=1 and the backup brain is a local one (Ollama, LM Studio, llama.cpp). The check is
plain word rules, no AI, so it costs nothing and takes no time. When in doubt the question goes to Claude: a wrong
"hard" only costs a little credit, a wrong "easy" gives a poor answer.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

from . import envfile
from .config import PROJECT_ROOT
from .local_persona import LOCAL_PERSONA

ENV = "ARVEX_LOCAL_FIRST"
SECONDS_ENV = "ARVEX_LOCAL_FIRST_SECONDS"
DEFAULT_SECONDS = 10.0
MAX_EASY_WORDS = 20

# The local brain says this one word when it can't answer well; Claude then answers and nothing local is said.
PASS_WORD = "PASS"
# The shared persona (#51), then the pass rule. `local_prompt` fills in the name and the reply length.
LOCAL_FIRST_PROMPT = (LOCAL_PERSONA + " You have no tools and no internet. If the question needs a tool, the PC, "
                      "email, files, the screen, the web, today's news or weather, or careful reasoning, or if you "
                      f"are not sure of the answer, reply with the single word {PASS_WORD} and nothing else.")
# With local tools on (#50): the same pass rule, but the tools in the block that follows may be used.
LOCAL_FIRST_TOOLS_PROMPT = (LOCAL_PERSONA + " You have no internet, but you may use the tools listed below. If the "
                            "question needs anything else, such as the PC, email, files, the screen, the web, news or "
                            "careful reasoning, or if you are not sure of the answer, reply with the single word "
                            f"{PASS_WORD} and nothing else.")

# Anything that sounds like acting on the PC, reading private things or needing fresh facts needs Claude's tools.
_TOOL_WORDS = (
    "open", "close", "launch", "start", "stop", "play", "pause", "send", "email", "mail", "inbox", "message",
    "text", "whatsapp", "call", "remind", "reminder", "alarm", "timer", "calendar", "schedule", "meeting",
    "note", "notes", "remember", "forget", "file", "files", "folder", "download", "upload", "screen",
    "screenshot", "webcam", "camera", "look", "see", "read", "search", "google", "look up", "find", "browse",
    "website", "web", "link", "news", "weather", "forecast", "price", "stock", "today", "tonight", "tomorrow",
    "yesterday", "latest", "current", "now", "this week", "spotify", "youtube", "volume", "mute", "lights",
    "turn on", "turn off", "set", "change", "delete", "install", "run", "type", "click", "copy", "paste",
    "save", "record", "upload", "post", "publish", "buy", "order", "pay", "fiverr", "upwork", "gumroad",
    "my", "mine", "me",
)
# Reasoning, writing and long work is where Claude earns its credit.
_HARD_WORDS = (
    "why", "explain", "compare", "difference", "analyse", "analyze", "plan", "strategy", "design", "debug",
    "code", "script", "python", "function", "error", "bug", "fix", "write", "draft", "summarise", "summarize",
    "translate", "calculate", "how much", "how many", "step by step", "steps", "proposal", "review",
    "should i", "pros and cons", "recommend", "best way", "essay", "story", "poem", "document", "report",
)
# With local tools on (#50), a request with one of these words may go local, as long as every other tool word in it
# is a harmless one. "to-do" is split into "to" "do" by the word rule, so it is checked as text.
_LOCAL_TOOL_ANCHORS = frozenset(("weather", "forecast", "list", "shopping", "todo", "face", "voice", "sleep"))
_LOCAL_TOOL_GENERIC = frozenset(("my", "me", "today", "tomorrow", "tonight", "now", "set", "change", "show"))
# The machine itself: "put my PC to sleep" needs Claude's PC tool, never the local brain's own sleep.
_PC_WORDS = frozenset(("pc", "computer", "laptop"))
_PHRASES = tuple(w for w in _TOOL_WORDS + _HARD_WORDS if " " in w)
_SINGLE = frozenset(w for w in _TOOL_WORDS + _HARD_WORDS if " " not in w)
_WORD = re.compile(r"[a-z']+")
_DIGITS = re.compile(r"\d")


class Route(NamedTuple):
    local: bool
    reason: str  # for the log only


def enabled() -> bool:
    return os.environ.get(ENV, "").strip().lower() in ("1", "true", "yes", "on")


def save(on: bool, path: Path | None = None) -> None:
    """Keep "use local first" / "stop using local first" (#47) after a restart: write it into .env (the only place
    it is stored) and into this run's environment, so `enabled()` agrees. Raises OSError when .env can't be written;
    this run's environment is set either way."""
    value = "true" if on else "false"
    os.environ[ENV] = value
    envfile.set_value(path or PROJECT_ROOT / ".env", ENV, value)


def seconds() -> float:
    try:
        value = float(os.environ.get(SECONDS_ENV, DEFAULT_SECONDS))
    except ValueError:
        return DEFAULT_SECONDS
    return value if 1 <= value <= 60 else DEFAULT_SECONDS


def route(text: str, local_tools: bool = False) -> Route:
    """Whether the local brain should try `text` first. `local_tools`: the local brain may use its few safe tools
    (#50), so a short weather, list, face, voice or sleep request may go local too."""
    lowered = text.lower().strip()
    words = _WORD.findall(lowered)
    if not words:
        return Route(False, "empty")
    if len(words) > MAX_EASY_WORDS:
        return Route(False, "long")
    if _DIGITS.search(lowered):
        return Route(False, "numbers")
    if "```" in text or "http" in lowered or "@" in lowered:
        return Route(False, "code or link")
    padded = f" {' '.join(words)} "
    if local_tools and any(w.removesuffix("'s").rstrip("s") in _PC_WORDS for w in words):
        return Route(False, "needs claude: the PC")  # else "put the laptop to sleep" reaches the local sleep tool
    if local_tools and _local_tools_only(lowered, words, padded):
        return Route(True, "local tools")
    for phrase in _PHRASES:
        if f" {phrase} " in padded:
            return Route(False, f"needs claude: {phrase}")
    for word in words:
        if word in _SINGLE or word.rstrip("s") in _SINGLE:
            return Route(False, f"needs claude: {word}")
    return Route(True, "easy")


def _local_tools_only(lowered: str, words: list[str], padded: str) -> bool:
    """A request with a local tool word, whose other tool and hard words are all harmless ones."""
    if "to-do" not in lowered and not any(w in _LOCAL_TOOL_ANCHORS or w.rstrip("s") in _LOCAL_TOOL_ANCHORS
                                          for w in words):
        return False
    if any(f" {phrase} " in padded for phrase in _PHRASES):
        return False
    for word in words:
        hit = word if word in _SINGLE else word.rstrip("s") if word.rstrip("s") in _SINGLE else None
        if hit is not None and hit not in _LOCAL_TOOL_GENERIC and hit not in _LOCAL_TOOL_ANCHORS:
            return False
    return True


def passed(reply: str) -> bool:
    """True when the local reply is a pass, empty, or a hedge Claude should replace."""
    cleaned = reply.strip().strip(".!\"' ").upper()
    if not cleaned or cleaned.startswith(PASS_WORD):
        return True
    lowered = reply.lower()
    return any(h in lowered for h in ("i'm not sure", "i am not sure", "i don't know", "i do not know",
                                      "i can't", "i cannot", "as an ai", "i don't have access"))
