"""Auto bug tickets (#1506): the watcher's problems become Gitea tickets the office picks up on its own.

Plain script, no Claude, meant to run every 10 minutes on the office PC. It reads the HQ WATCH feed
(C:\\gitea\\www\\office\\bugs\\events.json, written by scripts/bug_watch_feed.py) and files a ticket when:
- ARVEX crashed (kind CRASH) in the last day, at once. crash.log has no time per crash, so the feed dates a crash
  by the start of its run; the state file remembers the newest one already handled;
- the same ERROR came 3 or more times in the last hour;
- the voice failed ("Text-to-speech failed again") in the last hour;
- 10 or more slow answers (kind SLOW) came in the last hour;
- the feed itself stopped updating for 30 minutes, still the same on two runs in a row (not just the PC waking up).

Each ticket is labelled bug + office-queue (+ priority: high for a crash) in "Office wiring", so the office manager
starts a developer on it like any other ticket; without office-queue when the robot may not queue there (#1967,
bug_milestone.py). One ticket per problem: new sightings add a comment to the open ticket (at most every 6 hours); a
problem seen again after its ticket was closed opens a new one that links the old. At most 3 new tickets per run.
Privacy: only fixed titles, the logger name and the code's own first words (letters only), counts and times. Never
what Dilshan said: the feed already cuts every line at its first colon unless it is a known safe line.

    python scripts/office-pc/auto_bug_tickets.py            # file tickets (needs ARVEX_GITEA_TOKEN in .env)
    python scripts/office-pc/auto_bug_tickets.py --dry-run  # read Gitea, print what it would do, change nothing

Which events count sits in bug_problems.py, the state file in bug_state.py (#1778) and the PRIVATE feed and the
"feed stopped" rule in bug_feeds.py, next to this file.
WINDOW, THRESHOLD and the other limits are imported from bug_problems: patching them here does not change problems().
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import sys
import time
from collections.abc import Callable
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # #1778: loaded by file path, not as a package
from bug_feeds import FEED_PRIVATE_NAME, PRIVATE_STALE, private_problems, settle_stale_beat  # noqa: E402,F401
from bug_milestone import queue_milestone  # noqa: E402
from bug_problems import (  # noqa: E402,F401 - sits next to this file; re-exported
    _LINE,
    DAY,
    ERROR_REPEATS,
    FEED_STALE,
    HOUR,
    THRESHOLD,
    WINDOW,
    body_of,
    key_of,
    problems,
)
from bug_state import Call, _closed_at, _load_state, _open_bug_titles, _save_state  # noqa: E402,F401 - re-exported

FEED = pathlib.Path(r"C:\gitea\www\office\bugs\events.json")
STATE = pathlib.Path(r"C:\gitea\office-tools\auto_bug_state.json")
COMMENT_GAP = 6 * HOUR
MAX_NEW = 3  # new tickets per run: each one starts a paid developer run
CALL_TIMEOUT = 15.0


def run(call: Call, log: Callable[[str], None], now: float | None = None, feed: pathlib.Path = FEED,
        state_file: pathlib.Path = STATE, dry_run: bool = False,
        private_feed: pathlib.Path | None = None) -> list[str]:
    """One pass: file or comment on tickets for both laptops' feeds. Returns what it did, one entry per action.
    `private_feed` defaults to events-private.json next to `feed` (#1905)."""
    now = time.time() if now is None else now
    private = private_problems(private_feed or feed.with_name(FEED_PRIVATE_NAME), now, log)
    dilshan_ok = True
    try:
        data = json.loads(feed.read_text(encoding="utf-8"))
        events, beat = data.get("events") or [], data.get("beat")
    except (OSError, ValueError, AttributeError) as exc:
        log(f"AUTO BUG: can't read the feed {feed} ({type(exc).__name__}), DILSHAN skipped")
        if not private:
            return ["skipped"]
        dilshan_ok, events, beat = False, [], None  # the PRIVATE feed is still handled on its own
    beat = float(beat) if isinstance(beat, (int, float)) else None
    state = _load_state(state_file, log)
    if dilshan_ok:  # no DILSHAN feed: leave its stale-beat memory as it was
        beat, changed = settle_stale_beat(state, beat, now)
        if changed:
            _save_state(state_file, state, log, dry_run)
    found = {k: {**p, "host": "DILSHAN", "base": k} for k, p in problems(events, now, beat).items()}
    found.update(private)
    if not found:
        return []
    try:
        labels = {lb["name"]: lb["id"] for pg in (1, 2, 3) for lb in call("GET", f"/labels?limit=50&page={pg}")}
        open_titles = _open_bug_titles(call)
        milestone, may_queue, why_not = queue_milestone(call)
    except Exception as exc:  # Gitea down or refusing: nothing changes, the next run tries again
        log(f"AUTO BUG skipped: Gitea call failed ({type(exc).__name__})")
        return ["skipped"]
    done: list[str] = []
    filed = 0
    for key, p in found.items():
        try:
            seen = state.get(key)
            times = p["times"]
            if seen and max(times) <= seen.get("last", 0):
                continue  # nothing new since the last run
            old = None
            if seen:
                try:
                    issue = call("GET", f"/issues/{seen['number']}")
                except Exception as exc:
                    if getattr(exc, "status", None) != 404:
                        raise
                    log(f"AUTO BUG ticket #{seen['number']} is gone, filing again: {p['title']}")
                    issue, seen = None, None
                if issue and issue.get("state") == "open":
                    if now - seen.get("commented", 0) >= COMMENT_GAP:
                        if not dry_run:
                            call("POST", f"/issues/{seen['number']}/comments",
                                 {"body": "Still happening. " + body_of(p["base"], p)})
                        seen["commented"] = now
                        done.append(f"commented #{seen['number']}")
                    seen["last"] = max(times)
                    continue
                if issue:  # closed: only what came after the close counts
                    closed = _closed_at(issue)
                    times = [t for t in times if t > closed]
                    if len(times) < THRESHOLD.get(key, ERROR_REPEATS):
                        seen["last"] = max(p["times"])
                        continue
                    old = seen["number"]
            title = f"Bug: {p['title']}"
            if title in open_titles:  # filed before this state file existed, or by hand: keep one ticket
                state[key] = {"number": open_titles[title], "commented": now, "last": max(times)}
                continue
            if filed >= MAX_NEW:
                log(f"AUTO BUG held for the next run (at most {MAX_NEW} new tickets a run): {p['title']}")
                done.append("held")
                continue
            want = ["bug"] + (["office-queue"] if may_queue else []) + (["priority: high"] if p["base"] == "crash" else [])
            missing = [x for x in want if x not in labels]
            if missing:
                log(f"AUTO BUG labels missing on Gitea: {', '.join(missing)}")
            body = f"Laptop: {p['host']}\n\n" + body_of(p["base"], {**p, "times": times}) + (f"\n\nCame back after #{old} was closed." if old else "")
            filed += 1
            if dry_run:
                log(f"AUTO BUG would file: {title}" + ("" if may_queue else f" (without office-queue: {why_not})"))
                done.append("would file")
                continue
            new = {"title": title, "body": body, "labels": [labels[x] for x in want if x in labels]}
            n = call("POST", "/issues", new | ({"milestone": milestone} if milestone is not None else {}))["number"]
            state[key] = {"number": n, "commented": now, "last": max(times)}
            open_titles[title] = n
            log(f"AUTO BUG ticket #{n}: {p['title']} ({len(times)} seen)"
                + ("" if may_queue else f", filed without office-queue as it could never start: {why_not}"))
            done.append(f"filed #{n}")
        except Exception as exc:  # one problem failing never stops the others, and the state is still saved
            log(f"AUTO BUG failed on {p['title']!r} ({type(exc).__name__}), trying again next run")
            done.append("failed")
    _save_state(state_file, state, log, dry_run)
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--feed", type=pathlib.Path, default=FEED, help="events.json to read (default: %(default)s)")
    ap.add_argument("--state", type=pathlib.Path, default=STATE, help="state file (default: %(default)s)")
    ap.add_argument("--dry-run", action="store_true",
                    help="read Gitea, print what would be filed, change nothing (saves no state, so it never shows"
                         " the two-run 'feed stopped' ticket)")
    args = ap.parse_args(argv)

    root = pathlib.Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    from arvex.config import load_env_file
    from arvex.watch.gitea import DEFAULT_REPO, DEFAULT_URL, GiteaClient

    load_env_file(root / ".env")
    token = os.environ.get("ARVEX_GITEA_TOKEN", "").strip()
    if not token:
        print("AUTO BUG skipped: ARVEX_GITEA_TOKEN isn't set in .env", file=sys.stderr)
        return 2
    url = os.environ.get("ARVEX_GITEA_URL", "").strip() or DEFAULT_URL
    repo = os.environ.get("ARVEX_GITEA_REPO", "").strip() or DEFAULT_REPO
    try:
        client = GiteaClient(url, token, repo, timeout=CALL_TIMEOUT)
    except ValueError as exc:
        print(f"AUTO BUG skipped: {exc}", file=sys.stderr)
        return 2
    loop = asyncio.new_event_loop()
    try:
        def call(method: str, path: str, body: Any = None) -> Any:
            return loop.run_until_complete(client.call(method, path, body=body))
        done = run(call, print, feed=args.feed, state_file=args.state, dry_run=args.dry_run)
    finally:
        loop.run_until_complete(client.close())
        loop.close()
    print(f"AUTO BUG {', '.join(done) or 'nothing to do'}")
    return 1 if "skipped" in done or "failed" in done else 0


if __name__ == "__main__":
    sys.exit(main())
