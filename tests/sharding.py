"""Split the test run into shards (#2088 part 2): `--shard 2/3` runs the second of three parts.

CI runs each part as its own job, so a busy office never runs one long job past the time limit. A part is a set of
whole test files, picked by a stable hash of the file's path: every run and every machine splits the same way, a
file's tests and module fixtures stay together, and the parts never run in parallel inside one process, so nothing
about the tests themselves has to be parallel-safe. With no `--shard` (or `1/1`) everything runs, as before.

Balance by time (#2140): `--shard-times out.json` writes each file's measured seconds; `scripts/shard_balance.py`
reports both parts' times and, only when they differ by more than a quarter, checks in `tests/shard_times.json`.
While that file is there, the files it names are spread by their time (longest first, onto the lighter part; ties
by path, so the split is the same everywhere), and a file it doesn't name still goes by the hash.
"""

from __future__ import annotations

import json
import zlib
from collections import defaultdict
from pathlib import Path

import pytest

_DESELECTED = pytest.StashKey[bool]()  # set when this part dropped another part's tests
TIMES = Path(__file__).resolve().parent / "shard_times.json"  # checked in only when the hash split is uneven


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--shard", default="1/1", help="run part K of N of the test files, as K/N (#2088)")
    parser.addoption("--shard-times", default="", help="write each test file's seconds to this JSON file (#2140)")


def parse_shard(text: str) -> tuple[int, int]:
    """'2/3' -> (2, 3). Raises pytest.UsageError for anything else, so a typo never silently runs nothing."""
    try:
        k, n = (int(x) for x in text.split("/"))
    except ValueError:
        raise pytest.UsageError(f"--shard must look like 2/3, not {text!r}") from None
    if not 1 <= k <= n:
        raise pytest.UsageError(f"--shard {text}: the part must be from 1 to {n}")
    return k, n


def shard_of(path: str, n: int) -> int:
    """The part (1..n) a test file belongs to: a stable hash of its path with / separators."""
    return zlib.crc32(path.replace("\\", "/").encode("utf-8")) % n + 1


def balanced(times: dict[str, float], n: int) -> dict[str, int]:
    """File -> part (1..n): longest first, each onto the part with the least time so far (the lower part on a tie)."""
    totals, out = [0.0] * n, {}
    for path, seconds in sorted(times.items(), key=lambda kv: (-kv[1], kv[0])):
        k = min(range(n), key=lambda i: (totals[i], i))
        totals[k] += seconds
        out[path] = k + 1
    return out


def read_times(path: Path = TIMES) -> dict[str, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {}
    return {str(k): float(v) for k, v in files.items() if isinstance(v, (int, float))}


def part_of(path: str, n: int, plan: dict[str, int]) -> int:
    path = path.replace("\\", "/")
    return plan.get(path) or shard_of(path, n)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    k, n = parse_shard(config.getoption("--shard"))
    if n == 1:
        return
    root = config.rootpath
    plan = balanced(read_times(), n)
    keep, drop = [], []
    for item in items:
        try:
            rel = item.path.relative_to(root).as_posix()
        except ValueError:
            rel = item.path.as_posix()
        (keep if part_of(rel, n, plan) == k else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        config.stash[_DESELECTED] = True
    items[:] = keep


_seconds: dict[str, float] = defaultdict(float)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    _seconds[report.nodeid.split("::", 1)[0].replace("\\", "/")] += report.duration  # setup, call, teardown


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A part that got no test files (say `--shard 7/40`) ends green, not with pytest's "no tests ran" (5).

    Only when the shard itself left the part empty: if collection found nothing at all (a wrong `testpaths`, a moved
    tests folder), the run stays red as before, so CI never turns green with zero tests in every part.
    With `--shard-times out.json`, this part's measured seconds per file are written there (#2140)."""
    if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and session.config.stash.get(_DESELECTED, False):
        session.exitstatus = pytest.ExitCode.OK
    out = session.config.getoption("--shard-times")
    if out and _seconds:
        files = {path: round(sec, 3) for path, sec in sorted(_seconds.items())}
        Path(out).write_text(json.dumps({"shard": session.config.getoption("--shard"), "files": files}, indent=1),
                             encoding="utf-8")


def pytest_terminal_summary(terminalreporter, config: pytest.Config) -> None:
    """One line with this part's measured time, so both CI jobs' logs show how even the split is (#2140)."""
    if _seconds and config.getoption("--shard") != "1/1":
        terminalreporter.write_line(f"shard {config.getoption('--shard')}: {sum(_seconds.values()):.0f} s of tests "
                                    f"in {len(_seconds)} files")
