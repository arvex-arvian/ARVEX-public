"""File size guard (#1641): a code file over 200 lines fails CI, so the splits of #1627 to #1635 can't come back.

Rule (docs/engineering-handbook.md): 50 to 150 lines a file, never over 200. The files still over it wait in
BASELINE with the size they had when the guard came in; they may shrink, never grow, and no file may join.
tests/ stays outside the guard until its split (#1642).
"""

import importlib.util
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("clash_hotspots", ROOT / "scripts" / "clash_hotspots.py")
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

LIMIT = 200
# Already over LIMIT when the guard came in (21 Nov 2026), with that day's size. Only ever remove or lower entries.
BASELINE: dict[str, int] = {}
# What the developer does instead (#1722): the rule lives in the handbook, under "Its own small files".
FIX = ("split it: put new code in a new file instead, one feature per file, 50-150 lines "
       "(see docs/engineering-handbook.md, \"Its own small files\")")


def too_big(sizes: dict[str, int], baseline: dict[str, int] = BASELINE, limit: int = LIMIT) -> list[str]:
    """One message per code file over its allowed size: the limit, or its baseline size when it has one."""
    out = []
    for path, n in sorted(sizes.items()):
        allowed = max(limit, baseline.get(path, 0))
        if ch.is_code(path) and n > allowed:
            was = f" (was {baseline[path]} when the guard came in)" if path in baseline else ""
            out.append(f"{path} has {n} lines, over {allowed}{was}: {FIX}")
    return out


def tracked_sizes() -> dict[str, int]:
    out = subprocess.run(["git", "ls-files", *(d.rstrip("/") for d in ch.CODE_DIRS)], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout
    sizes = {}
    for path in out.splitlines():
        file = ROOT / path
        if ch.is_code(path) and file.is_file():  # a file deleted in the working tree is not there to measure
            sizes[path] = len(file.read_text(encoding="utf-8", errors="replace").splitlines())
    return sizes


def test_no_code_file_is_over_the_limit():
    sizes = tracked_sizes()
    assert sizes, "git ls-files found no code files"
    assert too_big(sizes) == []


def test_the_baseline_only_holds_files_that_were_over_the_limit_on_the_day():
    # Adding a file here, or raising a size, is not the way out: split it instead. Removing or lowering is fine.
    on_the_day = {"arvex/assistant_parts/reply.py": 259}
    for path, n in BASELINE.items():
        assert path in on_the_day and n <= on_the_day[path], f"{path} can't join or grow in BASELINE: split it"


def test_baseline_entries_are_still_real_files_over_the_limit():
    sizes = tracked_sizes()
    for path in BASELINE:
        assert path in sizes and sizes[path] > LIMIT, f"{path} is split or gone: take it out of BASELINE"


def test_a_new_file_over_the_limit_fails_with_its_name_size_and_split_it():
    msgs = too_big({"arvex/skills/new_thing.py": 201, "web/ok.js": 200})
    assert msgs == ["arvex/skills/new_thing.py has 201 lines, over 200: split it: put new code in a new file instead, "
                    "one feature per file, 50-150 lines (see docs/engineering-handbook.md, \"Its own small files\")"]


def test_the_message_points_to_a_rule_the_handbook_really_has():
    handbook = (ROOT / "docs" / "engineering-handbook.md").read_text(encoding="utf-8")
    assert "**Its own small files.**" in handbook


def test_a_baseline_file_may_stay_or_shrink_but_not_grow():
    base = {"arvex/assistant_parts/reply.py": 259}
    assert too_big({"arvex/assistant_parts/reply.py": 259}, base) == []
    assert too_big({"arvex/assistant_parts/reply.py": 230}, base) == []
    (msg,) = too_big({"arvex/assistant_parts/reply.py": 260}, base)
    assert msg.startswith("arvex/assistant_parts/reply.py has 260 lines, over 259 (was 259")
    assert "split it" in msg


def test_only_code_under_the_guarded_folders_counts():
    sizes = {"tests/test_big.py": 900, "docs/long.md": 900, "scripts/data.json": 900, "arvex/x.txt": 900,
             "dashboard/hq.css": 201, "web/phone/index.html": 201, "scripts/office-pc/guard.py": 201}
    assert [m.split(" ")[0] for m in too_big(sizes, {})] == [
        "dashboard/hq.css", "scripts/office-pc/guard.py", "web/phone/index.html"]
