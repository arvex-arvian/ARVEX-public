"""Simple office jobs on the free local brain, Claude for the rest (#1100, Dilshan 30 Oct). First slice: off by default.

The design note is docs/office/local-brain.md. This module is the part every later step uses, with no workflow wired
to it yet: which jobs may go local (`route`), one call to the local Ollama model with a time limit and a format check
(`ask_local`), the fallback to Claude with its reason, and one log line per job with the usage it saved (`record`).

Switched on only by the repo variable OFFICE_LOCAL_BRAIN=on (Dilshan wants this week's usage used, not saved). Only
the job kinds in LOCAL_KINDS can go local; code building, non-trivial and security reviews always stay with Claude.
The local model runs on this PC (127.0.0.1 by default), so nothing private leaves it. Standard library only.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

URL = "http://127.0.0.1:11434"  # Ollama on the office PC (#959, #960)
MODEL = "qwen2.5:3b"
TIMEOUT = 90.0
# Job kinds the local model may take, and the Claude tokens one such job costs on average (an estimate for the
# "usage saved" log; the dashboard shows it as an estimate).
LOCAL_KINDS = {"status": 3000, "summary": 6000, "docs-review": 12000, "ticket-tidy": 4000, "ci-triage": 9000,
               "label-suggest": 2500}
NEVER_LOCAL = frozenset({"build", "fix", "code-review", "security-review", "approver"})
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy, even if one is set


@dataclass(frozen=True)
class Route:
    where: str  # "local" or "claude"
    why: str


@dataclass(frozen=True)
class Answer:
    text: str | None  # None: Claude must do it
    why: str  # "ok", or why it fell back


def enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in ("on", "true", "1")


def route(kind: str, switch: str | None, size_chars: int = 0, max_chars: int = 24000) -> Route:
    """Where one job runs. `switch` is OFFICE_LOCAL_BRAIN; `size_chars` the job's input (a long one needs Claude)."""
    if not enabled(switch):
        return Route("claude", "local brain off")
    if kind in NEVER_LOCAL or kind not in LOCAL_KINDS:
        return Route("claude", f"{kind} stays with Claude")
    if size_chars > max_chars:
        return Route("claude", f"input too long for the local model ({size_chars} characters)")
    return Route("local", "simple job")


def _post(url: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with _NO_PROXY.open(req, timeout=timeout) as r:  # a local address, checked by on_this_pc
        return json.load(r)


def on_this_pc(url: str) -> bool:
    """Plain http to this PC only. Parsed, not cut by hand: "http://127.0.0.1:11434@example.com" is example.com."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 - a bad port raises here
    except ValueError:
        return False
    return parts.scheme == "http" and host in LOCAL_HOSTS and not parts.username and not parts.password


def ask_local(system: str, prompt: str, check: Callable[[str], bool], url: str = URL, model: str = MODEL,
              timeout: float = TIMEOUT, post: Callable[[str, dict, float], dict] = _post) -> Answer:
    """One answer from the local model, or None with the reason Claude must take it: down, slow, or a failed check."""
    if not on_this_pc(url):
        return Answer(None, "the local brain address is not on this PC")  # nothing private may leave it
    body = {"model": model, "stream": False, "options": {"temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    try:
        data = post(f"{url.rstrip('/')}/api/chat", body, timeout)
    except TimeoutError:
        return Answer(None, "timed out")
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as err:  # IncompleteRead too
        return Answer(None, f"local brain unreachable ({type(err).__name__})")
    message = data.get("message") if isinstance(data, dict) else None
    if not isinstance(message, dict):  # [] or {"message": "x"}: never an AttributeError (#2198)
        return Answer(None, "unexpected reply shape")
    text = message.get("content") or ""
    if not isinstance(text, str):
        return Answer(None, "unexpected reply shape")
    if not text.strip():
        return Answer(None, "empty answer")
    try:
        good = check(text)
    except Exception as err:  # noqa: BLE001 - a broken check never lets an answer through
        return Answer(None, f"the format check failed ({type(err).__name__})")
    if not good:
        return Answer(None, "answer failed the format check")
    return Answer(text, "ok")


def record(log: Path, kind: str, route_: Route, answer: Answer | None, now: float | None = None) -> dict:
    """One JSON line per job: where it ran, why, and the Claude tokens it saved (estimate; 0 when Claude ran it)."""
    local = route_.where == "local" and answer is not None and answer.text is not None
    line = {"at": round(time.time() if now is None else now), "kind": kind, "ran": "local" if local else "claude",
            "why": answer.why if route_.where == "local" and answer is not None else route_.why,
            "saved_tokens": LOCAL_KINDS.get(kind, 0) if local else 0}
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return line


def record_rules(log: Path, kind: str, now: float | None = None) -> dict:
    """The log line for a job plain rules did with no model: "rules", not "local", so the dashboard keeps them apart."""
    line = {"at": round(time.time() if now is None else now), "kind": kind, "ran": "rules", "why": "plain rules",
            "saved_tokens": LOCAL_KINDS.get(kind, 0)}
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return line
