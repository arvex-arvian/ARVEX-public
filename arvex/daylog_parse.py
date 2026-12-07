# Daily log words: cleaning a turn before it is kept, the spoken commands, searches and days.
# Part of arvex/daylog.py (#1728).

from __future__ import annotations

import datetime as dt
import re

from .actionlog import mask_text
from .daylog_base import _MAX_COMMAND_WORDS, MAX_FIELD_CHARS, Search
from .memory import _words, looks_secret
from .vault.redact import REDACTOR

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_UNITS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")
_TEENS = ("tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
          "eighteenth", "nineteenth")
_ORDINAL_WORDS = {w: i + 1 for i, w in enumerate(_UNITS)}
_ORDINAL_WORDS.update({w: i + 10 for i, w in enumerate(_TEENS)})
_ORDINAL_WORDS.update({"twentieth": 20, "thirtieth": 30})
_ORDINAL_WORDS.update({f"twenty {w}": 21 + i for i, w in enumerate(_UNITS)})
_ORDINAL_WORDS["thirty first"] = 31

_WEEKDAY = "|".join(_WEEKDAYS)
_MONTH = "|".join(_MONTHS)
_NUM = r"\d{1,2}(?:st|nd|rd|th)?|" + "|".join(sorted(_ORDINAL_WORDS, key=len, reverse=True))
# A day as spoken, after normalising (lower case, no punctuation, no apostrophes).
_DAY = (rf"today|yesterday|(?:last )?(?:{_WEEKDAY})|(?:the )?(?:{_NUM})(?: of)? (?:{_MONTH})|"
        rf"(?:{_MONTH}) (?:the )?(?:{_NUM})")
_DAY_RE = re.compile(rf"(?:{_DAY})")
_DAY_AT_END = re.compile(rf"(?:^|\s)(?:(?:on|from|for) )?(?P<day>{_DAY})$")
_DAY_AT_START = re.compile(rf"^(?:(?:on|from|for) )?(?P<day>{_DAY})(?:\s|$)")
# Range and filler words: not part of the topic and not a day ("last week" reads the dates aloud instead).
_RANGE = re.compile(r"\b(?:last week|this week|last month|this month|the other day|recently|lately|ever|"
                    r"earlier|before|last time|just now|then|again)\b")

_LEADING = re.compile(r"^(?:(?:hey|ok|okay|so|and|arvex|arvix|arvis|jarvis|please|can you tell me)\s+)+")
_TRAILING = re.compile(r"(?:\s+(?:please|sir|arvex))+$")
_LOG = r"(?:the |my |our )?(?:daily )?log"
_CHATS = r"(?:our |my )?(?:chats|conversations)"
_COMMANDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("on", re.compile(r"(?:start |please )?keep(?:ing)? a daily logs?|(?:turn|switch) on (?:the |my )?daily log|"
                      r"(?:turn|switch) (?:the |my )?daily log on|daily log on|start (?:the |a )?daily log|"
                      rf"start logging {_CHATS}|"
                      # Dilshan's own words (#1963): "start keeping a daily logs", "log our chats"
                      rf"log {_CHATS}|remember {_CHATS} (?:each|every) day|"
                      r"(?:turn|switch) (?:on daily logging|daily logging on)")),
    ("off", re.compile(r"stop (?:keeping )?(?:a |the |my )?daily log|(?:turn|switch) off (?:the |my )?daily log|"
                       r"(?:turn|switch) (?:the |my )?daily log off|daily log off|dont keep a daily log|"
                       rf"stop logging {_CHATS}")),
    ("forget_day", re.compile(rf"(?:forget|delete|clear|erase|remove) (?P<day>today|yesterday|{_WEEKDAY})s? "
                              r"(?:daily )?log")),
    ("forget_day", re.compile(rf"(?:forget|delete|clear|erase|remove) {_LOG} (?:for|from|of) (?:the day )?"
                              r"(?P<day>.+)")),
    ("wipe", re.compile(rf"(?:forget|delete|clear|erase|wipe) (?:the |my )?(?:whole|entire|full) (?:daily )?log|"
                        r"(?:delete|clear|erase|wipe) (?:the |my |our )?daily log|"
                        rf"(?:delete|clear|erase|wipe|forget) (?:all|everything) (?:in|from) {_LOG}")),
    ("search", re.compile(r"(?:what|when) did (?:we|i|you and i) (?:talk|chat|speak) about (?P<rest>.+)")),
    ("search", re.compile(r"what did (?:we|i|you and i) (?:say|discuss|mention)(?: about)? (?P<rest>.+)")),
    ("search", re.compile(r"when did (?:we|i) (?:discuss|mention|say anything about) (?P<rest>.+)")),
    ("search", re.compile(rf"(?:search|check|look in) {_LOG} for (?P<rest>.+)")),
    ("search", re.compile(rf"whats in {_LOG}(?: for| from)? (?P<rest>.+)")),
)
_EXPLICIT_LOG = re.compile(r"\blog\b")


