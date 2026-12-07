"""Outside-activity watch: what people other than Dilshan and the office bots did on the repo.

New issues, pull requests and comments from anyone else, and new stars and forks. A plain script, so
the hourly check costs nothing; the marketing-manager (a Claude run) is only started when something new
is due for a digest. Runs from .github/workflows/office-outside-watch.yml.

    python scripts/outside_activity.py scan           # write .office/outside*.md, print found/until
    python scripts/outside_activity.py post FILE      # post FILE as the one digest comment
    python scripts/outside_activity.py unanswered     # outside comments with no reply, for the COO

How the digest stays low-volume and keeps outsiders' text as data: scripts/outside_digest.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office is, on GitHub and on Gitea)
from outside_digest import (  # noqa: E402, F401  (the digest, re-exported)
    DIGEST_HOURS,
    FIRST_LOOK_HOURS,
    MARKER,
    MAX_ITEMS,
    SPAM_WORDS,
    digest_body,
    digest_due,
    iso,
    line,
    looks_secret,
    model_input,
    optional,
    output,
    parse_time,
    plain_digest,
    spam_signs,
    state_of,
    window,
)

OPS_LABEL = "office-ops"
BOTS = office_bots.logins() | {"office-bot", "dependabot[bot]"}
TEXT_CHARS = 600  # how much of each outside comment the marketing-manager sees
OUT = Path(".office")


def is_outside(login: str, owner: str) -> bool:
    """True for a person who is not the owner or one of the office's bots."""
    return bool(login) and login.lower() != owner.lower() and login not in BOTS and not login.endswith("[bot]")


def collect(issues: list[dict], comments: list[dict], review_comments: list[dict], stars: list[dict],
            forks: list[dict], since: datetime, until: datetime, owner: str) -> list[dict]:
    """Every outside item created in [since, until), oldest first."""
    items: list[dict] = []

    def add(kind: str, who: str, when: str, url: str, title: str, text: str) -> None:
        if when and since <= parse_time(when) < until and is_outside(who, owner):
            items.append({"kind": kind, "who": who, "when": when, "url": url, "title": title,
                          "text": text[:TEXT_CHARS], "spam": spam_signs(f"{title}\n{text}")})

    for i in issues:
        kind = "pull request" if "pull_request" in i else "issue"
        add(f"new {kind}", (i.get("user") or {}).get("login", ""), i.get("created_at", ""), i.get("html_url", ""),
            i.get("title", ""), i.get("body") or "")
    for c in comments + review_comments:
        add("comment", (c.get("user") or {}).get("login", ""), c.get("created_at", ""), c.get("html_url", ""),
            "", c.get("body") or "")
    for s in stars:
        who = (s.get("user") or {}).get("login", "")
        add("star", who, s.get("starred_at", ""), f"https://github.com/{who}", "", "")
    for f in forks:
        add("fork", (f.get("owner") or {}).get("login", ""), f.get("created_at", ""), f.get("html_url", ""), "", "")
    return sorted(items, key=lambda it: it["when"])


def unanswered(issues: list[dict], comments: list[dict], owner: str, now: datetime, days: float = 7) -> list[dict]:
    """Outside issues and comments from the last `days` that nobody in the office answered after."""
    since = now - timedelta(days=days)

    def number(url: str) -> str:
        found = re.search(r"/(?:issues|pull)/(\d+)", url or "")
        return found.group(1) if found else ""

    replies: dict[str, datetime] = {}
    for c in comments:
        if not is_outside((c.get("user") or {}).get("login", ""), owner) and c.get("created_at"):
            n, t = number(c.get("html_url", "")), parse_time(c["created_at"])
            replies[n] = max(replies.get(n, t), t)
    items = collect(issues, comments, [], [], [], since, now, owner)
    return [it for it in items
            if number(it["url"]) not in replies or replies[number(it["url"])] <= parse_time(it["when"])]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, timeout=120).stdout


