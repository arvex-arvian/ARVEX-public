"""A private, masked record of every tool call (#50), and the "what did you do today?" summary.

One JSON line per call in data/actions.jsonl: time, source, tool, inputs, tier, whether it was
confirmed (and how), ok and a short result. Secrets, message/email/note text and addresses are
replaced with a placeholder before anything is written. The log is never sent anywhere; the
summary reads the file only. A write that fails only logs a warning.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime
from pathlib import Path

from .actionlog_summary import (  # noqa: F401
    _PHRASES,
    MAX_LISTED,
    _count,
    _join,
    _phrase,
    summarise,
)

log = logging.getLogger(__name__)

MASK = "[masked]"
MAX_RESULT_CHARS = 200
MAX_VALUE_CHARS = 80
MAX_ITEMS = 10
MAX_DEPTH = 4
WRITE_TIMEOUT = 2.0

# A key containing any of these holds a secret.
_SECRET_KEYS = ("key", "token", "secret", "password", "passwd", "pwd", "auth", "credential", "cookie", "bearer")
# A key containing any of these holds what someone wrote or an address: never stored.
_TEXT_KEYS = ("body", "text", "message", "msg", "content", "note", "subject", "html", "snippet", "draft",
              "fact", "item", "email", "mail", "address", "recipient", "sender", "from", "cc", "bcc", "phone",
              "title")
_TOKEN_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat|xox[abpr]|AKIA|AIza)[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bbearer\s+\S+", re.IGNORECASE),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}\.[A-Za-z0-9_\-]*"),  # JWT
    re.compile(r"\b\d{6,}:[A-Za-z0-9_\-]{20,}"),  # Telegram bot token
    re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"),  # any long unbroken run: a key we have no pattern for
)
_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")


def _key_hits(key: str, words: tuple[str, ...]) -> bool:
    k = key.lower()
    return any(w in k for w in words)


def mask_text(text: str, limit: int = MAX_VALUE_CHARS) -> str:
    """Hide known token shapes and email addresses in a string, then cut it to `limit`."""
    text = _EMAIL.sub(MASK, text)
    for pattern in _TOKEN_PATTERNS:
        text = pattern.sub(MASK, text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "..."


def mask_value(value, key: str = "", depth: int = 0):
    """A copy of `value` that is safe to write: masked by key name and by token pattern, and cut short."""
    if key and (_key_hits(key, _SECRET_KEYS) or _key_hits(key, _TEXT_KEYS)):
        return MASK
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if depth >= MAX_DEPTH:
        return MASK
    if isinstance(value, dict):
        return {mask_text(str(k), 40): mask_value(v, str(k), depth + 1) for k, v in list(value.items())[:MAX_ITEMS]}
    if isinstance(value, (list, tuple)):
        return [mask_value(v, key, depth + 1) for v in list(value)[:MAX_ITEMS]]
    return MASK


def mask_result(text: str, trusted: bool) -> str:
    """The result as stored. Text from outside (mail, web) is never stored; the rest is masked and cut."""
    if not trusted:
        return MASK
    return mask_text(str(text), MAX_RESULT_CHARS)


class ActionLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def build(self, *, source: str, tool: str, args, tier: str, decision: str, confirmed: bool | None,
              how: str, ok: bool, result: str, trusted: bool, now: datetime | None = None,
              speaker: str | None = None, speaker_score: float | None = None) -> dict:
        entry = {
            "time": (now or datetime.now().astimezone()).isoformat(timespec="seconds"),
            "source": source,
            "tool": tool,
            "inputs": mask_value(args if isinstance(args, dict) else {}),
            "tier": tier,
            "decision": decision,  # "allowed", "declined" or "blocked"
            "confirmed": confirmed,  # None when no one was asked
            "how": how,  # voice, button, timeout or n/a
            "ok": ok,
            "result": mask_result(result, trusted),
        }
        if speaker is not None:  # voice lock was on; the score is rounded and stays in this private file
            entry["speaker"] = speaker
            entry["speaker_score"] = None if speaker_score is None else round(float(speaker_score), 2)
        return entry

    def _write(self, entry: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def record(self, **fields) -> None:
        """Append one line. Never raises and never waits long; a failure is a warning."""
        try:
            entry = self.build(**fields)
            await asyncio.wait_for(asyncio.to_thread(self._write, entry), WRITE_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # OSError, TypeError from odd values, timeout: the tool call goes on
            log.warning("Could not write the action log (%s)", type(exc).__name__)

    def read(self) -> list[dict]:
        """Every readable line; a corrupt or half-written line is skipped."""
        entries: list[dict] = []
        try:
            with open(self.path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict) and isinstance(entry.get("time"), str):
                        entries.append(entry)
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("Could not read the action log (%s)", type(exc).__name__)
        return entries

    async def summary_today(self, today: date | None = None) -> str:
        entries = await asyncio.to_thread(self.read)
        return summarise(entries, today or datetime.now().astimezone().date())
