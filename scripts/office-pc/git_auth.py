"""The bot's Gitea header for git, through the child's environment, never its command line (#1572).

`git -c http.extraHeader=<auth>` put the token in Task Manager's command-line column, `ps` and TimeoutExpired text.
GIT_CONFIG_COUNT / GIT_CONFIG_KEY_<n> / GIT_CONFIG_VALUE_<n> (git 2.31 or newer) carry the same setting out of sight.
"""
from __future__ import annotations

import os
from collections.abc import Mapping


def env(auth: str, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """A copy of `base` (default os.environ) carrying http.extraHeader=<auth>; entries already in it are kept."""
    out = dict(os.environ if base is None else base)
    if not auth:
        return out
    try:
        n = max(int(out.get("GIT_CONFIG_COUNT") or 0), 0)
    except ValueError:
        n = 0  # git itself refuses a bad count, so start the list again rather than pass it on
    out[f"GIT_CONFIG_KEY_{n}"] = "http.extraHeader"
    out[f"GIT_CONFIG_VALUE_{n}"] = auth
    out["GIT_CONFIG_COUNT"] = str(n + 1)
    return out
