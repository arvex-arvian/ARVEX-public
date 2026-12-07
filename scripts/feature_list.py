"""Feature list: keeps the pinned "New features: live list" issue up to date for Dilshan.

Run by .github/workflows/office-ideas.yml after the product manager files ideas, and by
.github/workflows/office-manager.yml on every manager run, so the list follows tickets as they
start, merge and ship. Dilshan reads it about once a day. The issue's body is the list (edited in
place, never a comment, so there are no notifications), in three short sections: new feature
ideas, features being built, and features shipped in the last 7 days. Features only: no bugs,
docs, cleanup or office work. Only tickets Dilshan or the office filed are listed, because the
repo is public. Plain script, no AI.

    python scripts/feature_list.py            # update the pinned issue
    python scripts/feature_list.py --dry-run  # print the list only
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)

TITLE = "New features: live list"
MAX_NEW = 10
MAX_SHIPPED = 10
SHIPPED_DAYS = 7
OFFICE_AUTHORS = office_bots.logins()
# Ideas the product manager files that are not features.
# Labels catch bugs and docs; the title only catches what the ideas run files under the idea label.
_NOT_FEATURE_TITLE = re.compile(r"^idea:\s*(fix|polish|clean ?up)\b|^(bug|office|proposal|epic)\b",
                                re.IGNORECASE)
FIELDS = "number,title,labels,state,stateReason,createdAt,closedAt,author"
NOT_FEATURE_LABELS = {"bug", "documentation", "office-ops", "wontfix"}


def _labels(issue: dict) -> set[str]:
    return {label["name"] for label in issue.get("labels", [])}


def _author(issue: dict) -> str:
    author = issue.get("author") or {}
    return author.get("login", "") if isinstance(author, dict) else str(author)


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def is_feature(issue: dict, owner: str) -> bool:
    """A feature ticket Dilshan or the office filed: labeled feature or idea, and not a fix,
    polish, cleanup, docs, office or epic ticket."""
    labels = _labels(issue)
    if _author(issue) not in OFFICE_AUTHORS | {owner}:
        return False
    if not labels & {"feature", "idea"} or labels & NOT_FEATURE_LABELS or "epic" in labels:
        return False
    return not _NOT_FEATURE_TITLE.search(issue.get("title", ""))


def _line(issue: dict) -> str:
    title = re.sub(r"^(idea|feature):\s*", "", issue.get("title", ""), flags=re.IGNORECASE).strip()
    # Titles are plain text in the list: no mentions, links or formatting.
    title = re.sub(r"[`*_\[\]<>|]", "", title).replace("@", "@​")
    return f"- #{issue['number']} {title}"


def sections(issues: list[dict], owner: str, now: datetime) -> dict[str, list[dict]]:
    """New ideas (newest first), Building now, and Shipped in the last SHIPPED_DAYS days."""
    features = [i for i in issues if is_feature(i, owner)]
    building, new, shipped = [], [], []
    for issue in features:
        labels = _labels(issue)
        if issue.get("state", "").upper() == "CLOSED":
            closed = _when(issue.get("closedAt"))
            done = (issue.get("stateReason") or "").upper() == "COMPLETED"
            if done and closed and now - closed <= timedelta(days=SHIPPED_DAYS):
                shipped.append(issue)
        elif labels & {"in-progress", "in-review"}:
            building.append(issue)
        else:
            new.append(issue)
    newest = lambda i: _when(i.get("createdAt")) or now  # noqa: E731
    new.sort(key=newest, reverse=True)
    shipped.sort(key=lambda i: _when(i.get("closedAt")) or now, reverse=True)
    building.sort(key=lambda i: i["number"])
    return {"new": new[:MAX_NEW], "building": building, "shipped": shipped[:MAX_SHIPPED]}


def render(parts: dict[str, list[dict]], now: datetime) -> str:
    def block(heading: str, items: list[dict], empty: str) -> str:
        return f"### {heading}\n" + ("\n".join(_line(i) for i in items) if items else f"_{empty}_")

    return "\n\n".join([
        "Features only, kept up to date by the office (no AI). Bugs, docs and office work are not listed.",
        block("New ideas", parts["new"], "No new feature ideas yet."),
        block("Building now", parts["building"], "Nothing being built right now."),
        block(f"Shipped (last {SHIPPED_DAYS} days, newest first)", parts["shipped"], "Nothing shipped this week yet."),
        f"_Updated {now:%Y-%m-%d %H:%M} UTC._",
    ])


def _same_list(old: str, new: str) -> bool:
    """Whether only the "Updated" line differs, so an unchanged list isn't edited again."""
    strip = lambda text: re.sub(r"_Updated [^_]*_", "", text or "").strip()  # noqa: E731
    return strip(old) == strip(new)


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def _pin(repo: str, number: str) -> None:
    """Pin the list issue. Pinning an already pinned issue fails harmlessly; anything else is a warning."""
    done = subprocess.run(["gh", "issue", "pin", number, "-R", repo], check=False, capture_output=True, text=True)
    if done.returncode and "already pinned" not in (done.stderr or "").lower():
        print(f"::warning::Could not pin #{number}: {(done.stderr or '').strip()}")