def clean_turn(text: str) -> str | None:
    """``text`` ready to keep, or None if it still looks like it holds a secret (the turn is then not kept)."""
    text = mask_text(REDACTOR.scrub(str(text)), limit=MAX_FIELD_CHARS)
    return None if looks_secret(text) else text


def _plain(text: str) -> str:
    t = " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("'", "").replace("’", "")).split())
    return _TRAILING.sub("", _LEADING.sub("", t))


def log_command(text: str) -> tuple[str, str | None] | None:
    """('on'|'off'|'search'|'forget_day'|'wipe', arg) for a whole short sentence about the daily log, else None.

    `arg` is the rest of a search ("the vpn last week") or the day of a forget_day ("monday"). A forget_day whose
    day can't be read ("delete the log for the build") is not a command, so it falls through.
    """
    t = _plain(text)
    if not t or len(t.split()) > _MAX_COMMAND_WORDS:
        return None
    for kind, pattern in _COMMANDS:
        found = pattern.fullmatch(t)
        if found is None:
            continue
        if kind == "forget_day":
            day = found["day"]
            if not _DAY_RE.fullmatch(day) or day.startswith("last "):
                continue
            return kind, day
        if kind == "search":
            return kind, found["rest"]
        return kind, None
    return None


def split_search(rest: str, whole: str = "") -> Search | None:
    """The day and topic of a search's `rest`, or None when it names neither (Claude answers that)."""
    rest = " ".join(_RANGE.sub(" ", rest).split())
    day_text = None
    for pattern in (_DAY_AT_END, _DAY_AT_START):
        found = pattern.search(rest)
        if found is not None:
            day_text = found["day"]
            rest = (rest[:found.start()] + " " + rest[found.end():]).strip()
            break
    rest = re.sub(r"^(?:about|of)\s+", "", rest)
    topic = rest if _words(rest) else ""  # only stop words left ("what did we say about it") is no topic
    if day_text is None and not topic:
        return None
    return Search(day_text, topic, bool(_EXPLICIT_LOG.search(_plain(whole))))


def _ordinal_number(text: str) -> int | None:
    text = text.strip()
    if text in _ORDINAL_WORDS:
        return _ORDINAL_WORDS[text]
    found = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", text)
    return int(found[1]) if found else None


def parse_day(arg: str, today: dt.date) -> dt.date | None:
    """today, yesterday, a weekday (the last one before today), "last monday", "3rd of november", "november 3".

    A date without a year is in this year, so it may be in the future (the caller says so)."""
    t = _plain(arg)
    t = re.sub(r"^(?:on|from|for)\s+", "", t)
    if t == "today":
        return today
    if t == "yesterday":
        return today - dt.timedelta(days=1)
    t = re.sub(r"^last\s+", "", t)
    if t in _WEEKDAYS:
        back = (today.weekday() - _WEEKDAYS.index(t)) % 7 or 7
        return today - dt.timedelta(days=back)
    t = re.sub(r"^the\s+", "", t)
    found = re.fullmatch(rf"(?P<n>.+?)(?: of)? (?P<m>{_MONTH})", t) or re.fullmatch(
        rf"(?P<m>{_MONTH}) (?:the )?(?P<n>.+)", t)
    if found is None:
        return None
    number = _ordinal_number(found["n"])
    if number is None:
        return None
    try:
        return dt.date(today.year, _MONTHS.index(found["m"]) + 1, number)
    except ValueError:
        return None
