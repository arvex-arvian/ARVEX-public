# Daily log basics: the limits, what ARVEX says about the log, and the `LogEntry` and `Search` shapes.
# Part of arvex/daylog.py (#1728).

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_KEEP_DAYS = 90
MIN_KEEP_DAYS = 1
MAX_KEEP_DAYS = 3650
MAX_FIELD_CHARS = 2000
SEARCH_LIMIT = 50  # rows for the memory page; the spoken answer reads up to READ_RESULTS of them
READ_RESULTS = 3
GIST_CHARS = 80
FALLBACK_DAYS = 90  # how far back LIKE looks when FTS5 is missing
MAX_IN_FLIGHT = 20  # queued writes; past this a turn is dropped (one log line) rather than piling up
_MAX_COMMAND_WORDS = 10
_META_ENABLED = "daylog_enabled"

# What ARVEX says (conversation-designer, #1120). Tests check these.
SAID_DAYLOG_ASK = ("I'd keep the words of our chats each day, on this PC only, for {days} days, "
                   "and leave out anything that looks like a password. Say stop keeping a daily log to stop. "
                   "Shall I start?")
SAID_DAYLOG_ON = "Very good. The daily log is on."
SAID_DAYLOG_DECLINED = "Very well, no log."  # only after a clear no (#1963)
SAID_DAYLOG_UNCLEAR = "I didn't catch a clear yes, so the daily log stays off."
SAID_DAYLOG_ALREADY_ON = "The daily log is already on."
SAID_DAYLOG_OFF = "Daily log off. What's in it stays until you say delete the whole log."
SAID_DAYLOG_ALREADY_OFF = "The daily log is already off."
SAID_DAYLOG_NOT_KEPT = "I'm not keeping a daily log. Say start keeping a daily log if you'd like one."
SAID_DAYLOG_ONE = "{when}, you said, {gist}."
SAID_DAYLOG_FEW = "I found {n} chats. {items}"
SAID_DAYLOG_MANY = "I found {total} chats. The latest: {items} The rest are on the memory page."
SAID_DAYLOG_MANY_PHONE = "I found {total} chats. The latest: {items} The rest are on the memory page at the PC."
SAID_DAYLOG_NOTHING_TOPIC = "Nothing in the log about that."
SAID_DAYLOG_NOTHING_DAY = "Nothing in the log for {day}."
SAID_DAYLOG_NOTHING_BOTH = "Nothing in the log about that {when}."
SAID_DAYLOG_FUTURE = "That hasn't happened yet."
SAID_DAYLOG_FORGOT_DAY = "Done, I've deleted the log for {day}."
SAID_DAYLOG_NONE_DAY = "There was nothing in the log for {day}."
SAID_DAYLOG_WIPE_ASK = "That will delete all {total} entries in the daily log. Say 'yes, do it' to confirm."
SAID_DAYLOG_EMPTY = "The daily log is already empty."
SAID_DAYLOG_WIPED = "Done. The daily log is empty."
SAID_DAYLOG_WIPED_STILL_ON = "Done. The daily log is empty, and still on."
SAID_DAYLOG_FAILED = "I couldn't reach the log just now. Please try again in a moment."
SAID_DAYLOG_AT_PC = "Ask me that at the PC, please, so you can answer yes or no."


@dataclass(frozen=True)
class LogEntry:
    id: int
    at: str
    user_text: str
    reply_text: str
    tools: tuple[str, ...]

    def public(self) -> dict:
        """What the memory page shows (over the local HTTP API only, never the WebSocket)."""
        return {"id": self.id, "at": self.at, "user_text": self.user_text, "reply_text": self.reply_text}


@dataclass(frozen=True)
class Search:
    """What a search command asked for: a day, topic words, or both."""

    day_text: str | None  # as said, e.g. "yesterday", "on monday"; None if no day was named
    topic: str  # the words left once the day and range words are gone; "" for none
    explicit: bool  # the owner said "log", so an empty, switched-off log still answers
