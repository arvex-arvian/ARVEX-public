"""Bug watch feed (#1187): writes the JSON that HQ's WATCH, VIDEOS and TREE tabs read. Plain script, no Claude.

It replaces the hand-run log watcher whose `events.json` stopped on 29 Oct. Each run reads ARVEX's own files on
this PC and writes two files for the static pages:

- `events.json` (WATCH, and the old /office/bugs/ page): the same shape as before,
  `{beat, health, metrics, spend, events}`. `health` comes from `arvex/hardware.py` (memory) and psutil (CPU,
  is ARVEX running); `metrics` and `events` from today's `logs/arvex.log` (and `logs/crash.log`); `spend` from
  `data/usage.jsonl`. Anything this PC doesn't record stays empty or null, never made up.
- `videos.json` (VIDEOS and TREE): per channel the uploads in `data/youtube/shorts/uploaded.jsonl`, the posting
  slots from `data/youtube/shorts-settings.json`, views from the stats report (`data/youtube/insights.json`) when
  it exists, and the latest Short's pipeline read from its folder. Steps nothing records are "untracked".

Run it once a minute (Task Scheduler), or keep it running with `--loop 60`:

    .venv\\Scripts\\python.exe scripts\\bug_watch_feed.py --loop 60

Read-only on ARVEX's files; it only writes the two output files (atomically, so a page never reads half a file).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex import hardware  # noqa: E402, F401  (memory numbers, the same as "what can this PC run?")
from arvex.config import PROJECT_ROOT  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# re-exported: the log, health, money and video parts moved to bug_watch_feed_*.py in #1772
from bug_watch_feed_health import VITALS_KEEP, _is_arvex, read_health, read_spend  # noqa: E402, F401
from bug_watch_feed_io import _read_json, _when, write_atomic  # noqa: E402, F401
from bug_watch_feed_log import (  # noqa: E402, F401
    _ANSWERED,
    _CRASH,
    _CRASH_START,
    _EXPECT,
    _PHONE,
    _SKIP,
    _STAMP,
    _STATES,
    EVENTS_HOURS,
    EVENTS_KEEP,
    KEEP,
    LOG_TAIL_BYTES,
    PHONE_KEEP,
    SLOW_TEXT,
    SLOW_VOICE,
    WAIT_REPLY,
    _push,
    _set_state,
    measure,
    new_metrics,
    read_tail,
    stamp,
)
from bug_watch_feed_problems import (  # noqa: E402, F401
    LOG_LINE_KEEP,
    crash_events,
    find_problems,
    finish_state,
    read_log,
    safe_log_line,
)
from bug_watch_feed_videos import (  # noqa: E402, F401
    _VIEWS,
    PUBLIC_EVERY,
    RECENT_KEEP,
    STEPS,
    UNTRACKED,
    YOUTUBE_CHANNELS,
    fetch_public_channel,
    latest_short,
    public_videos,
    read_videos,
    short_steps,
)
from bug_watch_privacy import HOSTS  # noqa: E402
from bug_watch_push import Pusher  # noqa: E402

DEFAULT_OUT = Path(r"C:\gitea\www\office\bugs\events.json")


def default_host() -> str:
    """Which laptop this is (#1905): ARVEX_WATCH_HOST, else dilshan where the office folder exists, else private."""
    given = os.environ.get("ARVEX_WATCH_HOST", "").strip().lower()
    if given in HOSTS:
        return given
    return "dilshan" if DEFAULT_OUT.parent.is_dir() else "private"


def build(root: Path, out: Path, now: float, psutil_module=None, sample: float = 1.0, sleep=time.sleep,
          host: str = "dilshan") -> dict:
    """One full events.json, from the files on this PC."""
    old = _read_json(out)
    prev = ((old.get("health") or {}).get("vitals") or []) if isinstance(old, dict) else []
    heard = _read_json(root / "data" / "heard_check.json")
    threshold = heard.get("min_confidence", 0.45) if isinstance(heard, dict) else 0.45
    health = read_health(prev, now, psutil_module, sample, sleep, root)
    metrics, events, _ = read_log(root, now, threshold)
    finish_state(metrics, health["running"], now)
    spend = read_spend(root / "data" / "usage.jsonl", out.with_name("credit.json"), now)
    return {"host": host, "beat": now, "health": health, "metrics": metrics, "spend": spend, "events": events}


def run_once(root: Path, out: Path, videos_out: Path | None, sample: float = 1.0, host: str = "dilshan",
             pusher: Pusher | None = None) -> dict:
    feed = build(root, out, time.time(), sample=sample, host=host)
    write_atomic(out, feed)
    if pusher is not None:
        pusher.push(feed)  # never raises; a failed push leaves the file above and the next round tries again
    if videos_out is not None:
        now = datetime.now(timezone.utc)
        public = public_videos(videos_out.with_name("youtube-public.json"), now)
        write_atomic(videos_out, read_videos(root, now, public))
    return feed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="events.json to write (default: %(default)s)")
    ap.add_argument("--videos-out", type=Path, default=None,
                    help="videos.json to write (default: office/videos.json, next to the bugs folder)")
    ap.add_argument("--no-videos", action="store_true", help="write events.json only")
    ap.add_argument("--root", type=Path, default=PROJECT_ROOT, help="the ARVEX folder with logs/ and data/")
    ap.add_argument("--loop", type=float, default=0, metavar="SECONDS", help="keep writing every SECONDS (0: once)")
    ap.add_argument("--host", choices=HOSTS, default=None,
                    help="which laptop this is (default: ARVEX_WATCH_HOST, else dilshan if the office folder exists)")
    ap.add_argument("--push-url", default=os.environ.get("ARVEX_WATCH_PUSH_URL", "").strip(),
                    help="send each round to this tailnet https URL (default: ARVEX_WATCH_PUSH_URL; blank: no push)")
    ap.add_argument("--sample", type=float, default=1.0, help="seconds to measure CPU over (default: 1)")
    args = ap.parse_args(argv)
    videos_out = None if args.no_videos else (args.videos_out or args.out.parent.parent / "videos.json")
    host = args.host or default_host()

    def say(message: str) -> None:
        print(f"{datetime.now():%H:%M:%S} {message}", file=sys.stderr, flush=True)

    # Only PRIVATE pushes; the ingest refuses dilshan.
    pusher = Pusher(args.push_url, host, log=say) if args.push_url and host == "private" else None
    while True:
        started = time.monotonic()
        try:
            feed = run_once(args.root, args.out, videos_out, args.sample, host, pusher)
            h = feed["health"]
            print(f"{datetime.now():%H:%M:%S} wrote {args.out}: running={h['running']} cpu={h['cpu']}% "
                  f"free={h['ram_free_gb']} GB, {len(feed['events'])} problems", flush=True)
        except OSError as exc:  # a locked or missing output folder: say so and try again next round
            print(f"{datetime.now():%H:%M:%S} couldn't write the feed: {exc}", file=sys.stderr, flush=True)
            if not args.loop:
                return 1
        except Exception as exc:  # noqa: BLE001  one bad round (e.g. a broken settings file) must not stop the loop
            print(f"{datetime.now():%H:%M:%S} feed round failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            if not args.loop:
                return 1
        if not args.loop:
            return 0
        time.sleep(max(1.0, args.loop - (time.monotonic() - started)))


if __name__ == "__main__":
    raise SystemExit(main())
