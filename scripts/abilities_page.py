"""The office dashboard's "What ARVEX can do" page (#1028, #2165), built from the README's list on every refresh.

    python scripts/abilities_page.py --out site/abilities.json

It reads the README's `## What ARVEX can do` section: each `<details>` group (emoji, name and the phrases in its
`<summary>`) and every `- **Label:** text` bullet in it. The README stays the one copy: the page (dashboard/
abilities.html) only draws this file, so the two can't drift apart. Markdown is turned into plain text here, and the
page puts it in with textContent only. Plain script, no AI.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from changelog_parse import GROUP, LIST_HEADING  # noqa: E402  (one parser for the <summary> line)

ROOT = Path(__file__).resolve().parents[1]
HEADING = LIST_HEADING
BULLET = re.compile(r"^- \*\*([^*]+?)\*\*\s*(.*)$")
LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def plain(text: str) -> str:
    """Markdown to plain words: links keep their text, ** and _ go, backticks stay as the words they hold."""
    text = LINK.sub(r"\1", text)
    text = text.replace("**", "").replace("`", "")
    return " ".join(text.split())


def section(readme: str) -> list[str]:
    lines = readme.replace("\r\n", "\n").split("\n")
    start = lines.index(HEADING)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return lines[start + 1:end]


def groups(readme: str) -> list[dict]:
    """[{emoji, name, says, items: [{label, text}]}] in the README's order."""
    out: list[dict] = []
    current: dict | None = None
    for line in section(readme):
        found = GROUP.match(line.strip())
        if found:
            current = {"emoji": found.group(1) or "", "name": found.group(2), "says": plain(found.group(3) or ""),
                       "items": []}
            out.append(current)
            continue
        if line.strip() == "</details>":
            current = None
            continue
        bullet = BULLET.match(line)
        if bullet and current is not None:
            current["items"].append({"label": bullet.group(1).rstrip(":").strip(), "text": plain(bullet.group(2))})
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--readme", type=Path, default=ROOT / "README.md")
    args = parser.parse_args(argv)
    try:
        found = groups(args.readme.read_text(encoding="utf-8"))
    except ValueError:
        print(f"README has no '{HEADING}' heading", file=sys.stderr)
        return 1
    if not found:
        print("README has no groups under 'What ARVEX can do'", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"groups": found}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {args.out}: {len(found)} groups, {sum(len(g['items']) for g in found)} abilities")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
