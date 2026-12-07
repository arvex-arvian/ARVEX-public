"""How even the CI test parts are, by measured time (#2140), and the timing file that evens them when they aren't.

    python -m pytest -q --shard-times times.json          # measure every test file once (a full run)
    python scripts/shard_balance.py times.json            # both parts' times under the hash split
    python scripts/shard_balance.py times.json --write    # and write tests/shard_times.json if they differ by > 25%
    python scripts/shard_balance.py times.json --parts 3  # the same for a 3-part split (CI_SHARDS ["1/3",...])

Several timing files (one per CI part) can be given; they are added together. The checked-in file is written only
when the hash split's parts differ by more than UNEVEN (a quarter of the longer part), so a small difference never
churns the repo. Without that file, tests/sharding.py splits by the hash alone, as before. Plain script, no AI.
Give the same --parts as CI_SHARDS has parts: the file's plan is rebuilt for whatever N each CI job runs with.

Owner role: devops-engineer, run by hand (lesson 25, #1932). Gitea or network down: no effect, it reads and writes
local files only. 10x load: ten times the test files is still one pass over a small JSON file. Who notices when it
stops: nobody needs to, it never runs by itself; the `shard k/N` line in each CI log shows when the parts drift.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.sharding import TIMES, balanced, shard_of  # noqa: E402

PARTS = 2
UNEVEN = 0.25


def load(paths: list[Path]) -> dict[str, float]:
    files: dict[str, float] = {}
    for path in paths:
        for name, seconds in (json.loads(path.read_text(encoding="utf-8")).get("files") or {}).items():
            key = name.replace("\\", "/")
            files[key] = files.get(key, 0.0) + float(seconds)
    return files


def totals(times: dict[str, float], part: dict[str, int], n: int = PARTS) -> list[float]:
    out = [0.0] * n
    for name, seconds in times.items():
        out[part[name] - 1] += seconds
    return out


def uneven(parts: list[float]) -> float:
    """How far apart the longest and shortest parts are, as a share of the longest (0 = even)."""
    return (max(parts) - min(parts)) / max(parts) if max(parts) > 0 else 0.0


def report(times: dict[str, float], n: int = PARTS) -> tuple[list[str], bool]:
    """(lines to print, whether the timing file should be written)."""
    by_hash = totals(times, {f: shard_of(f, n) for f in times}, n)
    by_time = totals(times, balanced(times, n), n)
    gap = uneven(by_hash)
    lines = [f"{len(times)} test files, {sum(times.values()):.0f} s in all.",
             "Hash split:    " + ", ".join(f"part {k + 1} {s:.0f} s" for k, s in enumerate(by_hash))
             + f" ({gap:.0%} apart)",
             "Balanced split: " + ", ".join(f"part {k + 1} {s:.0f} s" for k, s in enumerate(by_time))
             + f" ({uneven(by_time):.0%} apart)"]
    write = gap > UNEVEN
    lines.append(f"More than {UNEVEN:.0%} apart: write {TIMES.relative_to(ROOT).as_posix()}." if write
                 else f"Within {UNEVEN:.0%}: the hash split stays, no timing file.")
    return lines, write


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("times", nargs="+", type=Path)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--parts", type=int, default=PARTS, help="how many parts CI runs (CI_SHARDS), default 2")
    args = parser.parse_args(argv)
    if args.parts < 2:
        parser.error("--parts must be 2 or more")
    times = load(args.times)
    lines, write = report(times, args.parts)
    print("\n".join(lines))
    if args.write and write:
        rounded = {name: round(sec, 1) for name, sec in sorted(times.items())}
        TIMES.write_text(json.dumps({"parts": args.parts, "files": rounded}, indent=1) + "\n", encoding="utf-8")
        print(f"Wrote {TIMES.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
