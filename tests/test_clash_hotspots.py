"""Clash hotspots (#1641): fixed PR file lists and git output shaped like the #1627 to #1635 hotspots. No real git."""

import importlib.util
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "clash_hotspots", pathlib.Path(__file__).parents[1] / "scripts" / "clash_hotspots.py")
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

# Open PRs on 13 Nov, shaped like the clashes that led to the split tickets #1627 to #1635.
PR_FILES = {
    1601: ["arvex/assistant.py", "arvex/main.py", "docs/VOICE_COMMANDS.md", ".env.example", "tests/test_assistant.py"],
    1602: ["arvex/assistant.py", "arvex/main.py", "docs/VOICE_COMMANDS.md", ".env.example"],
    1603: ["arvex/assistant.py", "arvex/main.py", "docs/VOICE_COMMANDS.md", ".env.example", "web/hq/hq.js"],
    1604: ["arvex/assistant.py", "docs/VOICE_COMMANDS.md", "web/hq/hq.js", "scripts/office_manager.py"],
    1605: ["arvex/assistant.py", "arvex/brain.py", "scripts/office_manager.py", "arvex/skills/clock.py",
           "arvex/skills/clock.py"],  # a file listed twice in one PR counts once
    1606: ["arvex/skills/clock.py"],
}
# Commits on main in 14 days: path -> how many changed it.
CHANGES = {"arvex/assistant.py": 31, "web/hq/hq.js": 25, "arvex/brain.py": 20, "scripts/office_manager.py": 19,
           "arvex/main.py": 4, "docs/VOICE_COMMANDS.md": 12}
# `git grep -c "" origin/main -- ...`: lines per tracked file.
SIZES = {"arvex/assistant_parts/reply.py": 259, "scripts/office_dashboard.py": 170, "web/hq/hq.js": 169,
         "arvex/main.py": 120, "scripts/data/big.json": 900, "arvex/notes.txt": 400}


def git_log(changes):
    """`git log --name-only --format=`: each commit's files, a blank line between commits."""
    commits = []
    for path, n in changes.items():
        commits += [[path]] * n
    return "\n".join("\n" + "\n".join(c) for c in commits) + "\n"


def git_grep(sizes, ref="origin/main"):
    return "".join(f"{ref}:{path}:{n}\n" for path, n in sizes.items())


def found():
    return ch.find(PR_FILES, git_log(CHANGES), git_grep(SIZES))


def test_the_hotspots_of_1627_to_1635_are_found_worst_first():
    hot = found()["hotspots"]
    assert hot == [
        ("arvex/assistant.py", 5, 31),
        ("docs/VOICE_COMMANDS.md", 4, 12),
        ("arvex/main.py", 3, 4),  # exactly 3 open PRs: in
        (".env.example", 3, 0),
        ("web/hq/hq.js", 2, 25),
        ("arvex/brain.py", 1, 20),  # exactly 20 changes: in
    ]


def test_under_the_thresholds_is_not_a_hotspot():
    paths = {h[0] for h in found()["hotspots"]}
    assert "scripts/office_manager.py" not in paths  # 2 open PRs and 19 changes
    assert "arvex/skills/clock.py" not in paths  # 2 open PRs, one of them lists it twice
    assert "tests/test_assistant.py" not in paths  # 1 open PR


@pytest.mark.parametrize("prs, changes, hot", [(2, 19, False), (3, 0, True), (0, 20, True), (2, 0, False)])
def test_the_edges_at_3_prs_and_20_changes(prs, changes, hot):
    pr_files = {n: ["a.py"] for n in range(prs)}
    assert bool(ch.find(pr_files, git_log({"a.py": changes} if changes else {}), "")["hotspots"]) is hot


def test_code_files_at_170_lines_or_more_are_listed_biggest_first():
    assert found()["near_limit"] == [("arvex/assistant_parts/reply.py", 259), ("scripts/office_dashboard.py", 170)]


def test_the_report_has_the_top_5_with_counts_and_the_170_list():
    top, near = ch.report_lines(found())
    assert top.startswith("Top clash files this week: arvex/assistant.py (5 open PRs, 31 changes in 14 days), ")
    assert top.count("open PRs") == 5 and "arvex/brain.py" not in top  # the 6th waits
    assert near == ("Code files at 170+ lines: arvex/assistant_parts/reply.py (259), scripts/office_dashboard.py (170)"
                    "; split first: arvex/assistant_parts/reply.py, scripts/office_dashboard.py")


def test_a_quiet_week_says_none():
    assert ch.report_lines(ch.find({}, "", "")) == ["Top clash files this week: none", "Code files at 170+ lines: none"]


def test_odd_grep_lines_are_skipped():
    assert ch.line_counts("origin/main:a.py:12\nBinary file matches\norigin/main:b.py:x\n\n") == {"a.py": 12}


def test_read_asks_git_for_14_days_of_main_and_the_line_counts():
    calls = []

    def git(*args):
        calls.append(args)
        return 0, git_log(CHANGES) if args[0] == "log" else git_grep(SIZES)

    assert ch.read(git, PR_FILES) == found()
    assert calls == [("log", "origin/main", "--since=14.days.ago", "--no-merges", "--name-only", "--format="),
                     ("grep", "-c", "", "origin/main", "--", "arvex", "scripts", "web", "dashboard")]


@pytest.mark.parametrize("failing", ["log", "grep"])
def test_a_failed_git_read_raises_instead_of_reporting_a_quiet_week(failing):
    def git(*args):
        return (128, "fatal: bad revision") if args[0] == failing else (0, "")

    with pytest.raises(RuntimeError, match=f"git {failing} failed"):
        ch.read(git, {})


def test_grep_with_no_match_is_not_a_failure():
    assert ch.read(lambda *a: (1, "") if a[0] == "grep" else (0, ""), {})["near_limit"] == []
