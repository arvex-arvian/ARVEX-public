"""Build ARVEX's training set for the persona model (#37, was GitHub #177), from the daily log, on this PC only.

    python -m arvex.training_set              # writes data/training/ and prints what it kept and dropped
    python -m arvex.training_set --dry-run    # only the counts

The persona fine-tune (#178) teaches a small local model to sound like ARVEX. Its examples are Dilshan's own past
chats from the daily log (#1120, which he switched on himself and which never holds guest turns), shaped as chat
records: ARVEX's local persona prompt, his words, ARVEX's reply.

Safety (with the security review): every turn is cleaned again with the daily log's own cleaner (saved passwords,
tokens and emails masked) and dropped if it still looks like it holds a secret. Turns that used a tool are left out
(the reply leans on a tool result the model would never see, and tool use stays with the gate), so are ARVEX's own
fallback lines, very short or very long turns and repeats. The files are written to `data/training/` (git-ignored),
never uploaded or sent anywhere; nothing calls Claude or the network. One in ten examples, picked by a stable hash,
goes to the evaluation file so the trained model can be checked on chats it never saw.

Forgetting reaches these copies: the files list the log days they came from, and the daily log's "forget a day",
"wipe" and keep-days expiry delete them when they hold a forgotten day (`forget`). A folder `.gitignore` keeps them
out of git wherever `ARVEX_DB_PATH` puts them. Known limit: a reply the owner cut off is logged as only the heard
part, and the log doesn't mark it, so such a reply can be kept as a short example.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import zlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .brain.fallbacks import SAID_BACKUP, SAID_BOTH_DOWN, SAID_CLAUDE_DOWN, SAID_NO_KEY
from .daylog_parse import clean_turn
from .local_persona import LOCAL_PERSONA, local_prompt
from .training_files import DAYS_FILE, EVAL_FILE, TRAIN_FILE, forget, training_dir, write  # noqa: F401

OWNER_SOURCES = ("voice", "typed", "phone")  # the daily log's owner turns; anything else (a guest) is never read
MIN_WORDS, MAX_REPLY_CHARS = 2, 1200
EVAL_SHARE = 10  # one example in ten goes to the evaluation file
FALLBACKS = tuple(s.strip() for s in (SAID_BACKUP, SAID_BOTH_DOWN, SAID_CLAUDE_DOWN, SAID_NO_KEY))


def _why_dropped(user: str, reply: str, tools: str, seen: set[str]) -> str:
    """'' to keep the turn, else the reason it is left out."""
    if tools.strip() not in ("", "[]"):  # a tool ran, or a skill answered (the log stores the skill's name)
        return "used a tool"
    # A prefix, not the whole line: the backup brain's own answer follows SAID_BACKUP and SAID_CLAUDE_DOWN.
    if any(reply.startswith(line[:40]) for line in FALLBACKS):
        return "a fallback line"
    if len(user.split()) < MIN_WORDS or len(reply.split()) < MIN_WORDS:
        return "too short"
    if len(reply) > MAX_REPLY_CHARS:
        return "too long"
    key = " ".join(user.lower().split())
    if key in seen:
        return "a repeat"
    seen.add(key)
    return ""


def build(rows: Iterable[tuple[str, str, str]], user_name: str) -> tuple[list[dict], list[dict], Counter]:
    """(train, eval, counts) from (user_text, reply_text, tools) rows. Pure: no files, no network."""
    system = local_prompt(LOCAL_PERSONA, user_name)
    train, evals, counts, seen = [], [], Counter(), set()
    for user_raw, reply_raw, tools in rows:
        user, reply = clean_turn(user_raw or ""), clean_turn(reply_raw or "")
        if user is None or reply is None:
            counts["looked like a secret"] += 1
            continue
        why = _why_dropped(user.strip(), reply.strip(), tools or "", seen)
        if why:
            counts[why] += 1
            continue
        record = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": user.strip()},
                               {"role": "assistant", "content": reply.strip()}]}
        (evals if zlib.crc32(user.strip().lower().encode()) % EVAL_SHARE == 0 else train).append(record)
        counts["kept"] += 1
    return train, evals, counts


def read_rows(db_path: Path) -> list[tuple[str, str, str, str]]:
    """The daily log's owner turns as (day, user_text, reply_text, tools), oldest first.

    An absent log or table is no rows; any other database error (locked, unreadable) raises ``sqlite3.Error``."""
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'daylog'").fetchone():
            return []
        # One ? per OWNER_SOURCES entry; a fixed string so no SQL is ever built from values.
        return conn.execute("SELECT day, user_text, reply_text, tools FROM daylog WHERE source IN (?, ?, ?)"
                            " ORDER BY id", OWNER_SOURCES).fetchall()
    finally:
        conn.close()


def report(counts: Counter, out: Path | None) -> str:
    dropped = ", ".join(f"{n} {why}" for why, n in sorted(counts.items()) if why != "kept") or "none"
    if out is None:
        return f"Kept {counts['kept']} chats (dry run, nothing written). Left out: {dropped}."
    return (f"Kept {counts['kept']} chats in {out}. Left out: {dropped}. These are your own chats: keep them on "
            "this PC and never upload them to a hosted fine-tune service. Forgetting a day or wiping the daily "
            "log deletes them too.")


@dataclass(frozen=True)
class Outcome:
    """What one build did: counts only, never chat text. ``reason`` is "", "empty" or "unreadable"."""

    kept: int
    left_out: int
    wrote: bool
    reason: str = ""
    counts: Counter = field(default_factory=Counter)


def refresh(db_path: Path, user_name: str, dry_run: bool) -> Outcome:
    """Read the daily log, build the set and write it next to the database: the CLI and the voice skill (#37).

    Never writes when nothing is kept, so a good set is never replaced by an empty one, and never when the log
    can't be read (locked or damaged)."""
    try:
        rows = read_rows(db_path)
    except sqlite3.Error:
        return Outcome(0, 0, False, "unreadable")
    train, evals, counts = build([r[1:] for r in rows], user_name)
    kept = counts["kept"]
    left_out = sum(n for why, n in counts.items() if why != "kept")
    if kept == 0:
        return Outcome(0, left_out, False, "empty", counts)
    if not dry_run:
        write(training_dir(db_path), train, evals, (r[0] for r in rows))
    return Outcome(kept, left_out, not dry_run, "", counts)


def main(argv: list[str] | None = None) -> int:
    from .config import Settings

    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--dry-run", action="store_true", help="count only, write nothing")
    opts = args.parse_args(argv)
    settings = Settings.from_env()
    done = refresh(settings.db_path, settings.user_name, opts.dry_run)
    if done.reason == "unreadable":
        print("Couldn't read the daily log. Nothing was written; try again.", file=sys.stderr)
        return 1
    if done.reason == "empty":
        print(f"Nothing usable in the daily log yet ({done.left_out} chats left out). The training set was left "
              "as it was.")
        return 0
    print(report(done.counts, training_dir(settings.db_path) if done.wrote else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
