"""Redaction for ARVEX HQ's JOBS tab (#1336): log lines with token-like text hidden and private key blocks dropped.
scripts/hq_jobs.py re-exports these names (moved here in #1851), so old imports and tests keep working.

Standard library only, like hq_jobs.py: `serve.py` runs on a plain Python and has nothing else installed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timezone

LOG_LINES = 200  # lines one log reply carries
RAW_LINE_CHARS = 4000  # a line is cut to this before the patterns run, so a huge line can't stall the server
LINE_CHARS = 1000  # and to this after them, so the cut can't leave half a secret behind

HIDDEN = "[hidden]"

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_STAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z ?")
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY")
_PEM_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY")
# A header or mask command: everything after it is the secret, however it's written.
_WHOLE_VALUE = re.compile(
    r"(?i)((?:proxy-)?authorization|x-api-key|x-auth-token|private-token|set-cookie|cookie)([\"']?\s*[:=]\s*)\S.*$")
_ADD_MASK = re.compile(r"::add-mask::.*$")
_SCHEME = re.compile(r"(?i)\b(bearer|basic|token)(\s+)([A-Za-z0-9._~+/=-]{8,})")
_KNOWN_SHAPES = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{10,}|github_pat_\w{10,}|glpat-[\w-]{10,}|xox[abeoprs]-[\w-]{8,}|AKIA[0-9A-Z]{12,}"
    r"|sk-[A-Za-z0-9_-]{8,}|eyJ[\w-]{6,512}\.[\w-]{6,}(?:\.[\w-]+)?)")
_URL_LOGIN = re.compile(r"(?<=://)[^/\s@]+@")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{20,}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})\b")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
_SEPARATOR = re.compile(r"[+/_=-]+")
_WORD = re.compile(r"[A-Z]?[a-z]+\d*|[A-Z]+\d*|\d+")
_SECRET_WORD = (r"passw(?:or)?d|passphrase|pwd|secret|token|api[-_.]?key|access[-_.]?key|private[-_.]?key"
                r"|signing[-_.]?key|credential|auth[-_.]?key")
_VALUE = r"\"[^\"]*\"?|'[^']*'?"
# The {0,64}-style limits keep the work per line small: unbounded, a line of `token.token.token...` took 0.8 seconds.
_KEY_VALUE = re.compile(
    rf"(?i)(?P<name>(?:{_SECRET_WORD}|(?<![a-z])pass(?![a-z]))[\w.-]{{0,64}})"
    r"(?P<sep>[\"']?\s*[:=]\s*)"
    rf"(?P<value>{_VALUE}|[^\s,;&}}\])]+)")
_FLAG = re.compile(rf"(?i)(?<![\w-])(--?[\w-]{{0,32}}(?:{_SECRET_WORD}|pass)[\w-]{{0,32}}\s+)(?:{_VALUE}|[^\s-]\S*)")
_USER_FLAG = re.compile(r"(?<![\w-])(-u\s*|--user[\s=]+)\S+:\S*")  # curl's user:password; `-u root` stays
_PLAIN_VALUES = {"", "true", "false", "null", "none", "***"}

# The star import in hq_jobs.py takes these, underscore names too.
__all__ = ["HIDDEN", "LINE_CHARS", "LOG_LINES", "RAW_LINE_CHARS", "_ADD_MASK", "_ANSI", "_CONTROL", "_FLAG", "_HEX",
           "_KEY_VALUE", "_KNOWN_SHAPES", "_LONG_RUN", "_PEM_BEGIN", "_PEM_END", "_PLAIN_VALUES", "_SCHEME",
           "_SECRET_WORD", "_SEPARATOR", "_STAMP", "_URL_LOGIN", "_USER_FLAG", "_VALUE", "_WHOLE_VALUE", "_WORD",
           "_cut_raw", "_hide_key_value", "_hide_run", "_hide_scheme", "_looks_random", "_short_time",
           "hide_private_keys", "log_lines", "redact_line", "redact_lines", "split_lines"]


def _looks_random(run: str) -> bool:
    """True for a long run of base64 characters that isn't a path or a long plain name."""
    parts = [part for part in _SEPARATOR.split(run) if part]
    if len(parts) < 2:
        return bool(parts)  # one 32+ character block is a key or a hash; a line of dashes has no parts at all
    return any(len(part) > 24 or (len(part) >= 6 and not _WORD.fullmatch(part)) for part in parts)


