"""Turn GitHub's open security alerts into office tickets, so nobody has to spot them on the Security tab.

Reads the open code-scanning alerts (CodeQL) on main and, when a token that may read them is given,
the open secret-scanning alerts. Each alert without a ticket gets one "Bug: Security alert: ..."
ticket, labelled bug + security, owned by the security reviewer. The alert number in the title keeps
it to one ticket per alert, even after the ticket is closed. A plain script, no AI, so it costs nothing.

    python scripts/security_alerts.py            # file the missing tickets
    python scripts/security_alerts.py --dry-run  # only print what it would file

A secret's value is never printed: only its type and a link to the alert.
At most MAX_PER_RUN tickets are filed per run, worst first; the rest wait for the next hourly run.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import office_bots  # noqa: E402  (who the office and its owner are, on GitHub and on Gitea)

MAX_PER_RUN = 5  # a new query pack can raise dozens at once; the bug slots take a few at a time
SEVERITY_ORDER = ("critical", "high", "medium", "low", "warning", "note", "error")


def gh(*args: str, token: str | None = None) -> str:
    env = {**os.environ, "GH_TOKEN": token} if token else None
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, env=env).stdout


def gh_list(path: str, token: str | None = None) -> list[dict]:
    """Every item of a paginated list endpoint (gh --paginate prints one JSON array per page)."""
    out = gh("api", "--paginate", path, "--jq", ".[]", token=token)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def code_key(alert: dict) -> str:
    return f"code scanning #{alert['number']}"


def secret_key(alert: dict) -> str:
    return f"secret scanning #{alert['number']}"


def code_ticket(alert: dict, repo: str) -> tuple[str, str]:
    """The title and body of the ticket for one code-scanning alert."""
    rule = alert.get("rule") or {}
    where = (alert.get("most_recent_instance") or {}).get("location") or {}
    message = ((alert.get("most_recent_instance") or {}).get("message") or {}).get("text", "")
    severity = rule.get("security_severity_level") or rule.get("severity") or "unknown"
    name = rule.get("description") or rule.get("id") or "code scanning alert"
    place = f"{where.get('path', '?')}:{where.get('start_line', '?')}"
    title = f"Bug: Security alert: {name} in {place} ({code_key(alert)})"
    body = "\n".join([
        f"GitHub's code scanning ({(alert.get('tool') or {}).get('name', 'CodeQL')}) found this on main.",
        "",
        f"- **Severity:** {severity}",
        f"- **Rule:** `{rule.get('id', '?')}`",
        f"- **Where:** `{place}`",
        f"- **What it says:** {message}",
        f"- **Alert:** {alert.get('html_url', f'https://github.com/{repo}/security/code-scanning')}",
        "",
        "**Owner:** security-reviewer. Fix the code (don't dismiss the alert unless it is a real false",
        "positive, and then say why on the alert). The alert closes on its own once the fix is on main.",
        "",
        "**ETA:** 1 day. Filed by `scripts/security_alerts.py`.",
    ])
    return title, body


def secret_ticket(alert: dict, repo: str) -> tuple[str, str]:
    """The title and body of the ticket for one secret-scanning alert. Never includes the secret."""
    kind = alert.get("secret_type_display_name") or alert.get("secret_type") or "secret"
    title = f"Bug: Security alert: leaked {kind} ({secret_key(alert)})"
    body = "\n".join([
        f"GitHub's secret scanning found a {kind} in the repository.",
        "",
        f"- **Push protection bypassed:** {bool(alert.get('push_protection_bypassed'))}",
        f"- **Alert:** {alert.get('html_url', f'https://github.com/{repo}/security/secret-scanning')}",
        "",
        "**Owner:** Dilshan, then the security-reviewer. First: Dilshan rotates (replaces) the key at the service",
        "that issued it, since anything pushed to a public repo must be treated as seen. Then remove it from the",
        "code, and close the alert as revoked.",
        "",
        "**ETA:** today. Filed by `scripts/security_alerts.py`. The secret's value is never copied here.",
    ])
    return title, body


def missing(tickets: list[tuple[str, str, str]], titles: list[str]) -> list[tuple[str, str, str]]:
    """The (key, title, body) tickets whose alert key appears in no existing issue title."""
    return [t for t in tickets if not any(f"({t[0]})" in title for title in titles)]


def by_severity(alerts: list[dict]) -> list[dict]:
    def rank(a: dict) -> int:
        rule = a.get("rule") or {}
        level = rule.get("security_severity_level") or rule.get("severity") or ""
        return SEVERITY_ORDER.index(level) if level in SEVERITY_ORDER else len(SEVERITY_ORDER)
    return sorted(alerts, key=rank)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print the tickets instead of filing them")
    args = parser.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]

    tickets: list[tuple[str, str, str]] = []
    try:
        code = gh_list(f"repos/{repo}/code-scanning/alerts?state=open&ref=refs/heads/main&per_page=100")
        tickets += [(code_key(a), *code_ticket(a, repo)) for a in by_severity(code)]
        print(f"Code scanning: {len(code)} open alerts on main.")
    except subprocess.CalledProcessError as err:
        print(f"Could not read the code-scanning alerts: {err.stderr.strip()}")
    # The workflow token can't read secret-scanning alerts; a token with that one read permission can.
    secret_token = os.environ.get("SECURITY_ALERTS_TOKEN", "")
    if secret_token:
        try:
            secrets = gh_list(f"repos/{repo}/secret-scanning/alerts?state=open&per_page=100", token=secret_token)
            tickets = [(secret_key(a), *secret_ticket(a, repo)) for a in secrets] + tickets  # leaks first
            print(f"Secret scanning: {len(secrets)} open alerts.")
        except subprocess.CalledProcessError as err:
            print(f"Could not read the secret-scanning alerts: {err.stderr.strip()}")
    else:
        print("Secret scanning: not read (no SECURITY_ALERTS_TOKEN). The weekly Gitleaks scan still runs.")

    # Only tickets from the office's bot or the owner count: on a public repo anyone can open an issue,
    # and a look-alike title must not stop the real ticket being filed.
    owner = office_bots.owner(repo)
    titles = [i["title"] for author in ("app/github-actions", owner) for i in json.loads(gh(
        "issue", "list", "--repo", repo, "--state", "all", "--search", 'in:title "Security alert"',
        "--author", author, "--limit", "500", "--json", "title"))]
    new = missing(tickets, titles)
    print(f"{len(new)} alerts have no ticket yet; filing {min(len(new), MAX_PER_RUN)} this run.")
    new = new[:MAX_PER_RUN]
    if not args.dry_run and new:
        gh("label", "create", "security", "--repo", repo, "--color", "b60205", "--force",
           "--description", "A GitHub security alert: the security reviewer owns it")
    for key, title, body in new:
        print(f"- {title}")
        # A leaked secret needs Dilshan to rotate it, so no bug slot picks it up and closes it first.
        labels = ["security"] if key.startswith("secret") else ["bug", "security"]
        if not args.dry_run:
            gh("issue", "create", "--repo", repo, "--title", title, "--body", body,
               *(arg for label in labels for arg in ("--label", label)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
