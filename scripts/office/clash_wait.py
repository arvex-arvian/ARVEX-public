"""Tickets that wait a round so two jobs never build on the same files at once (#1934).

A ticket waits, and is not failed or relabelled, while:
- a file path named in its body (`scripts/foo.py`) is changed by an open PR,
- it names a hotspot from scripts/clash_hotspots.py (by path, or by a file name no other hotspot shares) and an open
  PR changes that hotspot,
- its "Depends on #N" or "Part of #N" names an issue an open PR links: a follow-up starts once the first part has
  merged, on its own new branch from main.
A ticket that names no files and no first part never waits here, so the queue can't stall on it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

import clash_hotspots

from .model import _CLOSES, Ticket

_PART_OF = re.compile(r"\bpart of\b[:*\s]*#(\d+)", re.IGNORECASE)
_TOKEN = re.compile(r"[\w./\\-]+")
_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,5}$")


def named_paths(text: str) -> set[str]:
    """The repo file paths a text names: a folder and a file name with an extension, such as `scripts/foo.py`."""
    found = set()
    for token in _TOKEN.findall(text or ""):
        path = token.replace("\\", "/").rstrip(".-").lstrip("/")
        while path.startswith("./"):
            path = path[2:]
        if "/" in path and _EXT.search(path.rsplit("/", 1)[1]):
            found.add(path)
    return found


def named_hotspots(text: str, hotspots: Sequence[str] = clash_hotspots.HOTSPOTS) -> set[str]:
    """The hotspots a text names by path, or by a file name only that hotspot has."""
    text = (text or "").replace("\\", "/")
    names = [h.rsplit("/", 1)[-1] for h in hotspots]
    found = set()
    for path, name in zip(hotspots, names, strict=True):
        unique = names.count(name) == 1
        pattern = re.escape(path if not unique else name)
        # Not inside a longer path: `docs/x/README.md` names that README, not the root one.
        if re.search(rf"(?<![\w./-]){pattern}(?![\w/-])", text):
            found.add(path)
    return found


def ticket_files(t: Ticket, hotspots: Sequence[str] = clash_hotspots.HOTSPOTS) -> set[str]:
    """The files a ticket says it will touch: the paths and hotspots its body names."""
    return named_paths(t.body) | named_hotspots(t.body, hotspots)


def pr_links(body: str) -> set[int]:
    """Issues a PR body closes or is part of."""
    return {int(n) for n in (*_CLOSES.findall(body or ""), *_PART_OF.findall(body or ""))}


def first_parts(t: Ticket) -> set[int]:
    """The issues a ticket follows: its "Depends on" line and any "Part of #N"."""
    return (t.depends_on | {int(n) for n in _PART_OF.findall(t.body)}) - {t.number}


def pr_paths(pr: dict) -> set[str]:
    """The files a PR changes, from `gh pr list --json files` (no files read: none)."""
    return {f["path"] for f in pr.get("files") or [] if isinstance(f, dict) and f.get("path")}


def waits_with_files(pr_files: list | None, tickets: Iterable[Ticket], prs: Sequence[dict],
                     hotspots: Sequence[str] = clash_hotspots.HOTSPOTS) -> dict[int, str]:
    """clash_waits() with each open PR's files from `gh pr list --json number,files`. None (the read failed) or an
    odd entry only drops those file checks this round; follow-ups still wait on the PR bodies."""
    entries = pr_files if isinstance(pr_files, list) else []
    files = {p["number"]: p.get("files") for p in entries if isinstance(p, dict) and "number" in p}
    return clash_waits(tickets, [{**p, "files": files.get(p["number"])} for p in prs], hotspots)


def clash_waits(tickets: Iterable[Ticket], prs: Sequence[dict],
                hotspots: Sequence[str] = clash_hotspots.HOTSPOTS) -> dict[int, str]:
    """{ticket number: the one plain line saying why it waits}. Paths and numbers only, never ticket text.

    prs are the open PRs, each with number, body and (when read) files. A ticket's own PR doesn't hold it."""
    prs = sorted(prs, key=lambda p: p["number"])
    links = {p["number"]: pr_links(p.get("body") or "") for p in prs}
    paths = {p["number"]: pr_paths(p) for p in prs}
    waits: dict[int, str] = {}
    for t in tickets:
        others = [p["number"] for p in prs if t.number not in links[p["number"]]]
        wanted = sorted(ticket_files(t, hotspots))
        clash = next(((f, n) for f in wanted for n in others if f in paths[n]), None)
        if clash:
            waits[t.number] = f"#{t.number} waits: {clash[0]} is in open PR #{clash[1]}"
            continue
        follows = next(((i, n) for i in sorted(first_parts(t)) for n in others if i in links[n]), None)
        if follows:
            waits[t.number] = f"#{t.number} waits: its first part #{follows[0]} is in open PR #{follows[1]}"
    return waits
