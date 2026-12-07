"""The own-voice licence scan's packages that ship no wheel (#2050).

`requirements-own-voice.txt` isn't locked, so the audit resolves it with pip, from wheels only, so that no package's
build code runs in the scan job. `eng_to_ipa` and `jieba` ship source only, so that resolve failed and the scan
ended with "error" on every run. Now `split` asks PyPI's JSON API (read only, nothing downloaded or built) which pins
have no wheel, writes the rest for pip, and keeps the source-only pins' licence fields from PyPI; `merge` adds them to
pip's report as if pip had listed them. A pin PyPI can't answer for stays with pip, as before, so it can still fail
loudly. A source-only pin's own dependencies are not followed (none of today's have any).
"""

from __future__ import annotations

import json
import re
import urllib.request
from collections.abc import Callable
from pathlib import Path

PIN = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([A-Za-z0-9._+!-]+)\s*(?:[;#].*)?$")
PYPI = "https://pypi.org/pypi/{name}/{version}/json"
TIMEOUT = 20

Fetch = Callable[[str, str], dict]


def pypi(name: str, version: str) -> dict:
    with urllib.request.urlopen(PYPI.format(name=name, version=version), timeout=TIMEOUT) as r:  # noqa: S310 - fixed https host
        return json.load(r)


def split(text: str, fetch: Fetch = pypi) -> tuple[str, list[dict]]:
    """(the requirement lines for pip, pip-report "install" entries for the source-only pins)."""
    keep, sdists = [], []
    for line in text.splitlines():
        m = PIN.match(line)
        if not m:
            keep.append(line)
            continue
        try:
            data = fetch(m.group(1), m.group(2))
            info, files = data.get("info") or {}, data.get("urls") or []
        except Exception:  # noqa: BLE001 - unknown: pip decides, as before
            keep.append(line)
            continue
        if any(f.get("packagetype") == "bdist_wheel" for f in files) or not files:
            keep.append(line)
            continue
        sdists.append({"metadata": {
            "name": info.get("name") or m.group(1), "version": info.get("version") or m.group(2),
            "license": info.get("license") or "", "license_expression": info.get("license_expression") or "",
            "classifier": [c for c in info.get("classifiers") or [] if c.startswith("License ::")]}})
    return "\n".join(keep) + "\n", sdists


def merge(report: Path, sdists: Path, out: Path) -> None:
    """pip's --report with the source-only pins added to its "install" list."""
    data = json.loads(report.read_text(encoding="utf-8"))
    data.setdefault("install", []).extend(json.loads(sdists.read_text(encoding="utf-8")))
    out.write_text(json.dumps(data), encoding="utf-8")
