"""ARVEX_TOOLS_ENABLED and permissions.toml, read for the tool policy (split from `policy.py`, #1764).

Re-exported from `arvex.tools.policy`, so `policy.<name>` keeps working.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from .base import Tier

log = logging.getLogger("arvex.tools.policy")  # one logger name for the policy, as before the split


def parse_enabled(raw: str | None) -> frozenset[str] | None:
    """ARVEX_TOOLS_ENABLED: unset = every tool (None), a comma list = only those, empty = none."""
    if raw is None:
        return None
    return frozenset(n.strip() for n in raw.split(",") if n.strip())


def load_overrides(path: Path | None, known: Iterable[str]) -> dict[str, Tier]:
    """Read permissions.toml (`[tools]` name = "tier"). Problems are logged and skipped."""
    if path is None:
        return {}
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        log.warning("Could not read %s (%s); using the built-in tiers.", path.name, type(exc).__name__)
        return {}
    section = data.get("tools", {})
    if not isinstance(section, dict):
        log.warning("%s: [tools] must be a table; using the built-in tiers.", path.name)
        return {}
    names = set(known)
    overrides: dict[str, Tier] = {}
    for name, value in section.items():
        if name not in names:
            log.warning("%s: unknown tool %r ignored.", path.name, name)
            continue
        try:
            if not isinstance(value, str):
                raise ValueError(value)
            overrides[name] = Tier(value.strip().lower())
        except ValueError:
            log.warning("%s: unknown tier for tool %s ignored.", path.name, name)
    return overrides
