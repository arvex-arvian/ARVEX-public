"""Security audit (#1131): read the free scans' JSON reports and apply the must-fix rule.

Used by scripts/security_audit.py, which re-exports these names. Stdlib only: it runs in the workflow's filing job,
which installs nothing. A secret's value is never read: of a Gitleaks finding only the rule, file, line and short
commit are kept.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# GPL or AGPL, never LGPL ("GNU Lesser General Public" and "(LGPL)" don't match).
_GPL = re.compile(r"(?<!L)GPL|GNU (Affero )?General Public", re.I)


@dataclass
class ScanResult:
    scan: str
    status: str  # "pass", "findings" or "error"
    count: int = 0
    must_fix: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)


@dataclass
class Licence:
    name: str
    version: str
    licence: str  # "" when the package names none


# (file in audit/, name in the ticket). Every one is expected: a missing or unreadable file is an error, not a pass.
GITLEAKS = ("gitleaks.json", "Gitleaks (all branches, values redacted)")
PIP_AUDITS = (("pip-audit-requirements.lock.json", "pip-audit requirements.lock"),
              ("pip-audit-requirements-dev.lock.json", "pip-audit requirements-dev.lock"),
              ("pip-audit-requirements-own-voice.txt.json", "pip-audit requirements-own-voice.txt"))
BANDIT = ("bandit.json", "Bandit (arvex, scripts)")
# (file, name, runtime): a GPL licence is a must-fix only in what runs on Dilshan's PC, not in the dev tools.
LICENCES = (("licences-requirements.lock.json", "Licences requirements.lock", True),
            ("licences-requirements-own-voice.txt.json", "Licences requirements-own-voice.txt", True),
            ("licences-requirements-dev.lock.json", "Licences requirements-dev.lock (for information)", False))


def _load(path: Path) -> object:
    """The JSON in `path`. Raises OSError or ValueError when the scan left no readable report."""
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError("empty report")
    return json.loads(text)


def _error(scan: str, path: Path, err: Exception) -> ScanResult:
    why = "no report" if isinstance(err, FileNotFoundError) else type(err).__name__
    return ScanResult(scan, "error", lines=[f"The scan did not finish ({why} in {path.name}). Re-run it by hand."])


def _result(scan: str, lines: list[str], must: list[str]) -> ScanResult:
    return ScanResult(scan, "findings" if lines else "pass", len(lines), must, lines)


def _clean(text: object, limit: int = 160) -> str:
    """One line of scan text for a code block: no backticks (they could close the block), no newlines."""
    return re.sub(r"\s+", " ", str(text)).replace("`", "'")[:limit]


def gitleaks(path: Path) -> ScanResult:
    scan = GITLEAKS[1]
    try:
        findings = _load(path)
        if not isinstance(findings, list):
            raise ValueError("not a list")
    except (OSError, ValueError) as err:
        return _error(scan, path, err)
    # Only these fields: Secret, Match and Line are dropped even though they are redacted, and so are the
    # commit's author, email and message.
    lines = [f"{_clean(f.get('RuleID', '?'))} in {_clean(f.get('File', '?'))}:{_clean(f.get('StartLine', '?'))}"
             f" (commit {_clean(f.get('Commit', ''))[:8]})" for f in findings if isinstance(f, dict)]
    return _result(scan, lines, [f"Gitleaks: {line}" for line in lines])


def pip_audit(path: Path, scan: str) -> ScanResult:
    try:
        data = _load(path)
        deps = data.get("dependencies") if isinstance(data, dict) else data
        if not isinstance(deps, list):
            raise ValueError("no dependencies")
    except (OSError, ValueError) as err:
        return _error(scan, path, err)
    lines, must = [], []
    for dep in (d for d in deps if isinstance(d, dict)):
        for vuln in (v for v in dep.get("vulns") or [] if isinstance(v, dict)):
            fixes = [str(v) for v in vuln.get("fix_versions") or []]
            line = (f"{_clean(dep.get('name', '?'))} {_clean(dep.get('version', '?'))}: {_clean(vuln.get('id', '?'))}"
                    f", fix: {_clean(', '.join(fixes)) if fixes else 'none yet'}")
            lines.append(line)
            if fixes:
                must.append(f"{scan}: {line}")
    return _result(scan, lines, must)


def bandit(path: Path) -> ScanResult:
    scan = BANDIT[1]
    try:
        data = _load(path)
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise ValueError("no results")
    except (OSError, ValueError) as err:
        return _error(scan, path, err)
    lines, must = [], []
    for r in (item for item in results if isinstance(item, dict)):
        severity = _clean(r.get("issue_severity", "?")).upper()
        line = (f"{severity} {_clean(r.get('test_id', '?'))} {_clean(r.get('filename', '?'))}:"
                f"{_clean(r.get('line_number', '?'))} {_clean(r.get('issue_text', ''))}")
        lines.append(line)
        if severity == "HIGH":
            must.append(f"Bandit: {line}")
    result = _result(scan, lines, must)
    # A file Bandit could not parse was not scanned at all: list it rather than let it read as a pass.
    result.lines += [f"{_clean(e.get('filename', '?'))}: not scanned ({_clean(e.get('reason', '?'), 80)}), "
                     "check by hand" for e in data.get("errors") or [] if isinstance(e, dict)]
    return result


def licences(report_json: Path) -> list[Licence]:
    """Each package's licence from a `pip install --dry-run --report` file: the licence expression, else the
    licence classifiers, else the first line of the licence field. Raises OSError or ValueError."""
    data = _load(report_json)
    found = []
    for item in data.get("install", []) if isinstance(data, dict) else []:
        meta = item.get("metadata") if isinstance(item, dict) else None
        meta = meta if isinstance(meta, dict) else {}  # an odd entry is listed to check by hand, never a crash
        classifiers = [c.split(" :: ")[-1] for c in meta.get("classifier") or [] if c.startswith("License ::")]
        text = (meta.get("license_expression") or "; ".join(classifiers)
                or (meta.get("license") or "").strip().split("\n")[0])
        found.append(Licence(str(meta.get("name", "?")), str(meta.get("version", "?")), _clean(text, 80)))
    if not found:
        raise ValueError("no packages")
    return found


def licence_check(path: Path, scan: str, runtime: bool) -> ScanResult:
    try:
        found = licences(path)
    except (OSError, ValueError) as err:
        return _error(scan, path, err)
    gpl = [f"{_clean(p.name)} {_clean(p.version)}: {p.licence}" for p in found if _GPL.search(p.licence)]
    unknown = [f"{_clean(p.name)} {_clean(p.version)}: no licence named, check by hand" for p in found
               if p.licence.strip().upper() in ("", "UNKNOWN")]
    result = _result(scan, gpl, [f"{scan}: GPL licence: {line}" for line in gpl] if runtime else [])
    result.lines += unknown
    return result


def summarise(results: Path) -> list[ScanResult]:
    """One result per expected scan, in a fixed order, from the reports in the `results` folder."""
    return [gitleaks(results / GITLEAKS[0]),
            *(pip_audit(results / name, scan) for name, scan in PIP_AUDITS),
            bandit(results / BANDIT[0]),
            *(licence_check(results / name, scan, runtime) for name, scan, runtime in LICENCES)]


def must_fix(results: list[ScanResult]) -> list[str]:
    return [item for r in results for item in r.must_fix]
