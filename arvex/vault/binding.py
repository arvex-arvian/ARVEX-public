"""Checking what a user types for a name and a binding target."""

from __future__ import annotations

import re
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from .types import Binding, VaultError

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def clean_name(raw: str) -> str:
    name = raw.strip().lower()
    if not NAME_RE.match(name):
        raise VaultError("Names use letters, digits, '.', '_' and '-' only (up to 64), e.g. work-jira.")
    return name


def parse_binding(raw: str) -> Binding:
    """One app (full path to an .exe) or one site origin (scheme, host and optional port, no path)."""
    text = raw.strip().strip('"')
    if text.lower().startswith(("http://", "https://")):
        try:
            parts = urlsplit(text)
            port = parts.port
        except ValueError as exc:
            raise VaultError("That is not a valid site address.") from exc
        if not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
            raise VaultError("Give the exact site origin only, like https://jira.example.com (no path).")
        netloc = parts.hostname + (f":{port}" if port else "")
        return Binding("site", f"{parts.scheme.lower()}://{netloc}")
    path = PureWindowsPath(text)
    if not path.is_absolute() or path.suffix.lower() != ".exe":
        raise VaultError("Give the full path to the app's .exe (like C:\\Program Files\\App\\app.exe) "
                         "or a site origin like https://jira.example.com.")
    return Binding("app", str(path))
