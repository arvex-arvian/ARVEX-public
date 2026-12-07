"""Pick the approver's model: the cheaper one for ordinary PRs, the strong one for risky ones.

The approver mostly checks that the reviews are resolved, CI is green and the scope
fits; the deep review is the reviewers' job. So ordinary PRs get OFFICE_MODEL
(Sonnet by default since #1217), and PRs that touch
the office itself, PC actions, secrets, the local server or audio capture get
OFFICE_STRONG_MODEL (Opus), as do PRs the security reviewer flagged and PRs for
opus tickets (see .github/workflows/office-review.yml and .github/actions/approver-model).

This file runs from the default branch, so a PR can't downgrade its own approver.
Reads one path per line on stdin (for a rename, both paths) and prints
"strong <reason>" or "cheap <reason>". The rule fails closed: anything odd is strong.
"""

from __future__ import annotations

import argparse
import re
import sys

# The office's own workflows, roles and scripts, and anything ARVEX runs or loads on the PC.
_RISKY_DIRS = (".github/", ".claude/", "scripts/", "arvex/tools/", "arvex/vault/", "arvex/brain/",
                "arvex/startup/",  # the main loop and wake wiring moved here from arvex/main.py (#1631)
                "arvex/config/")  # settings and secrets, split out of arvex/config.py (#1710)
_RISKY_FILES = {
    # Secrets, settings and dependencies
    "arvex/config.py", ".env.example", ".gitignore", "permissions.toml.example",
    "requirements.txt", "requirements-dev.txt", "pyproject.toml", "claude.md",
    # The local server and the bridge to the face
    "arvex/server.py", "arvex/hub.py",
    # Microphone, wake word, speech to text, voiceprints
    "arvex/audio.py", "arvex/hotkey.py", "arvex/wake.py", "arvex/stt.py", "arvex/voiceid.py",
    "arvex/voiceclone.py", "arvex/voiceclone_openvoice.py",
    # The main loop and wake gating, and personal data kept on the PC
    "arvex/main.py", "arvex/assistant.py", "arvex/memory.py", "arvex/store.py",
    # Split out of main.py, console.py and winman.py (#1798, #2219): the same risk in their new files
    "arvex/main_reexports.py", "arvex/console_window.py", "arvex/winman_win32.py",
    # Things that run commands, act on the PC or send data out
    "arvex/brain.py", "arvex/jobs.py", "arvex/launcher.py", "arvex/mail.py", "arvex/console.py",
    "arvex/voices.py", "arvex/tts.py",
}
_RISKY_NAME = re.compile(r"secret|credential|token|keyring|vault|permission|\.env|\.(bat|cmd|ps1|sh)$")

# "Must fix" anywhere counts as a flag, unless its sentence only says there is none
# ("No Must fix.", "Must fix: none"). Other words in it ("... with no Origin header") still flag.
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_MUST_FIX = re.compile(r"must[ -]fix", re.IGNORECASE)
_HEADING = re.compile(r"^\W*must[ -]fix(es)?\W*$", re.IGNORECASE)
_EMPTY = re.compile(r"^\W*(none|nothing|n/a)\W*$", re.IGNORECASE)
_NONE = re.compile(
    r"^\W*(no|zero|0)\W+must[ -]fix(es)?( items| findings)?\W*$"
    r"|^\W*must[ -]fix(es)?\W*(none|nothing|no items|no findings|0|n/a)\W*$",
    re.IGNORECASE,
)


def risky_path(path: str) -> bool:
    p = path.strip().lower().replace("\\", "/")
    if any(part in ("", "..") for part in p.split("/")):
        return True
    return p.startswith(_RISKY_DIRS) or p in _RISKY_FILES or bool(_RISKY_NAME.search(p))


def security_flagged(comment: str) -> bool:
    """True when a security-reviewer comment lists a Must fix item."""
    lines = [line.strip() for line in comment.splitlines() if line.strip()]
    for i, line in enumerate(lines):
        # A bare "**Must fix**" heading counts by what comes under it ("- None.").
        if _HEADING.match(line) and i + 1 < len(lines) and _EMPTY.match(lines[i + 1]):
            continue
        if any(_MUST_FIX.search(part) and not _NONE.search(part) for part in _SENTENCE.split(line)):
            return True
    return False


def choose(paths: list[str], flagged: bool, opus: bool = False) -> tuple[str, str]:
    paths = [p for p in (p.strip() for p in paths) if p]
    if not paths:
        return "strong", "the PR's file list is empty or could not be read"
    if flagged:
        return "strong", "the security reviewer flagged a Must fix"
    if opus:
        return "strong", "the PR is for an opus ticket"
    risky = [p for p in paths if risky_path(p)]
    if risky:
        more = f" and {len(risky) - 3} more" if len(risky) > 3 else ""
        return "strong", "it touches " + ", ".join(risky[:3]) + more
    return "cheap", f"none of its {len(paths)} files are on the risky list"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security-flagged", default="false", help="true if the security reviewer set must_fix")
    parser.add_argument("--opus", default="false", help="true if the PR or its ticket has the opus label")
    parser.add_argument("--any-risky", action="store_true",
                        help="print true or false: does any path on stdin touch the risky list (empty: false)")
    parser.add_argument("--security-comment",
                        help="file holding the latest security-reviewer comment; empty counts as flagged")
    args = parser.parse_args()
    if args.any_risky:
        try:
            paths = [p for p in sys.stdin.read().splitlines() if p.strip()]
            print("true" if any(risky_path(p) for p in paths) else "false")
        except Exception:  # noqa: BLE001 - fail closed
            print("true")
        return
    try:
        flagged = args.security_flagged.strip().lower() == "true"
        if args.security_comment:
            with open(args.security_comment, encoding="utf-8") as f:
                text = f.read()
            # No security review yet (or it failed to post): don't trust the file list alone.
            flagged = flagged or not text.strip() or security_flagged(text)
        kind, reason = choose(sys.stdin.read().splitlines(), flagged, args.opus.strip().lower() == "true")
    except Exception as exc:  # noqa: BLE001 - fail closed on anything odd
        kind, reason = "strong", f"the check failed ({type(exc).__name__})"
    print(f"{kind} {reason}")


if __name__ == "__main__":
    main()
