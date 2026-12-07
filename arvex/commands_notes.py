# Meeting-notes commands: the notes source, local only, the recap question and start/stop/pause/resume.
# Part of arvex/commands.py (#1728).

from __future__ import annotations

import re

from .commands_text import _MAX_WORDS, _QUESTION_STARTS

_SOURCE_WORDS = {"my", "the", "only", "just", "and", "sound", "audio", "both", "mic", "microphone", "voice",
                 "pc", "computer", "system"}
_SOURCE_PATTERNS = (
    r"(?:take |make )?(?:the )?(?:meeting )?notes (?:from|using|with) (?P<src>.+)",
    r"meeting notes (?P<src>.+)",
    r"use (?P<src>.+) for (?:the |my )?(?:meeting )?notes",
)


def notes_source_command(text: str) -> str | None:
    """What a spoken "take notes from my mic only / PC sound only / both" asks for: mic, pc or both, else None.

    "Take notes for the PC sound review" starts a meeting and is not this. Questions, long sentences
    and anything with words besides the source words (like "review") are for Claude.
    """
    t = re.sub(r"[^\w\s]", " ", text.lower())
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split())
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    for pattern in _SOURCE_PATTERNS:
        match = re.fullmatch(pattern, t)
        if match is None:
            continue
        words = match.group("src").split()
        if not words or any(w not in _SOURCE_WORDS for w in words):
            return None
        mic = bool({"mic", "microphone", "voice"} & set(words))
        pc = bool({"pc", "computer", "system"} & set(words))
        if "both" in words or (mic and pc):
            return "both"
        if pc:
            return "pc"
        if mic:
            return "mic"
        return None
    return None


_LOCAL_ONLY_ON = ("notes local only on", "turn on local only notes", "make notes local only",
                  "keep this meeting local")
_LOCAL_ONLY_OFF = ("notes local only off", "turn off local only notes", "local only notes off")
_RECAP = ("what did we decide", "what was decided", "what did we agree", "recap the meeting")


def _plain_sentence(text: str) -> str:
    """The words of a short spoken sentence without the wake word, "please" or punctuation."""
    t = re.sub(r"[^\w\s]", " ", text.lower().replace("'", ""))
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    return " ".join(t.split())


def notes_local_only_command(text: str) -> bool | None:
    """True for "notes local only on", False for "off", None otherwise.

    Whole short sentences that name the notes or the meeting, so "turn on the local news" and
    "what does local only mean?" are not this. "Take notes on local only" starts a meeting instead.
    """
    t = _plain_sentence(text)
    if "?" in text or not t or len(t.split()) > _MAX_WORDS:
        return None
    if t in _LOCAL_ONLY_ON:
        return True
    if t in _LOCAL_ONLY_OFF:
        return False
    return None


def meeting_recap_question(text: str) -> bool:
    """True for exactly "what did we decide?" and its few variants; any more words ("... about dinner") are not."""
    return _plain_sentence(text) in _RECAP


_NOTES_START = (
    r"(?:take|start taking|start) (?:meeting )?notes(?: (?:for|on) (?P<topic>.+))?",
    r"record (?:this|the) meeting",
)
_NOTES_COMMANDS = (
    ("stop", r"stop (?:taking |the )?notes|end (?:the )?meeting(?: notes)?"),
    ("pause", r"pause (?:taking |the )?notes"),
    ("resume", r"(?:resume|continue) (?:taking |the )?notes"),
)
_TOPIC_OK = re.compile(r"[a-z0-9' -]+")
_TOPIC_WORDS = 6


def clean_topic(raw: str) -> str:
    """Plain words only (letters, digits, spaces), at most 6; anything odd gives an empty topic."""
    raw = raw.strip().rstrip(".!,;").strip()
    if not raw or not _TOPIC_OK.fullmatch(raw):
        return ""
    words = re.sub(r"[^a-z0-9 ]", "", raw).split()
    return " ".join(words[:_TOPIC_WORDS])


def notes_command(text: str) -> tuple[str, str] | None:
    """A spoken meeting-notes request: ("start", topic), ("stop"|"pause"|"resume", ""), else None.

    Only whole short commands match, so "did you take notes yesterday?" or a bare
    "pause" does not.
    """
    if "?" in text:
        return None
    t = text.lower().replace("’", "'")
    t = re.sub(r"^\s*(hey\s+)?(arvex|arvix|arvis)\b", " ", t)
    t = re.sub(r"\b(please|can you|could you|will you|would you)\b", " ", t)
    t = " ".join(t.split()).strip(" .,!;:")
    if not t or len(t.split()) > _MAX_WORDS or t.startswith(_QUESTION_STARTS):
        return None
    for pattern in _NOTES_START:
        match = re.fullmatch(pattern, t)
        if match:
            return ("start", clean_topic(match.groupdict().get("topic") or ""))
    for kind, pattern in _NOTES_COMMANDS:
        if re.fullmatch(pattern, t):
            return (kind, "")
    return None
