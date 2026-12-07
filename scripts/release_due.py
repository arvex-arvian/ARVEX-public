"""Decide whether main needs a release, and which version it gets.

Run by .github/workflows/office-release.yml every 15 minutes. One release a week (Dilshan, 1 Dec, #2298, which
replaces the 6 Nov rule of #1402 that released when a `release-feature` ticket closed). A release is due when all hold:

- it is Monday 10:00 or later in Melbourne (local time, so daylight saving is handled);
- no v* tag was cut earlier in the same Melbourne week (Monday to Sunday);
- main has at least one commit since the last tag;
- the newest finished nightly full test run (ci.yml on its schedule, #2290) passed after the last tag, on the commit
  being released or an ancestor of it that the last tag does not already hold. A red, missing or older nightly holds
  the release until the next clean one, that same week; a week whose Sunday ends first has no release.

One-time bootstrap: while the last tag is before 0.0.15, the first clean nightly with new commits cuts 0.0.15 on any
day, even in a week that already had a release. After that the weekly rule applies. No AI involved.

    git diff --name-only v0.0.4 HEAD | python scripts/release_due.py --version 0.0.4

Prints the next patch version (for example 0.0.5), or nothing. The changed paths on stdin are read and
no longer decide anything. When git, GitHub or the nightly can't be read it prints nothing and says why on stderr.
The health alarms (scripts/office_health.py, the office self-check) time "overdue" from due_at.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

MELBOURNE = ZoneInfo("Australia/Melbourne")
RELEASE_DAY, RELEASE_TIME = 0, time(10, 0)  # Monday 10am, after the weekly usage reset
BOOTSTRAP = (0, 0, 15)  # cut at the first clean nightly, without waiting for Monday (#2298)
NIGHTLY_WORKFLOW, NIGHTLY_EVENT = "ci.yml", "schedule"  # the full suite runs on ci.yml's schedule (#2290, #2372)
NIGHTLY_RUNS = 20  # the newest runs read: two scheduled runs a day (#2372), so 10 days, and the newest finished one
READ_TIMEOUT = 60  # seconds for each git or gh call
_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_time(value: object) -> datetime | None:
    """An ISO time with its zone (Z or +hh:mm), or None for anything else."""
    if not isinstance(value, str) or not value:
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def _version(version: str) -> tuple[int, int, int]:
    match = _VERSION.match(version.strip())
    if not match:
        raise ValueError(f"not a version like 0.0.4: {version!r}")
    major, minor, patch = (int(g) for g in match.groups())
    return major, minor, patch


def next_patch(version: str) -> str:
    """0.0.4 -> 0.0.5."""
    if version.strip().startswith("v"):
        raise ValueError(f"not a version like 0.0.4: {version!r}")
    major, minor, patch = _version(version)
    return f"{major}.{minor}.{patch + 1}"


def newest_nightly(runs: list[dict]) -> dict | None:
    """The newest finished nightly run, from gh's fields (status, conclusion, event, headSha, updatedAt) or Gitea's
    (head_sha, updated_at). Runs come newest first. A cancelled run tested nothing, so it is passed over."""
    for run in runs:
        if (isinstance(run, dict) and run.get("event") == NIGHTLY_EVENT and run.get("status") == "completed"
                and run.get("conclusion") != "cancelled"):
            return run
    return None


def _week_start(when: datetime) -> date:
    local = when.astimezone(MELBOURNE).date()
    return local - timedelta(days=local.weekday())


def due_at(now: datetime, version: str, released: datetime, ahead: int, runs: list[dict],
           in_line: Callable[[str], bool] = lambda sha: True) -> datetime | None:
    """When a release became due under the weekly rule, or None when none is due now. version: the last tag
    (0.0.14 or v0.0.14); released: when it was cut; ahead: main's commits since it; runs: the nightly runs, newest
    first; in_line(sha): whether that commit is the one being released or an ancestor of it, and newer than the last
    tag. Pure, for tests."""
    nightly = newest_nightly(runs)
    if ahead <= 0 or nightly is None or nightly.get("conclusion") != "success":
        return None
    sha = str(nightly.get("headSha") or nightly.get("head_sha") or "")
    finished = parse_time(nightly.get("updatedAt") or nightly.get("updated_at"))
    if not sha or finished is None or finished <= released or not in_line(sha):
        return None  # a nightly from before the last tag tested none of the commits since
    if _version(version) < BOOTSTRAP:
        return finished
    week = _week_start(now)
    opens = datetime.combine(week + timedelta(days=RELEASE_DAY), RELEASE_TIME, MELBOURNE)
    if now < opens or _week_start(released) >= week:
        return None  # before Monday 10am, or this week already had its release
    return max(opens, finished)


def _run(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", check=True,
                          timeout=READ_TIMEOUT).stdout


def tag_time(tag: str) -> datetime:
    """When the tag's commit was made, from the local clone."""
    found = parse_time(_run("git", "log", "-1", "--format=%cI", tag, "--").strip())
    if found is None:
        raise ValueError(f"no commit time for {tag}")
    return found


def commits_since(tag: str) -> int:
    """main's commits since the tag, from the local clone."""
    return int(_run("git", "rev-list", "--count", f"{tag}..HEAD").strip())


def is_ancestor(sha: str, of: str = "HEAD") -> bool:
    """True when sha is `of` or an ancestor of it. git says no with exit code 1; anything else is an error."""
    if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
        return False
    try:
        _run("git", "merge-base", "--is-ancestor", sha, of)
    except subprocess.CalledProcessError as err:
        if err.returncode == 1:
            return False
        raise
    return True


def nightly_runs(repo: str) -> list[dict]:
    """The newest nightly runs, as gh lists them."""
    found = json.loads(_run("gh", "run", "list", "--repo", repo, "--workflow", NIGHTLY_WORKFLOW, "--event",
                            NIGHTLY_EVENT, "--limit", str(NIGHTLY_RUNS), "--json",
                            "status,conclusion,event,headSha,updatedAt") or "[]")
    if not isinstance(found, list) or not all(isinstance(r, dict) for r in found):
        raise ValueError("gh run list did not return a list of runs")
    return found


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", required=True, help="the version on main, already tagged")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name")
    args = parser.parse_args(argv)
    sys.stdin.read()  # the changed paths: read so the pipe's writer never sees a closed pipe
    following = next_patch(args.version)
    tag = f"v{args.version}"
    now = now or datetime.now(MELBOURNE)
    try:
        if not args.repo:
            raise ValueError("no --repo and no GITHUB_REPOSITORY")
        ahead = commits_since(tag)
        runs = nightly_runs(args.repo) if ahead else []
        # A nightly on a commit the tag already holds tested none of the commits since, even if it finished later.
        due = due_at(now, args.version, tag_time(tag), ahead, runs,
                     lambda sha: is_ancestor(sha) and not is_ancestor(sha, tag))
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        raw = getattr(err, "stderr", None)  # gh's own reason; a timeout may carry bytes, which are left out
        said = raw.strip().splitlines() if isinstance(raw, str) else []
        print(f"Could not check whether the weekly release is due ({type(err).__name__}: {err}"
              f"{' ' + said[-1] if said else ''}); no release this time.", file=sys.stderr)
        return 0
    if due is not None:
        print(following)
    elif not ahead:
        print(f"Nothing merged since {tag}; no release this week.", file=sys.stderr)
    else:
        nightly = newest_nightly(runs)
        print(f"No release due: one a week, Monday after 10am Melbourne, on a clean nightly run (newest nightly: "
              f"{nightly.get('conclusion') if nightly else 'none'}).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
