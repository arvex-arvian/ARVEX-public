"""Disk guard: pushes Dilshan's phone when free space on C: drops under a limit (default 20 GB).

    python scripts/disk_guard.py              # check C:, push if low (every 2 hours at most)
    python scripts/disk_guard.py --dry-run    # print what it would do, send and save nothing

Run it every 15 minutes from Task Scheduler. One push every 2 hours while low, and one "back to normal" push when
the space recovers. The ntfy topic comes from .env (ARVEX_NTFY_*) and is never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiohttp  # noqa: E402

from arvex.config import PROJECT_ROOT, load_env_file  # noqa: E402
from arvex.notify import Urgency  # noqa: E402
from arvex.notify.channels import NtfyChannel  # noqa: E402
from arvex.watch.office_state import save_atomic  # noqa: E402

GB = 1024**3
DEFAULT_LIMIT_GB = 20.0
REPEAT_SECONDS = 2 * 3600
STATE_FILE = PROJECT_ROOT / "data" / "disk_guard.json"


def decide(free_gb: float, limit_gb: float, last_push: float, was_low: bool, now: float) -> tuple[str | None, bool]:
    """Returns (text to push or None, is_low now). Pure, so tests need no disk."""
    if free_gb < limit_gb:
        if now - last_push >= REPEAT_SECONDS:
            return f"C: is low: {free_gb:.1f} GB free (limit {limit_gb:g} GB). Clean up or compact Docker.", True
        return None, True
    if was_low:
        return f"C: is back to normal: {free_gb:.1f} GB free.", False
    return None, False


def parse_limit(raw: str | None) -> float:
    """ARVEX_DISK_MIN_GB, or the default when it is blank, not a number, not finite or not above 0."""
    try:
        value = float(raw) if raw else DEFAULT_LIMIT_GB
    except ValueError:
        return DEFAULT_LIMIT_GB
    return value if math.isfinite(value) and value > 0 else DEFAULT_LIMIT_GB


def _ntfy() -> NtfyChannel | None:
    topic = os.environ.get("ARVEX_NTFY_TOPIC", "").strip()
    if not topic:
        return None
    return NtfyChannel(topic, os.environ.get("ARVEX_NTFY_URL", "").strip(),
                       os.environ.get("ARVEX_NTFY_TOKEN", "").strip(),
                       session_factory=lambda: aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)))


def _load() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--drive", default="C:\\")
    args = parser.parse_args(argv)
    load_env_file(PROJECT_ROOT / ".env")
    limit = parse_limit(os.environ.get("ARVEX_DISK_MIN_GB", "").strip())
    try:
        free_gb = shutil.disk_usage(args.drive).free / GB
    except OSError as err:
        print(f"disk guard: can't read free space on {args.drive}: {err}")
        return 1
    state = _load()
    text, low = decide(free_gb, limit, float(state.get("last_push", 0)), bool(state.get("low")), time.time())
    if text is None:
        print(f"disk guard: {free_gb:.1f} GB free; push: none needed")
        return 0
    if args.dry_run:
        print(f"disk guard: {free_gb:.1f} GB free; dry run, would send: {text}")
        return 0
    channel = _ntfy()
    try:
        sent = bool(channel and channel.configured and await channel.send(text, Urgency.URGENT))
    finally:
        if channel is not None:
            await channel.close()
    # A failed low push saves nothing, so the next run tries again. A failed all-clear still saves low=False:
    # that one push is lost, but the guard stops repeating it.
    if sent or not low:
        try:
            save_atomic(STATE_FILE, json.dumps({"low": low,
                                                "last_push": time.time() if sent else state.get("last_push", 0)}))
        except OSError:
            print("disk guard: couldn't save the state")  # a missed save only repeats a push later
    print(f"disk guard: {free_gb:.1f} GB free; push: {'sent' if sent else 'skipped (ntfy not set up or failed)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