def _hide_run(match: re.Match[str]) -> str:
    return HIDDEN if _looks_random(match[0]) else match[0]


def _hide_scheme(match: re.Match[str]) -> str:
    value = match[3]  # "Basic authentication failed" stays; real credentials have digits or are long
    if any(ch.isdigit() for ch in value) or len(value) >= 16:
        return f"{match[1]}{match[2]}{HIDDEN}"
    return match[0]


def _hide_key_value(match: re.Match[str]) -> str:
    name, value = match["name"].lower(), match["value"]
    plain = value.strip("\"'")
    if plain.lower() in _PLAIN_VALUES or plain.startswith("[hidden"):
        return match[0]
    if name.endswith("tokens") and plain.isdigit():  # input_tokens=1234 is a usage count
        return match[0]
    return f"{match['name']}{match['sep']}{HIDDEN}"


def _cut_raw(line: str) -> str:
    """A long line up to its last whole word, so the cut can't leave the first half of a secret to be shown."""
    if len(line) <= RAW_LINE_CHARS:
        return line
    words = line[:RAW_LINE_CHARS].rsplit(None, 1)
    return words[0] if words else ""


def redact_line(line: str) -> str:
    """One log line with token-like text replaced by [hidden].

    A best effort on top of Gitea's own masking of its secrets. It knows labels (`password=`, `--token x`, headers, URL
    logins) and shapes (known prefixes, long hex or base64), and it hides too much sooner than too little. It can't
    know a short secret with no label: `hunter2` alone on a line is just a word.
    """
    text = _CONTROL.sub("", _ANSI.sub("", _cut_raw(line)))
    text = _WHOLE_VALUE.sub(lambda m: f"{m[1]}{m[2]}{HIDDEN}", text)
    text = _ADD_MASK.sub(f"::add-mask::{HIDDEN}", text)
    text = _SCHEME.sub(_hide_scheme, text)
    text = _KNOWN_SHAPES.sub(HIDDEN, text)
    text = _URL_LOGIN.sub(f"{HIDDEN}@", text)
    text = _USER_FLAG.sub(lambda m: f"{m[1]}{HIDDEN}", text)
    text = _FLAG.sub(lambda m: f"{m[1]}{HIDDEN}", text)
    text = _HEX.sub(HIDDEN, text)
    text = _LONG_RUN.sub(_hide_run, text)
    text = _KEY_VALUE.sub(_hide_key_value, text)
    return text[:LINE_CHARS]


def _short_time(line: str) -> str:
    """Gitea starts each line with a UTC time to the 100 nanoseconds: show the PC's own HH:MM:SS instead."""
    match = _STAMP.match(line)
    if match is None:
        return line
    try:
        when = datetime.strptime(match[1], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
    except (ValueError, OverflowError, OSError):  # text that only looks like a time: keep the line as it is
        return line
    return f"{when:%H:%M:%S} {line[match.end():]}"


def redact_lines(lines: Iterable[str]) -> list[str]:
    return [redact_line(_short_time(line)) for line in lines]


def hide_private_keys(lines: Iterable[str], cut: bool = False) -> list[str]:
    """The lines with each private key block dropped whole: its short last line looks like nothing to redact_line.

    This has to see the whole log. On the tail alone, a key that starts above the tail has no BEGIN line to find.
    `cut` says the log's start is missing, so an END with no BEGIN means all that's left before it may be key.
    """
    marker = f"{HIDDEN} private key"
    out: list[str] = []
    in_key = False
    for line in lines:
        end = _PEM_END.search(line) is not None
        if in_key:
            in_key = not end
        elif _PEM_BEGIN.search(line):
            out.append(marker)
            in_key = not end
        elif end:
            out = [marker] if cut else [*out, marker]
        else:
            out.append(line)
    return out


def split_lines(raw: bytes, cut: bool = False) -> list[str]:
    """Raw log text as lines. `cut` says the start of `raw` is the middle of a line."""
    lines = raw.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
    if cut:
        lines = lines[1:]
    if lines and not lines[-1]:
        lines.pop()
    return lines


def log_lines(raw: bytes, cut: bool = False) -> list[str]:
    """The last LOG_LINES lines of a log, ready to show."""
    return redact_lines(hide_private_keys(split_lines(raw, cut), cut)[-LOG_LINES:])
