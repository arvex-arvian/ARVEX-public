"""Who the office's own comments, tickets, PRs and runs come from, in one place (#123).

On GitHub the workflow token acts as `github-actions[bot]` (gh calls the same bot `github-actions`
in `--json author` and `app/github-actions` in `--author`). On our own Gitea server it acts as
Gitea's Actions user `gitea-actions`, and the office robot account is `arvex-bot`. The Gitea names
count only on a self-hosted server: on github.com anyone could register them.

Scripts import this (`sys.path` next to this file, as office_manager.py does). Workflows read the
same list from the OFFICE_BOTS variable that scripts/gitea/use-gh.sh sets on Gitea; their jq
filters fall back to `github-actions[bot]` when it is unset, so GitHub runs are unchanged.

    python scripts/office_bots.py                 # the comment authors, comma-separated (OFFICE_BOTS)
    python scripts/office_bots.py --is-bot LOGIN  # exit 0 when LOGIN is the office
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping

GITHUB = "https://github.com"
GITHUB_BOT = "github-actions[bot]"
# The same GitHub bot, as gh names it in `--json author` and `--author`.
GITHUB_ALIASES = frozenset({"github-actions", "app/github-actions"})
GITEA_BOTS = frozenset({"arvex-bot", "gitea-actions"})


def self_hosted(env: Mapping[str, str] | None = None) -> bool:
    """True on a server that is not github.com (Gitea Actions sets GITHUB_SERVER_URL to its own address).

    When GITHUB_SERVER_URL is unset or empty (a script started by hand on the PC), GITEA_URL or
    ARVEX_GITEA_URL being non-empty means our own Gitea server; with neither it is GitHub. An explicit
    GITHUB_SERVER_URL always wins, so GITHUB_SERVER_URL=https://github.com stays GitHub even with GITEA_URL set.
    """
    env = env if env is not None else os.environ
    url = env.get("GITHUB_SERVER_URL", "").strip()
    if not url:
        return any(env.get(name, "").strip() for name in ("GITEA_URL", "ARVEX_GITEA_URL"))
    return url.rstrip("/").lower() != GITHUB


def commenters(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """The logins the office's comments carry in the REST API (`.user.login`). Approvals are read only
    from these, so on GitHub it stays the one bot."""
    return frozenset({GITHUB_BOT}) | (GITEA_BOTS if self_hosted(env) else frozenset())


def logins(env: Mapping[str, str] | None = None) -> frozenset[str]:
    """Every name the office goes by, for authors of tickets and PRs as well as comments."""
    return commenters(env) | GITHUB_ALIASES


def owner(repo: str, env: Mapping[str, str] | None = None) -> str:
    """The owner as a person (Dilshan). On Gitea the repo belongs to an org (arvex/ARVEX) while Dilshan signs in
    as himself, so the workflows pass OFFICE_OWNER (the repo variable, else the repository owner)."""
    named = (env if env is not None else os.environ).get("OFFICE_OWNER", "").strip()
    return named or repo.split("/")[0]


def ops_issue_number(gh, repo: str, label: str = "office-ops") -> int:
    """The open Office ops issue, or 0 when there is none. `gh` runs the gh CLI and returns its output.
    Never creates the issue or the label (the COO owns them); a missing label gives 0, so no
    ordinary ticket is ever mistaken for it."""
    found = json.loads(gh("issue", "list", "-R", repo, "--state", "open", "--label", label, "--limit", "1",
                          "--json", "number") or "[]")
    return found[0]["number"] if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--is-bot", metavar="LOGIN", help="exit 0 if LOGIN is the office, 1 if not")
    args = parser.parse_args(argv)
    if args.is_bot is not None:
        return 0 if args.is_bot in logins() else 1
    print(",".join(sorted(commenters())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
