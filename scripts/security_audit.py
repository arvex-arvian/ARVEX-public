"""Security audit every second day: turn the free scans' results into one "Security audit <date>" office ticket.

A plain script, no AI, so it costs nothing. Runs from .github/workflows/office-security-audit.yml:

    python scripts/security_audit.py gate               # run=true|false: is today (Melbourne) a run day?
    python scripts/security_audit.py file audit/        # file the ticket (or comment on the open one)
    python scripts/security_audit.py file audit/ --dry-run   # only print the body

The scan job writes Gitleaks, pip-audit, Bandit and pip licence reports as JSON into audit/. This script reads
them (scripts/security_audit_scans.py), applies the must-fix rule and files the ticket for the office
(scripts/security_audit_ticket.py builds its body), which writes the report and the must-fix tickets. A must-fix
also sends one ntfy push (title and link only). A secret's value is never read into the ticket.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402
import security_audit_sdists  # noqa: E402  (the own-voice pins with no wheel, #2050)  (who the office and its owner are, on GitHub and on Gitea)
import usage_watch  # noqa: E402  (the CI ntfy push)
from security_audit_scans import (  # noqa: E402, F401  (re-exported)
    BANDIT,
    GITLEAKS,
    LICENCES,
    PIP_AUDITS,
    Licence,
    ScanResult,
    bandit,
    gitleaks,
    licence_check,
    licences,
    must_fix,
    pip_audit,
    summarise,
)
from security_audit_ticket import _status_line, comment_body, results_block, ticket_body  # noqa: E402, F401

MELBOURNE = ZoneInfo("Australia/Melbourne")
# Every second day (Dilshan, 13 Nov; #1131 update of 21 Nov): the cron fires daily and the gate counts whole days
# since this Melbourne date, so the parity never slips at a month or year end or across daylight saving.
ANCHOR = date(2026, 11, 16)
TITLE = re.compile(r"^Security audit \d{4}-\d{2}-\d{2}$")
LABELS = ("feature", "office-queue")

# Dilshan's PC, for the lock's environment markers. pip checks markers against the machine it runs on even with
# --platform, so the licence step reads a copy of the lock filtered for Windows instead of the lock itself.
WINDOWS = {"implementation_name": "cpython", "implementation_version": "3.12.0", "os_name": "nt",
           "platform_machine": "AMD64", "platform_python_implementation": "CPython", "platform_release": "10",
           "platform_system": "Windows", "platform_version": "10.0.26100", "python_full_version": "3.12.0",
           "python_version": "3.12", "sys_platform": "win32"}


def melbourne_today(now: datetime | None = None) -> date:
    return (now or datetime.now(MELBOURNE)).astimezone(MELBOURNE).date()


def run_day(today_melb: date, anchor: date = ANCHOR) -> bool:
    """Whether the scheduled run on this Melbourne date audits: every second day from the anchor."""
    return (today_melb - anchor).days % 2 == 0


def windows_lock(text: str) -> str:
    """The lock's entries that install on Windows with Python 3.12, without their markers. An entry is a
    requirement line plus its indented `--hash` and `# via` lines."""
    from packaging.markers import InvalidMarker, Marker  # only in the scan job, which has pip-audit's packaging

    out, keep = [], True
    for line in text.splitlines():
        if line[:1].isspace():  # the entry's hashes and "# via" lines
            if keep:
                out.append(line)
            continue
        if line.startswith("#") or not line.strip():
            out.append(line)
            continue
        req, _, marker = line.removesuffix("\\").partition(";")
        try:
            keep = not marker.strip() or Marker(marker.strip()).evaluate(WINDOWS)
        except InvalidMarker:
            keep = True  # a marker we can't read: check the package's licence anyway, never drop it silently
        if keep:
            out.append(req.rstrip() + (" \\" if line.endswith("\\") else ""))
    return "\n".join(out) + "\n"


def gh(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, input=stdin,
                          timeout=120).stdout


def open_audit(repo: str) -> dict | None:
    """The open audit ticket filed by the office's bot or the owner, if there is one. On a public repo anyone can
    open an issue, so a look-alike title from someone else never takes the new results."""
    found = []
    for author in ("app/github-actions", office_bots.owner(repo)):
        found += json.loads(gh("issue", "list", "--repo", repo, "--state", "open", "--search",
                               'in:title "Security audit"', "--author", author, "--limit", "100",
                               "--json", "number,title,url") or "[]")
    audits = sorted((i for i in found if TITLE.match(i.get("title", ""))), key=lambda i: i["number"])
    return audits[0] if audits else None


def file_or_comment(repo: str, title: str, body: str, comment: str) -> tuple[int, str]:
    """Comment on the open audit ticket, else open a new one. Returns its number and link."""
    existing = open_audit(repo)
    if existing:
        gh("issue", "comment", str(existing["number"]), "--repo", repo, "--body-file", "-", stdin=comment)
        return existing["number"], existing["url"]
    url = gh("issue", "create", "--repo", repo, "--title", title, "--body-file", "-",
             *(arg for label in LABELS for arg in ("--label", label)), stdin=body).strip()
    return int(url.rstrip("/").rsplit("/", 1)[-1]), url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("gate", help="print run=true|false (and add it to $GITHUB_OUTPUT)")
    win = sub.add_parser("windows-lock", help="write the lock's Windows entries, without markers, for pip --report")
    win.add_argument("lock", type=Path)
    win.add_argument("out", type=Path)
    sd = sub.add_parser("sdists", help="split the own-voice pins: wheels for pip, source-only ones from PyPI")
    sd.add_argument("reqs", type=Path), sd.add_argument("wheels", type=Path), sd.add_argument("sdists", type=Path)
    mg = sub.add_parser("merge-report", help="add the source-only pins to pip's --report")
    mg.add_argument("report", type=Path), mg.add_argument("sdists", type=Path), mg.add_argument("out", type=Path)
    filing = sub.add_parser("file", help="file the audit ticket from the reports in a folder")
    filing.add_argument("results", type=Path)
    filing.add_argument("--dry-run", action="store_true", help="print the ticket, file and push nothing")
    args = parser.parse_args(argv)
    env = os.environ.get
    today = melbourne_today()

    if args.command == "gate":
        run = env("GITHUB_EVENT_NAME") != "schedule" or run_day(today)
        print(f"run={'true' if run else 'false'}")
        if not run:
            print(f"skipped: off-day ({today.isoformat()}, Melbourne)")
        if env("GITHUB_OUTPUT"):
            with open(env("GITHUB_OUTPUT", ""), "a", encoding="utf-8") as out:
                out.write(f"run={'true' if run else 'false'}\n")
        return 0
    if args.command == "windows-lock":
        args.out.write_text(windows_lock(args.lock.read_text(encoding="utf-8")), encoding="utf-8")
        return 0
    if args.command == "sdists":  # #2050
        wheels, found = security_audit_sdists.split(args.reqs.read_text(encoding="utf-8"))
        args.wheels.write_text(wheels, encoding="utf-8")
        args.sdists.write_text(json.dumps(found), encoding="utf-8")
        return 0
    if args.command == "merge-report":
        security_audit_sdists.merge(args.report, args.sdists, args.out)
        return 0

    repo = env("GITHUB_REPOSITORY", "")
    run_url = f"{env('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{env('GITHUB_RUN_ID', '')}"
    results = summarise(args.results)
    title = f"Security audit {today.isoformat()}"
    body = ticket_body(results, run_url, today, env("GITHUB_RUN_ID", ""))
    must = must_fix(results)
    for r in results:
        print(_status_line(r).removeprefix("- ").replace("**", ""))
    if args.dry_run:
        print(f"\nDry run: would file or comment on {title!r}{', and push (must-fix)' if must else ''}:\n\n{body}")
    else:
        number, url = file_or_comment(repo, title, body, comment_body(results, run_url, today))
        print(f"Results are on #{number}: {url}")
        if must:
            # Only the title and the link: no finding details, so nothing secret can reach the phone.
            sent = usage_watch.ntfy(env("NTFY_TOPIC", ""), f"{title}: MUST-FIX\n{url}", title="ARVEX security audit")
            print("Must-fix: push sent." if sent else "Must-fix: no push sent (no NTFY_TOPIC, or the push failed).")
    errors = [r.scan for r in results if r.status == "error"]
    if errors:
        print(f"These scans did not finish: {', '.join(errors)}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
