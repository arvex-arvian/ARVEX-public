# Background jobs, the kill switch and resume, sleep, wake up and the stop words.
# Part of arvex/commands.py (#1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS, _plain

_STATUS_PATTERNS = (
    r"what (are|is) you (working|busy) (on|with)",
    r"what (are you|is) (doing|running)",
    r"what (jobs|tasks|things) (are )?(you )?(are )?(running|going|active|on)",
    r"what has (finished|failed)",
    r"(any|have you any) (jobs|tasks|background tasks)( running)?",
    r"(are|is) (you|anything) (still )?(working|running|busy)",
    r"(how are|how is) (the|your) (jobs?|tasks?|background tasks?)( going| doing)?",
    r"(job|task) (status|list)",
    r"(list|show) (your |the )?(jobs|tasks|background tasks)",
    r"whats running",
)
_CANCEL_FILLER = {"the", "that", "this", "it", "job", "task", "please", "now", "running", "one", "my", "your"}


def jobs_command(text: str) -> tuple[str, str] | None:
    """A spoken request about background jobs: ("status", "") or ("cancel", name), else None.

    "Cancel that" gives ("cancel", "") for the newest running job; "cancel the
    build" gives ("cancel", "build").
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you|tell me|hey)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS:
        return None
    if any(re.fullmatch(p, t) for p in _STATUS_PATTERNS):
        return ("status", "")
    if t.startswith("cancel "):
        words = [w for w in t.split()[1:] if w not in _CANCEL_FILLER]
        return ("cancel", " ".join(words))
    if t.startswith(("stop ", "kill ")):  # "stop that command"; a bare "stop that" is not about jobs
        words = [w for w in t.split()[1:] if w not in _CANCEL_FILLER]
        if words:
            return ("cancel", " ".join(words))
    return None


_STOP_PHRASES = {"stop everything", "stop all", "stop it all", "stop everything now", "emergency stop",
                 "kill switch", "stop all jobs"}
_RESUME_PHRASES = {"resume", "resume tools", "resume everything", "carry on with tools", "carry on with the tools",
                   "turn tools back on", "tools back on"}

STOPPED_REPLY = "Stopped. Tools are paused until you say resume."
STOPPED_IDLE_REPLY = "Nothing was running. Tools are paused until you say resume."
RESUMED_REPLY = "Tools are back on."
ALREADY_ON_REPLY = "Tools were already on."


def stop_command(text: str) -> str | None:
    """"stop" for the kill switch, "resume" to turn tools back on, else None.

    A bare "stop" is only the kill switch when the wake word came with it
    ("ARVEX, stop"); on its own it keeps meaning "stop talking".
    """
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = " ".join(re.sub(r"\b(please|hey)\b", " ", t).split())
    called = re.match(r"(arvex|arvix|arvis)\b", t) is not None
    t = " ".join(re.sub(r"^(arvex|arvix|arvis)\b", " ", t).split())
    if t in _STOP_PHRASES or (called and t == "stop"):
        return "stop"
    if t in _RESUME_PHRASES:
        return "resume"
    return None


_SLEEP_PATTERNS = (
    r"(?:(?:can|could|will|would) you )?(?:go|you can go|time to go) to sleep",
    r"(?:go )?sleep",  # only after the wake word ("Arvex, sleep"); "can you sleep?" stays a question
    r"time (?:to|for) (?:sleep|bed)",
    r"(?:go|enter|switch to|turn on) (?:to |into )?sleep mode",
    r"sleep mode(?: on)?",
    r"good ?night",
    r"(?:(?:can|could|will|would) you )?(?:take|have) a (?:rest|nap|break)",
    r"nap time",
)
_WAKE_UP_PATTERNS = (
    r"wake ?up",
    r"wake",
    r"(?:get|rise) up",
    r"rise and shine",
    r"(?:its )?time to wake up",
    r"(?:are you )?(?:awake|there)",
    r"(?:im|i am) back",
)


def sleep_command(text: str) -> bool:
    """True for "go to sleep", "goodnight", "sleep mode"... said to ARVEX.

    Whole short sentences only, so "I'm going to sleep", "how much sleep should I get" and
    "remind me to go to sleep at 11" are left for Claude.
    """
    t = _plain(text)
    return bool(t) and any(re.fullmatch(p, t) for p in _SLEEP_PATTERNS)


def wake_up_command(text: str) -> bool:
    """True when the words after the wake word only ask ARVEX to wake ("Arvex, wake up"), not for anything else."""
    t = _plain(text)
    return bool(t) and any(re.fullmatch(p, t) for p in _WAKE_UP_PATTERNS)


_STOP_WORDS = {"stop", "stop it", "stop talking", "stop there", "ok stop", "okay stop", "please stop",
               "be quiet", "quiet", "shush", "shut up", "enough", "thats enough", "that will do", "never mind",
               "nevermind", "cancel", "hold on", "wait", "stop that", "hold on a second", "hold on a sec",
               "hang on", "hang on a second", "hang on a sec", "one sec", "one second"}
_MAX_STOP_REPEATS = 3


def is_stop_command(text: str) -> bool:
    """True if what the user said over ARVEX only asks it to stop, not a new question.

    A stop phrase may follow "no" or "oh" ("no, stop") and be said up to three times ("stop, stop").
    A bare "no" is not a stop: it answers ARVEX's yes/no questions.
    """
    words = re.sub(r"^(?:(?:no|oh)\s+)+", "", _plain(text)).split()
    for times in range(1, _MAX_STOP_REPEATS + 1):
        size, rest = divmod(len(words), times)
        if size and not rest and words == words[:size] * times and " ".join(words[:size]) in _STOP_WORDS:
            return True
    return False