def gh_list(path: str, *extra: str) -> list[dict]:
    pages = json.loads(gh("api", "--paginate", "--slurp", *extra, path) or "[]")
    return [x for page in pages for x in page]


def ops_issue(repo: str) -> int:
    found = json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--label", OPS_LABEL, "--limit", "1",
                          "--json", "number") or "[]")
    return found[0]["number"] if found else 0


def last_digest(repo: str, number: int) -> str:
    if not number:
        return ""
    mine = [c for c in gh_list(f"repos/{repo}/issues/{number}/comments?per_page=100")
            if (c.get("user") or {}).get("login") in BOTS and (c.get("body") or "").startswith(MARKER)]
    return mine[-1]["body"] if mine else ""


def read_activity(repo: str, since: datetime) -> tuple[list[dict], ...]:
    s = iso(since)
    issues = gh_list(f"repos/{repo}/issues?state=all&since={s}&per_page=100")
    comments = gh_list(f"repos/{repo}/issues/comments?since={s}&per_page=100")
    review = optional("review comments", lambda: gh_list(f"repos/{repo}/pulls/comments?since={s}&per_page=100"))
    stars = optional("stars", lambda: gh_list(f"repos/{repo}/stargazers?per_page=100", "-H",
                                              "Accept: application/vnd.github.star+json"))
    forks = optional("forks", lambda: json.loads(gh("api", f"repos/{repo}/forks?sort=newest&per_page=100") or "[]"))
    return issues, comments, review, stars, forks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("scan", "post", "unanswered"))
    parser.add_argument("file", nargs="?", default="", help="post: the digest the marketing-manager wrote")
    parser.add_argument("--until", default="", help="post: the scan's end time")
    parser.add_argument("--dry-run", action="store_true", help="print, post nothing")
    args = parser.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = office_bots.owner(repo)
    now = datetime.now(timezone.utc).replace(microsecond=0)  # whole seconds, like the saved "until"
    number = ops_issue(repo)

    if args.mode == "unanswered":
        since = now - timedelta(days=7)
        s = iso(since)
        issues = gh_list(f"repos/{repo}/issues?state=all&since={s}&per_page=100")
        comments = gh_list(f"repos/{repo}/issues/comments?since={s}&per_page=100")
        left = unanswered(issues, comments, owner, now)
        print(f"{len(left)} outside issues or comments from the last 7 days have no office reply yet.")
        print("\n".join(line(it) for it in left[:MAX_ITEMS]))
        return 0

    state = state_of(last_digest(repo, number))
    if args.mode == "scan":
        if not number:  # no digest can be saved, so a Claude run would repeat every hour
            print("No open Office ops issue; nothing is scanned until the COO opens one.")
            output(found=0, until="", ops=0)
            return 0
        if not digest_due(state, now):
            print(f"The last digest went out at {state['posted']}; new items wait for the next one.")
            output(found=0, until="", ops=number)
            return 0
        since = window(state, now)
        items = collect(*read_activity(repo, since), since, now, owner)
        OUT.mkdir(exist_ok=True)
        (OUT / "outside.md").write_text(model_input(items), encoding="utf-8")
        (OUT / "outside-plain.md").write_text(plain_digest(items), encoding="utf-8")
        print(f"{len(items)} new outside items since {iso(since)}.")
        output(found=len(items), until=iso(now), ops=number)
        return 0

    # post: the marketing-manager's digest, or the plain one when it wrote nothing.
    if not args.until:
        print("post needs --until from the scan.")
        return 1
    text = Path(args.file).read_text(encoding="utf-8").strip() if args.file and Path(args.file).is_file() else ""
    if text and (hits := looks_secret(text)):
        print(f"The digest held {hits} token-like string(s); posting the links-only digest instead.")
        text = ""
    if not text:
        text = (OUT / "outside-plain.md").read_text(encoding="utf-8")
    body = digest_body(text, parse_time(args.until), now)
    if args.dry_run or not number:
        print(body)
        return 0
    gh("issue", "comment", str(number), "-R", repo, "--body", body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
