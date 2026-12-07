"""The office board's calls to the gh CLI: GraphQL and plain JSON (moved out of scripts/office_board.py, #1773).

scripts/office_board.py re-exports the names here, so `from scripts.office_board import ...` keeps working.
"""

from __future__ import annotations

import json
import subprocess
import sys


class GraphQLError(RuntimeError):
    """A GraphQL call failed; the message holds GitHub's error text."""


def graphql(query: str, **variables) -> dict:
    args = ["gh", "api", "graphql", "-f", f"query={query}"]
    for key, value in variables.items():
        args += ["-F" if isinstance(value, int) else "-f", f"{key}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode != 0:
        # gh prints GitHub's error body on stdout or stderr; keep both so the log says what went wrong.
        raise GraphQLError(" ".join(part.strip() for part in (result.stdout, result.stderr) if part.strip()))
    data = json.loads(result.stdout)
    if not data.get("data"):
        raise GraphQLError(json.dumps(data.get("errors") or data))
    if data.get("errors"):  # partial data: use it, but say what GitHub left out
        print(f"GraphQL warning: {json.dumps(data['errors'])}", file=sys.stderr)
    return data["data"]


def gh_json(*args: str):
    return json.loads(subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout or "null")
