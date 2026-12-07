"""Dilshan's standing rules (#951): a rules file in the repo, plus an optional private one, for the system prompt.

`docs/owner-rules.md` holds the rules that apply to how ARVEX behaves; only the text below its first `---`
line is used, so the file can explain itself above it. `data/owner-rules.local.md` is git-ignored, holds
rules with private details and is used whole. `docs/arvex-lessons.md` (#1502) holds the office's lessons and
rules for ARVEX's own office and coding work, in the same format as the shared file. All are read once, at
startup, so the system prompt (and its cache) stays the same.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .config import PROJECT_ROOT

log = logging.getLogger(__name__)

RULES_FILE = PROJECT_ROOT / "docs" / "owner-rules.md"
LOCAL_RULES_FILE = PROJECT_ROOT / "data" / "owner-rules.local.md"
LESSONS_FILE = PROJECT_ROOT / "docs" / "arvex-lessons.md"
# One cap per file: every request carries them, and a long file can't push out another one.
MAX_RULES_CHARS = 6000
MAX_LOCAL_RULES_CHARS = 4000
MAX_LESSONS_CHARS = 6000
_SEPARATOR = "---"


def _body(text: str) -> str:
    """The text below the first `---` line, or all of it when there is none."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == _SEPARATOR:
            return "\n".join(lines[i + 1:]).strip()
    return text.strip()


def _read(path: Path, header: bool, cap: int, what: str = "Owner rules", warn_missing: bool = False) -> str:
    """The file's text, capped at whole rules; "" when it is missing or unreadable. `header`: skip down to `---`."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if warn_missing:
            log.warning("%s: %s is missing; carrying on without it.", what, path.name)
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("%s: can't read %s (%s); carrying on without it.", what, path.name, type(exc).__name__)
        return ""
    text = _body(text) if header else text.strip()
    if len(text) > cap:
        fitted, rules, others = _fit(text, cap)
        if fitted:
            log.warning("%s: %s is over %d characters, so %d rule(s) and %d other line(s) at its end were left out "
                        "(whole rules, never half of one). Keep it short.", what, path.name, cap, rules, others)
            return fitted
        # Not even the first rule or line fits: keep what fits up to a line, as before #2131, rather than nothing.
        log.warning("%s: %s is over %d characters and its first rule or line alone is longer than that, so it "
                    "was cut mid-rule. Keep it short.", what, path.name, cap)
        text = text[:cap].rsplit("\n", 1)[0]
    return text


def _is_rule(block: str) -> bool:
    return block.startswith("- ")


def _blocks(text: str) -> list[str]:
    """The text as whole rules: a block starts at each line that is not indented (a "- " bullet, a heading such as
    "Time", or a line of prose) and takes the indented and blank lines below it."""
    blocks: list[list[str]] = []
    for line in text.splitlines():
        if not blocks or (line.strip() and not line[0].isspace()):
            blocks.append([line])
        else:
            blocks[-1].append(line)
    return ["\n".join(block).rstrip() for block in blocks]


def _fit(text: str, cap: int) -> tuple[str, int, int]:
    """#2131: the first whole rules that fit in `cap` characters, then how many rules and other lines were left out;
    "" when not even the first one fits. A heading is never kept without a rule under it, unless it is the only
    block that fits."""
    blocks = _blocks(text)
    kept: list[str] = []
    for block in blocks:
        if len("\n".join([*kept, block]).strip()) > cap:
            break
        kept.append(block)
    if len(kept) > 1 and len(kept) < len(blocks) and not _is_rule(kept[-1]) and _is_rule(blocks[len(kept)]):
        kept.pop()  # the heading of the first rule left out (never the only block: that would drop it all)
    dropped = blocks[len(kept):]
    rules = sum(1 for block in dropped if _is_rule(block))
    return "\n".join(kept).strip(), rules, len(dropped) - rules


def load_owner_rules(path: Path | None = None, local_path: Path | None = None) -> str:
    """The rules text for the system prompt, or "" when there are none. Never raises."""
    shared = _read(path or RULES_FILE, header=True, cap=MAX_RULES_CHARS)
    if not shared:
        log.info("Owner rules: no rules file found, so ARVEX runs without Dilshan's standing rules.")
    local = _read(local_path or LOCAL_RULES_FILE, header=False, cap=MAX_LOCAL_RULES_CHARS)
    return "\n\n".join(part for part in (shared, local) if part)


def load_office_lessons(path: Path | None = None) -> str:
    """The office's lessons for the system prompt (#1502), or "" without them. Never raises.

    The file ships with the repo, so a missing one is a warning too; it is read once, so it is logged once.
    """
    return _read(path or LESSONS_FILE, header=True, cap=MAX_LESSONS_CHARS, what="Office lessons",
                 warn_missing=True)
