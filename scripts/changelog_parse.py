"""Changelog fragments, the pure part (#941, split out in #1775): read fragments and build the new text.

Every function here takes what it needs (`root`, text) as a parameter, so it runs without git.
`scripts/changelog_fragments.py` is the entry point and re-exports these names.
"""

from __future__ import annotations

import re
from pathlib import Path

FRAGMENTS = "changelog.d"
SECTIONS = ("Added", "Changed", "Fixed")
LIST_HEADING = "## What ARVEX can do"
BULLET = re.compile(r"^- \*\*([^*]+?)\*\*")
# README groups its list in <details> blocks (#1028); a new bullet names its group with "category: <name>" on the
# line before it in the fragment's "## README" part, and is added at the end of that group. With no category, or one
# the README doesn't have, it goes at the end of the last group and `--check` warns.
CATEGORY = re.compile(r"^category:\s*(.+?)\s*$", re.I)
# One <summary> line: optional emoji (symbols only, so "Smart home" stays whole), the name, optional phrases.
# scripts/abilities_page.py reads the same line with this, so the two can't disagree on a group's name.
GROUP = re.compile(r"^<summary><b>(?:([^\w\s<]+) )?(.+?)</b>(?::\s*(.*?))?</summary>")


class FragmentError(Exception):
    pass


def read_fragment(path: Path) -> tuple[dict[str, list[str]], str | None]:
    """The changelog lines by section, and the README bullet (or None), from one fragment file."""
    entries: dict[str, list[str]] = {}
    readme: list[str] = []
    part = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            name = heading.group(1)
            if name == "README":
                part = readme
            elif name in SECTIONS:
                part = entries.setdefault(name, [])
            else:
                raise FragmentError(f"{path.name}: unknown part '## {name}' (use {', '.join(SECTIONS)} or README)")
            continue
        if part is not None and line:
            part.append(line)
    bullet = "\n".join(readme).strip() or None
    if bullet and not BULLET.match(split_category(bullet)[1]):
        raise FragmentError(f"{path.name}: the README part must be one bullet starting with '- **Label:**' "
                            "(optionally after a 'category: <group>' line)")
    if not entries and not bullet:
        raise FragmentError(f"{path.name}: no changelog lines and no README bullet")
    return entries, bullet


def fragments(root: Path) -> list[Path]:
    return sorted(p for p in (root / FRAGMENTS).glob("*.md") if p.name.lower() != "readme.md")


def split_category(readme_part: str) -> tuple[str | None, str]:
    """("Office", "- **Label:** ...") from a README part that starts with "category: Office", else (None, part)."""
    first, _, rest = readme_part.partition("\n")
    found = CATEGORY.match(first.strip())
    return (found.group(1), rest.strip()) if found else (None, readme_part)


def label(bullet: str) -> str:
    return BULLET.match(split_category(bullet)[1]).group(1).rstrip(":").strip()


def groups(text: str) -> list[str]:
    """The names of the README's "What ARVEX can do" groups, as written in their <summary> (emoji left out)."""
    section = text.split(f"\n{LIST_HEADING}\n", 1)[1].split("\n## ", 1)[0] if f"\n{LIST_HEADING}\n" in text else ""
    return [found.group(2) for line in section.split("\n") if (found := GROUP.match(line))]


def group_end(lines: list[str], start: int, end: int, category: str) -> int | None:
    """The index after the last bullet of the README group named `category` (after its <summary> when it has no
    bullets yet), or None when there is no such group."""
    for i in range(start, end):
        found = GROUP.match(lines[i])
        if found and found.group(2).lower() == category.lower():
            stop = next((j for j in range(i, end) if lines[j].strip() == "</details>"), end)
            return max((j for j in range(i, stop) if BULLET.match(lines[j])), default=i) + 1
    return None


def placement_warning(readme: str, name: str, bullet: str) -> str | None:
    """Why a fragment's new README bullet will land at the end of the last group (None for a changed bullet, or a
    new one whose category the README has)."""
    category, line = split_category(bullet)
    if label(line) in {label(b) for b in list_bullets(readme)}:
        return None
    names = groups(readme)
    if not names:
        return None
    if category is None:
        why = "the new README bullet has no 'category: <group>' line"
    elif category.lower() not in {n.lower() for n in names}:
        why = f"README.md has no group called '{category}'"
    else:
        return None
    return f"{name}: {why}, so the bullet goes at the end of the last group (groups: {', '.join(names)})"


def same_bullets(before: str, after: str) -> bool:
    """True when two README texts have the same "What ARVEX can do" bullets, in any order or group (#1028)."""
    return sorted(list_bullets(before)) == sorted(list_bullets(after))


def add_unreleased(changelog: str, entries: dict[str, list[str]]) -> str:
    """Add the lines to [Unreleased]: at the end of its "### Added" (etc.) part, or as a new part."""
    lines = changelog.split("\n")
    try:
        start = lines.index("## [Unreleased]")
    except ValueError as err:
        raise FragmentError("CHANGELOG.md has no '## [Unreleased]' heading") from err
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    part = lines[start + 1:end]
    for section, new in entries.items():
        if not new:
            continue
        if f"### {section}" in part:
            at = part.index(f"### {section}") + 1
            while at < len(part) and part[at] and not part[at].startswith("### "):
                at += 1
            part[at:at] = new
        else:
            while part and not part[-1]:
                part.pop()
            part += ["", f"### {section}", *new]
    while part and not part[-1]:
        part.pop()
    return "\n".join(lines[:start + 1] + part + [""] + lines[end:])


def build(root: Path) -> tuple[str, str]:
    """The new CHANGELOG.md and README.md text with every fragment applied."""
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    readme = (root / "README.md").read_text(encoding="utf-8")
    entries: dict[str, list[str]] = {s: [] for s in SECTIONS}
    bullets: dict[str, tuple[str, str]] = {}
    for path in fragments(root):
        parts, bullet = read_fragment(path)
        for section, lines in parts.items():
            entries[section] += lines
        if bullet:
            key = label(bullet)
            if key in bullets:
                raise FragmentError(f"{bullets[key][0]} and {path.name} both change the README '{key}' bullet: "
                                    "merge them into one fragment by hand")
            bullets[key] = (path.name, bullet)

    if any(entries.values()):
        changelog = add_unreleased(changelog, entries)

    lines = readme.split("\n")
    try:
        start = lines.index(LIST_HEADING)
    except ValueError as err:
        raise FragmentError(f"README.md has no '{LIST_HEADING}' heading") from err
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    for key, (_, raw) in bullets.items():
        category, bullet = split_category(raw)
        at = next((i for i in range(start, end) if BULLET.match(lines[i]) and label(lines[i]) == key), None)
        if at is not None:
            lines[at] = bullet
        else:
            where = group_end(lines, start, end, category) if category else None
            if where is None:  # no category, or one README doesn't have (--check warns): the end of the last group
                where = max((i for i in range(start, end) if BULLET.match(lines[i])), default=start + 1) + 1
            new = [bullet]
            if GROUP.match(lines[where - 1]):  # a group with no bullets yet: GitHub needs blank lines around the list
                new = ["", bullet] + ([""] if where < len(lines) and lines[where].strip() else [])
            lines[where:where] = new
            end += len(new)
    return changelog, "\n".join(lines)


def list_bullets(text: str) -> list[str]:
    lines = text.split("\n")
    if LIST_HEADING not in lines:
        return []
    start = lines.index(LIST_HEADING)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return [line for line in lines[start:end] if BULLET.match(line)]
