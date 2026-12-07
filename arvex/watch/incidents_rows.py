"""The incident log's rows (#1450): the `Incident` line, its id, the merge rule and how a source maps to a row.

Split out of `incidents.py` (#1765), which re-exports every name here. Pure functions: no file, lock or log.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import datetime

from .. import glitches, lifeline

OPEN, GUARDED, MANUAL = "open", "guarded", "manual"
MAX_INCIDENTS = 500
SUMMARY_KEEP = 160
_USER_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s]+|/home/[^/\s]+|/Users/[^/\s]+", re.IGNORECASE)


@dataclass(frozen=True)
class Incident:
    id: str  # "inc-" + sha1(source|kind)[:8], stable across rewrites
    source: str  # "arvex" (the glitch list) | "lifeline" (how the last run ended)
    kind: str  # the dedupe key within a source
    summary: str  # safe text only
    first_seen: str  # local ISO time with offset, as in the glitch list
    last_seen: str
    count: int
    status: str  # open | guarded | manual
    root_cause: str = ""  # filled by the mistake-guardian in later slices; blank here
    guard: str = ""


def clean(text: object, keep: int = SUMMARY_KEEP) -> str:
    """Text for the file: user-name paths become `~`, cut to `keep` characters."""
    return _USER_PATH.sub("~", str(text))[:keep]


def incident_id(source: str, kind: str) -> str:
    return "inc-" + hashlib.sha1(
        f"{source}|{kind}".encode(), usedforsecurity=False
    ).hexdigest()[:8]


def _stamp(at: datetime) -> str:
    return (at if at.tzinfo else at.astimezone()).isoformat(timespec="seconds")


def _when(text: str) -> datetime:
    return glitches.parse_at(text) or datetime.min.replace(tzinfo=glitches._now().tzinfo)


def merge(rows: list[Incident], source: str, kind: str, summary: str, at: datetime) -> list[Incident]:
    """`rows` with this incident counted once more. Pure. A repeat keeps its line; one that was `guarded` reopens,
    because its guard did not hold; a `manual` one stays manual."""
    kind, summary, now = clean(kind), clean(summary), _stamp(at)
    iid = incident_id(source, kind)
    out, found = [], False
    for r in rows:
        if r.id == iid and not found:
            found = True
            r = replace(r, count=r.count + 1, last_seen=max(r.last_seen, now, key=_when),
                        status=OPEN if r.status == GUARDED else r.status)
        out.append(r)
    if not found:
        out.append(Incident(iid, source, kind, summary, now, now, 1, OPEN))
    if len(out) > MAX_INCIDENTS:  # drop the oldest guarded or manual ones first, then the oldest of all
        ranked = sorted(out, key=lambda r: (r.status == OPEN, _when(r.last_seen)))
        keep = {r.id for r in ranked[len(out) - MAX_INCIDENTS:]}
        out = [r for r in out if r.id in keep]
    return out


def from_glitch(g: glitches.Glitch) -> tuple[str, str, str]:
    """(source, kind, summary) for one glitch. Pure. Only the kind, a logger name and a log template are used;
    the template is cut at its first colon again here because the file may have been edited by hand."""
    d = g.detail if isinstance(g.detail, dict) else {}
    kind = g.kind
    if kind == "no_reply":
        kind, said = f"no_reply:{clean(d.get('after', ''), 30)}", "no reply to a question"
    elif kind == "slow_turn":
        kind, said = f"slow_turn:{'text' if d.get('slow') == 'text' else 'voice'}", "a slow reply"
    elif kind in ("error", "warning"):
        template = glitches.safe_template(d.get("message", ""))
        logger = clean(d.get("logger", ""), 60)
        kind, said = f"{kind}:{logger}:{template}", f"{kind} from {logger}: {template}"
    else:
        said = kind.replace("_", " ")
    return "arvex", kind, said


def from_last_run(record: dict, state: str | None) -> tuple[str, str, str] | None:
    """(source, kind, summary) when the last run crashed. Only CRASHED counts. Pure."""
    if state != lifeline.CRASHED:
        return None
    if record.get("state") == lifeline.CRASHED:
        return "lifeline", "crash:error", "ARVEX crashed with an unhandled error"
    return "lifeline", "crash:fatal", "ARVEX hit a fatal error"
