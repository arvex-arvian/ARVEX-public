"""Changelog fragments (#941): each PR adds one small file instead of editing shared lines.

Every PR adds `changelog.d/<ticket>.md` with up to two parts (see changelog.d/README.md):

    ## Added            <- or Changed / Fixed: lines for the [Unreleased] part of CHANGELOG.md
    - **Directions by Siri.** Say "Hey Siri, ARVEX, navigate home" ...

    ## README           <- optional: a bullet for README's "What ARVEX can do" list
    - **Your PC:** the whole bullet as it should read after this PR

At release time `--build` moves every fragment into CHANGELOG.md and README.md and deletes the
fragments, so two PRs never edit the same CHANGELOG or README line and never clash. A README bullet
replaces the bullet with the same bold label, or is added at the end of the group its `category:` line
names (#1028; the end of the last group without one). Two fragments that change the same README bullet
stop the build, so the release merges them by hand.

`--check BASE` (CI on pull requests) fails when a PR edits CHANGELOG.md or the "What ARVEX can do"
bullets directly (moving them between groups is fine), and warns when a new bullet's group is missing
or unknown. Release branches (release/*) are allowed to. Plain script, no AI.

    python scripts/changelog_fragments.py --preview          # what --build would write
    python scripts/changelog_fragments.py --build            # at release time
    python scripts/changelog_fragments.py --check origin/main
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from changelog_parse import (  # noqa: E402, F401  (re-exported: the pure parsing moved there in #1775)
    BULLET,
    FRAGMENTS,
    LIST_HEADING,
    SECTIONS,
    FragmentError,
    add_unreleased,
    build,
    fragments,
    label,
    list_bullets,
    placement_warning,
    read_fragment,
    same_bullets,
)

ROOT = Path(__file__).resolve().parent.parent


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def check(base: str) -> list[str]:
    """Why this PR breaks the fragment rule (empty when it doesn't)."""
    problems = []
    if os.environ.get("GITHUB_HEAD_REF", "").startswith("release/"):
        return problems
    own = git("rev-list", "--no-merges", "--reverse", f"{base}..HEAD").split()
    started = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{own[0]}^:{FRAGMENTS}/README.md"],
                             capture_output=True) if own else None
    if started is not None and started.returncode:
        print("::warning::this branch started before changelog fragments (#941): not checked")
        return problems
    changed = git("diff", "--name-only", f"{base}...HEAD").split()
    if "CHANGELOG.md" in changed:
        problems.append("CHANGELOG.md is edited directly: add changelog.d/<ticket>.md instead")
    if "README.md" in changed:
        before = git("show", f"{git('merge-base', base, 'HEAD').strip()}:README.md")
        if not same_bullets(before, (ROOT / "README.md").read_text(encoding="utf-8")):
            problems.append("README.md 'What ARVEX can do' bullets are edited directly: put the bullet in the "
                            "'## README' part of changelog.d/<ticket>.md instead")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for path in fragments(ROOT):
        try:
            _, bullet = read_fragment(path)
        except FragmentError as err:
            problems.append(str(err))
            continue
        warning = placement_warning(readme, path.name, bullet) if bullet else None
        if warning:
            print(f"::warning::{warning}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", metavar="BASE")
    args = parser.parse_args(argv)
    try:
        if args.check:
            problems = check(args.check)
            for problem in problems:
                print(f"::error::{problem}")
            return 1 if problems else 0
        changelog, readme = build(ROOT)
    except FragmentError as err:
        print(f"::error::{err}")
        return 1
    if args.preview:
        print(changelog.split("\n## [", 2)[1] if "\n## [" in changelog else changelog)
        return 0
    (ROOT / "CHANGELOG.md").write_text(changelog, encoding="utf-8", newline="\n")
    (ROOT / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    for path in fragments(ROOT):
        path.unlink()
    print("CHANGELOG.md and README.md updated; fragments removed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
