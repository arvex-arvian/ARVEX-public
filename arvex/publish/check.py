"""The publish check (#1102): compare each live page with its runsheet, save the answer, say it.

Read only, plain code, no LLM. Result per item in `<runsheet>.check.json`, the same rules as the YouTube post
check (`youtube/postcheck.py`): `ok` is final until the weekly re-check (WEEKLY after it was checked); `failed`
is checked again every run; `unreached` (offline, blocked, captcha, check by hand) is tried again next run and
never overwrites a saved `failed`. Platforms the check may not fetch (Fiverr, Upwork) only get their off-platform
links checked, and end as `unreached` with the note "check by hand", once a week. Notes and push texts hold
platform names, titles and short reasons only: no URL with a query.

Split (#1743): the result types and saved files live in `results.py`, the spoken and pushed text in `speech.py`.
Both are re-exported here, so `check.<name>` keeps working.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json  # noqa: F401  (kept reachable as `check.json`, as before the split)
import logging
from datetime import datetime
from pathlib import Path

from .fetch import LINK_TIMEOUT, PAGE_TIMEOUT, Fetcher, Unreachable
from .pages import CHECKABLE, Blocked, Live, host_ok, norm, parse
from .results import (
    HAND,
    MAX_AT_ONCE,
    PHRASES,
    PUSH_MAX,
    WEEKLY,
    Item,
    Result,
    _check_path,
    _due,
    _from_saved,
    _read,
    _save,
    mark_pushed,
    saved_results,
)
from .runsheet import Runsheet, all_sheets
from .speech import push_text, spoken, summary_line

__all__ = ["CHECKABLE", "HAND", "MAX_AT_ONCE", "PHRASES", "PUSH_MAX", "WEEKLY", "Item", "Result", "check_due",
           "compare", "mark_pushed", "push_text", "saved_results", "spoken", "summary_line"]

log = logging.getLogger(__name__)


def _lines(text: str) -> list[str]:
    return [n for n in (norm(x) for x in text.splitlines()) if n]


def _bad_link(status: int | None) -> bool:
    return status is not None and not 200 <= status < 400


def compare(sheet: Runsheet, live: Live, link_status: dict[str, int | None]) -> list[Item]:
    """Pure. One item per thing checked. A link with status None (not reached) is left to the caller."""
    items: list[Item] = []
    shown = CHECKABLE.get(sheet.platform, frozenset())
    missing = sheet.missing()
    if missing:
        items.append(Item("runsheet", False, "planned but empty: " + ", ".join(missing)))
    hidden = sorted(f for f in sheet.planned if f not in shown and f != "links" and f not in missing)
    if hidden:
        items.append(Item("uncheckable", False, ", ".join(hidden)))
    if not live.public:
        items.append(Item("live", False, "the page is not live or not public"))
    else:
        items.append(Item("live", True))
        hay = norm(live.description + " " + live.text)
        for f in sorted(sheet.planned & shown - set(missing)):
            if f == "title":
                items.append(Item("title", norm(live.title) == norm(sheet.title)))
            elif f == "price":
                items.append(Item("price", live.price is not None and live.price == sheet.price))
            elif f == "description":
                lines = _lines(sheet.description)
                items.append(Item("description", bool(lines) and all(x in hay for x in lines)))
            elif f == "tags":
                items.append(Item("tags", {norm(t) for t in sheet.tags} <= {norm(t) for t in live.tags}))
            elif f == "images":
                items.append(Item("images", live.images >= sheet.images))
            elif f == "ai_disclosure":
                items.append(Item("ai_disclosure", norm(sheet.ai_disclosure or "") in hay))
            elif f == "extras":
                items.append(Item("extras", all(norm(v) in hay for v in sheet.extras.values())))
    if "links" in sheet.planned and "links" not in missing:
        dead = [u for u in sheet.links if _bad_link(link_status.get(u))]
        items.append(Item("links", not dead, f"{len(dead)} of {len(sheet.links)} links broken" if dead else ""))
    return items


# ---- the check ----

async def _link_statuses(fetcher: Fetcher, links: tuple[str, ...]) -> dict[str, int | None]:
    gate = asyncio.Semaphore(MAX_AT_ONCE)

    async def one(url: str) -> tuple[str, int | None]:
        async with gate:
            try:
                return url, (await fetcher.get(url, LINK_TIMEOUT)).status
            except Unreachable:
                return url, None

    return dict(await asyncio.gather(*(one(u) for u in links)))


async def _check_one(sheet: Runsheet, fetcher: Fetcher, saved: dict | None) -> Result:
    was_pushed = bool(saved and saved["result"] == "failed" and saved.get("pushed"))

    def make(result: str, items: list[Item], note: str = "") -> Result:
        # one push per failed episode: the flag survives failed -> failed only, so a later regression pushes again
        return Result(sheet.platform, sheet.id, sheet.title, result, tuple(items), note,
                      was_pushed and result == "failed", None, True)

    def keep_failed(note: str) -> Result:
        if saved and saved["result"] == "failed":
            return dataclasses.replace(_from_saved(sheet.platform, sheet.id, sheet.title, saved), note=note,
                                       fresh=True)
        return make("unreached", [], note)

    live: Live | None = None
    if CHECKABLE.get(sheet.platform):
        try:
            page = await fetcher.get(sheet.url, PAGE_TIMEOUT)
        except Unreachable as exc:
            return keep_failed(exc.note)
        parsed = parse(sheet.platform, page)
        if isinstance(parsed, Blocked):
            return keep_failed(parsed.note)
        if isinstance(parsed, Live):
            live = parsed if host_ok(sheet.platform, page.final_url) else Live(public=False)
    check_links = "links" in sheet.planned and bool(sheet.links)
    links = await _link_statuses(fetcher, sheet.links) if check_links else {}
    if live is None:  # a platform that is never fetched: only the runsheet and its links can fail
        items = [i for i in compare(sheet, Live(public=False), links) if i.id not in ("live", "uncheckable")]
        if any(not i.ok for i in items):
            return make("failed", items)
        return make("unreached", items, HAND)
    items = compare(sheet, live, links)
    if any(not i.ok for i in items):
        return make("failed", items)
    if check_links and any(links.get(u) is None for u in sheet.links):
        return keep_failed("couldn't reach a link")
    return make("ok", items)


async def check_due(root: Path, fetcher: Fetcher, now: datetime) -> list[Result]:
    """Check each item that is due (never checked, failed, unreached, or ok for a week) and save the answer.
    Returns every item's result, checked now or read from its file."""
    results = []
    for path, sheet, error in await asyncio.to_thread(all_sheets, root):
        platform = path.parent.name
        if sheet is None:
            old = await asyncio.to_thread(_read, _check_path(root, platform, path.stem))
            results.append(Result(platform, path.stem, path.stem, "failed", (Item("runsheet", False, error),),
                                  pushed=bool(old and old.get("pushed") and old["result"] == "failed")))
            continue
        saved = await asyncio.to_thread(_read, _check_path(root, platform, sheet.id))
        if not _due(saved, now):
            results.append(_from_saved(sheet.platform, sheet.id, sheet.title, saved))
            continue
        fresh = await _check_one(sheet, fetcher, saved)
        try:
            await asyncio.to_thread(_save, root, fresh, now)
        except OSError:
            log.warning("publish check: could not save a result")
        results.append(fresh)
    return results
