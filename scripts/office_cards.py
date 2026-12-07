"""Build `cards.json` for the HQ CARDS tab (#1183): EARNINGS, VIDEOS, CALENDAR, REPORTS and ACCOUNTS.

A plain script: it reads local files only (no network, no Claude, no git hosting API) and writes one small JSON
file next to `/office/data.json`. It runs on Dilshan's PC straight after `data.json` is built (docs/gitea.md), because
the money and video files live in the git-ignored `data/` folder there. The output holds totals and labels only and is
never committed or published to Pages. A card whose source is missing or broken is left out, and the page keeps its
EXAMPLE DATA for that card alone.

    python scripts/office_cards.py --out C:/gitea/www/office/cards.json --web https://<host>

The shared helpers are in scripts/office_cards_io.py and the EARNINGS, REPORTS and ACCOUNTS cards in
scripts/office_cards_sources.py (moved there in #1773); this file re-exports them.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arvex.youtube.channels import CHANNELS, TIMEZONE  # noqa: E402
from scripts.office_cards_io import (  # noqa: E402, F401  (re-exported: moved, #1773)
    _REPORT,
    LEDGERS,
    NAME_MAX,
    PLATFORMS,
    REPORT_DIR,
    SETTINGS,
    STATUSES,
    SYMBOLS,
    TAIL,
    UPLOADED,
    NoSource,
    _ago,
    _iso,
    _money,
    _mtime,
    _name,
    _read_json,
    _tail,
    _when,
)
from scripts.office_cards_sources import _git_time, accounts, earnings, reports  # noqa: E402, F401

VERSION = 1


def _zone() -> ZoneInfo:
    try:
        return ZoneInfo(TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise NoSource("no time zone data") from None


def _uploads(root: Path) -> list[tuple[str, datetime]]:
    out = []
    for rec in _tail(root / UPLOADED):
        at = _when(rec.get("publish_at"))
        if at and isinstance(rec.get("channel"), str):
            out.append((rec["channel"], at))
    return out


def videos(root: Path, now: datetime) -> dict:
    uploads = _uploads(root)
    names = {c.id: c.name for c in CHANNELS}
    counts = {c.id: sum(1 for ch, at in uploads if ch == c.id and at <= now) for c in CHANNELS}
    past = [(at, ch) for ch, at in uploads if at <= now]
    future = [(at, ch) for ch, at in uploads if at > now and ch in names]
    nxt = min(future, default=None)
    last = max(past, default=None)
    zone = _zone()
    days = Counter(at.astimezone(zone).date() for at, _ in past)
    today = now.astimezone(zone).date()
    text = " · ".join(f"{names[c.id]} {counts[c.id]}" for c in CHANNELS) + " published."
    text += f" Last upload {names.get(last[1], 'a channel')} {_ago(now - last[0])} ago." if last else " No upload yet."
    v2 = f"{names[nxt[1]].upper()} {nxt[0].astimezone(zone):%a %H:%M}".upper() if nxt else "NONE SET"
    return {"status": "LIVE", "text": text, "v1": str(sum(counts.values())), "v2": v2, "l1": "PUBLISHED",
            "l2": "NEXT", "spark": [days[today - timedelta(days=i)] for i in range(13, -1, -1)],
            "updated_at": _iso(_mtime(root / UPLOADED)), "source": "shorts-uploads", "link": None}


def _slot_time(root: Path, channel_id: str, letter: str | None) -> time:
    ch = next(c for c in CHANNELS if c.id == channel_id)
    saved = _read_json(root / SETTINGS).get("slots")
    key = f"{channel_id}:{letter}" if letter else channel_id
    raw = saved.get(key) if isinstance(saved, dict) else None
    try:
        hour, minute = (int(x) for x in str(raw).split(":"))
        return time(hour, minute)
    except (ValueError, TypeError):
        pass
    if ch.ab_slots and letter:
        return ch.ab_slots["AB".index(letter)]
    return ch.slot or time(11, 0)


def calendar(root: Path, now: datetime) -> dict:
    zone = _zone()
    local = now.astimezone(zone)
    try:
        raw = _tail(root / UPLOADED)
    except NoSource:
        raw = []  # no uploads yet: the plan alone
    uploads = [(r["channel"], at) for r in raw
               if isinstance(r.get("channel"), str) and (at := _when(r.get("publish_at")))]
    letters = [r.get("slot") for r in raw if r.get("channel") == "revo"]
    revo_next = "B" if letters and letters[-1] == "A" else "A"
    plan: list[tuple[datetime, str]] = []
    for ch in CHANNELS:
        for ahead in range(8):
            day = local.date() + timedelta(days=ahead)
            if day.weekday() not in ch.post_days:
                continue
            booked = [at for c, at in uploads if c == ch.id and at.astimezone(zone).date() == day]
            at = booked[0] if booked else datetime.combine(
                day, _slot_time(root, ch.id, revo_next if ch.id == "revo" else None), tzinfo=zone)
            if at > now:
                plan.append((at, ch.id))
        # Only the very next A/B letter is known, so later Revo days reuse it: the time may move once it posts.
    if not plan:
        raise NoSource("no plan")
    plan.sort()
    at, cid = plan[0]
    name = next(c.name for c in CHANNELS if c.id == cid)
    per_day = Counter(p.astimezone(zone).date() for p, _ in plan)
    today_posts = per_day[local.date()]
    secs = int((at - now).total_seconds())
    countdown = f"{secs // 3600}H {secs % 3600 // 60:02d}M"
    sources = [root / SETTINGS, root / UPLOADED]
    stamps = [_mtime(p) for p in sources if p.is_file()]
    return {"status": "SCHEDULED", "text": f"Next post: {name}, {at.astimezone(zone):%a %H:%M} Melbourne time.",
            "v1": f"{today_posts:02d}", "v2": countdown, "l1": "TODAY", "l2": "NEXT",
            "spark": [per_day[local.date() + timedelta(days=i)] for i in range(7)],
            "updated_at": _iso(max(stamps, default=now)), "source": "week-plan", "link": None,
            "at": _iso(at)}


def build(root: Path, now: datetime, web: str = "", repo: str = "arvex/ARVEX") -> dict:
    makers: dict[str, Callable[[], dict]] = {
        "EARNINGS": lambda: earnings(root, now), "VIDEOS": lambda: videos(root, now),
        "CALENDAR": lambda: calendar(root, now), "REPORTS": lambda: reports(root, now, web, repo),
        "ACCOUNTS": lambda: accounts(root, now)}
    cards = {}
    for title, make in makers.items():
        try:
            cards[title] = make()
        except Exception:  # noqa: BLE001  one bad source costs only its own card
            continue
    return {"version": VERSION, "generated": _iso(now), "cards": cards}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--web", default="", help="the code server's web address, for the report link")
    ap.add_argument("--repo", default="arvex/ARVEX")
    args = ap.parse_args(argv)
    out = build(args.root, datetime.now(timezone.utc), args.web, args.repo)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_name(args.out.name + ".tmp")
    tmp.write_text(json.dumps(out, indent=1), encoding="utf-8")
    os.replace(tmp, args.out)
    print(f"cards: {', '.join(out['cards']) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