def _close_duplicates(repo: str, lists: list[dict]) -> None:
    """Keep the oldest list issue and close the rest."""
    for extra in lists[1:]:
        gh("issue", "close", str(extra["number"]), "-R", repo, "--reason", "not planned",
           "--comment", f"Duplicate of #{lists[0]['number']}, the live feature list.")


def read_issues(repo: str, now: datetime) -> list[dict]:
    """Every open issue, plus the ones closed in the last SHIPPED_DAYS days. Two queries, so old open
    features never drop off the way a single newest-N query of all issues would."""
    since = (now - timedelta(days=SHIPPED_DAYS + 1)).strftime("%Y-%m-%d")
    open_ = json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--limit", "1000", "--json", FIELDS) or "[]")
    closed = json.loads(gh("issue", "list", "-R", repo, "--state", "closed", "--search", f"closed:>={since}",
                           "--limit", "300", "--json", FIELDS) or "[]")
    return open_ + closed


def list_issues(issues: list[dict], owner: str) -> list[dict]:
    """The open list issues Dilshan or the office made, oldest first."""
    found = [i for i in issues if i.get("title") == TITLE and i.get("state", "").upper() == "OPEN"
             and _author(i) in OFFICE_AUTHORS | {owner}]
    return sorted(found, key=lambda i: i["number"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the list, change nothing")
    args = parser.parse_args()
    repo = os.environ.get("GITHUB_REPOSITORY") or "arvex-arvian/ARVEX"
    owner = office_bots.owner(repo)
    now = datetime.now(timezone.utc)
    issues = read_issues(repo, now)
    body = render(sections(issues, owner, now), now)
    if args.dry_run:
        print(body)
        return 0
    pinned = list_issues(issues, owner)
    if not pinned:
        url = gh("issue", "create", "-R", repo, "--title", TITLE, "--body", body).strip()
        # The ideas run and the manager can both get here at once. Keep the oldest list, close the rest.
        lists = list_issues(json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--search",
                                          f'"{TITLE}" in:title', "--json", FIELDS) or "[]"), owner)
        _close_duplicates(repo, lists)
        number = str(lists[0]["number"]) if lists else url.rstrip("/").rsplit("/", 1)[-1]
        _pin(repo, number)
        print(f"Created {url}; the list is #{number}.")
        return 0
    # Search is indexed with a delay, so two lists made at once can both survive the check above;
    # every later run closes the extras.
    _close_duplicates(repo, pinned)
    number = str(pinned[0]["number"])
    old = json.loads(gh("issue", "view", number, "-R", repo, "--json", "body"))["body"]
    if _same_list(old, body):
        print(f"#{number} is already up to date.")
        return 0
    gh("issue", "edit", number, "-R", repo, "--body", body)
    _pin(repo, number)  # in case it was made by hand or unpinned
    print(f"Updated #{number}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
