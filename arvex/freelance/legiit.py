"""Legiit services, one a day (#1083): which of the 7 is next, and which Dilshan has published.

The texts live in `dilshans-requests/earning/2026-10-29-legiit/legiit-kit.md`; here are only their letters,
short names and release days, in the same order. Dilshan publishes each one himself and says so ("Legiit service
C is live"); ARVEX never signs in to Legiit. What he has published is kept in `data/earning/legiit.json`
(git-ignored). A missing or broken file means nothing is live yet and never raises.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from ..config import PROJECT_ROOT

log = logging.getLogger(__name__)

DEFAULT_PATH = PROJECT_ROOT / "data" / "earning" / "legiit.json"
VERSION = 1


@dataclass(frozen=True)
class Service:
    letter: str
    name: str
    day: int  # release day, 1 to 7


SERVICES: tuple[Service, ...] = (
    Service("A", "CI/CD pipeline with GitHub Actions", 1),
    Service("B", "Docker and a cloud deploy", 2),
    Service("C", "Kubernetes on Azure AKS", 3),
    Service("D", "Put your AI app or ML model online", 4),
    Service("E", "Move your app to Azure", 5),
    Service("F", "Grafana dashboards and alerts", 6),
    Service("G", "AI chatbot for your business", 7),
)
BY_LETTER = {s.letter: s for s in SERVICES}


def next_service(live: set[str]) -> Service | None:
    """The unpublished service with the earliest release day, or None when all 7 are live."""
    return next((s for s in sorted(SERVICES, key=lambda s: s.day) if s.letter not in live), None)


def load(path: Path = DEFAULT_PATH) -> set[str]:
    """The letters marked live. A missing, unreadable or broken file gives an empty set. Never raises."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError) as exc:
        log.warning("The Legiit list couldn't be read (%s); treating nothing as live", type(exc).__name__)
        return set()
    raw = data.get("live") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return set()
    return {x for x in raw if isinstance(x, str) and x in BY_LETTER}


def save(live: set[str], path: Path = DEFAULT_PATH) -> None:
    """Write the live letters atomically. Raises OSError when it can't."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"version": VERSION, "live": sorted(live & BY_LETTER.keys())}, indent=2),
                   encoding="utf-8")
    os.replace(tmp, path)
