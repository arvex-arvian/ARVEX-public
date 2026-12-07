"""Find files by voice and show one in Explorer (#78): a temp tree and a fake opener."""

import os
import sys
import time
from pathlib import Path

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.files import (
    NEED_FILTER,
    NO_EXPLORER,
    NO_RESULT,
    NOTHING,
    FilesSkill,
    LastResults,
    Query,
    clean_roots,
    inside_roots,
    search,
)
from arvex.tools import Tier, ToolContext
from arvex.tools.base import bump


class FakeOpener:
    def __init__(self, fail=False):
        self.shown, self.fail = [], fail

    def reveal(self, path):
        if self.fail:
            raise OSError("no explorer")
        self.shown.append(path)


def touch(path: Path, age_days=0.0, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))
    return path


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "Downloads"
    touch(root / "invoice-march.pdf", 1)
    touch(root / "Invoice-old.PDF", 30)
    touch(root / "sub" / "budget.xlsx", 2)
    touch(root / "photo.jpg", 3)
    outside = tmp_path / "secret"
    touch(outside / "passwords.txt")
    return tmp_path, root, outside


def make(roots, opener=None, **limits):
    opener = opener or FakeOpener()
    skill = FilesSkill([str(r) for r in roots], opener, **limits)
    assert skill.setup(SkillContext())
    return skill, opener, {t.name: t for t in skill.tools()}


async def find(tools, **args):
    return await tools["find_files"].run(args, ToolContext())


async def reveal(tools, ctx=None, **args):
    return await tools["reveal_file"].run(args, ctx or ToolContext())


def test_found_with_the_other_skills():
    assert FilesSkill in discover()


def test_tiers():
    _, _, tools = make([Path(".").resolve()])
    assert tools["find_files"].tier is Tier.SAFE and tools["find_files"].untrusted
    assert tools["reveal_file"].tier is Tier.SAFE
    assert bump(tools["reveal_file"].tier) is Tier.CONFIRM  # a search in the same turn makes it confirm
    assert "path" not in tools["reveal_file"].input_schema["properties"]


async def test_name_is_case_insensitive_and_newest_first(tree):
    _, root, _ = tree
    _, _, tools = make([root])
    r = await find(tools, name="INVOICE")
    assert r.ok and r.text.startswith("2 matches. 1) invoice-march.pdf | Downloads |")
    assert r.text.index("invoice-march") < r.text.index("Invoice-old")
    assert str(root) not in r.text


async def test_kind_and_dates_and_subfolder(tree):
    _, root, _ = tree
    _, _, tools = make([root])
    assert "budget.xlsx | Downloads/sub" in (await find(tools, kind="spreadsheet")).text
    today = time.strftime("%Y-%m-%d")
    r = await find(tools, name="invoice", modified_after="2000-01-01", modified_before=today)
    assert r.text.startswith("2 matches")
    old = time.strftime("%Y-%m-%d", time.localtime(time.time() - 10 * 86400))
    r = await find(tools, name="invoice", modified_before=old)
    assert r.text.startswith("1 match.") and "Invoice-old.PDF" in r.text
    r = await find(tools, name="invoice", modified_after=old)
    assert r.text.startswith("1 match.") and "invoice-march.pdf" in r.text


async def test_at_most_five_newest(tmp_path):
    root = tmp_path / "Documents"
    for i in range(8):
        touch(root / f"report{i}.pdf", i)
    _, _, tools = make([root])
    r = await find(tools, name="report")
    assert r.text.startswith("5 matches.") and "report0.pdf" in r.text and "report5" not in r.text


async def test_nothing_found_and_bad_input(tree):
    _, root, _ = tree
    _, _, tools = make([root])
    assert (await find(tools, name="zzz")).text == NOTHING
    assert (await find(tools)).text == NEED_FILTER
    assert not (await find(tools, kind="exe-ish")).ok
    assert not (await find(tools, modified_after="last week")).ok


async def test_only_the_roots_are_searched(tree):
    _, root, _ = tree
    _, _, tools = make([root])
    assert (await find(tools, name="passwords")).text == NOTHING


async def test_limits_stop_the_search(tmp_path):
    root = tmp_path / "Downloads"
    for i in range(300):
        touch(root / f"f{i}.pdf", i / 1000)
    hits, partial = search([root.resolve()], Query(words=("f",)), max_entries=10)
    assert partial and len(hits) <= 10
    # time runs out in the middle of one big folder (the clock jumps after its first two readings)
    readings = iter([0, 0] + [100] * 50)
    hits, partial = search([root.resolve()], Query(words=("f",)), time_limit=2, clock=lambda: next(readings))
    assert partial and 0 < len(hits) <= 5
    stop = iter([False] + [True] * 50)
    assert search([root.resolve()], Query(words=("f",)), cancelled=lambda: next(stop))[1]
    _, _, tools = make([root], max_entries=10)
    assert "(searched part only)" in (await find(tools, name="f")).text


def test_depth_limit(tmp_path):
    root = tmp_path / "d"
    touch(root / "a" / "b" / "c" / "deep.pdf")
    assert search([root.resolve()], Query(words=("deep",)), max_depth=3)[0]
    hits, partial = search([root.resolve()], Query(words=("deep",)), max_depth=1)
    assert not hits and partial


@pytest.mark.skipif(sys.platform == "win32", reason="chmod doesn't lock folders on Windows")
def test_unreadable_folder_is_skipped(tree):
    _, root, _ = tree
    locked = root / "locked"
    touch(locked / "hidden.pdf")
    locked.chmod(0)
    try:
        if os.access(locked, os.R_OK):
            pytest.skip("running as a user that ignores permissions")
        hits, _ = search([root.resolve()], Query(words=("invoice",)))
        assert len(hits) == 2
    finally:
        locked.chmod(0o755)


def test_hidden_and_appdata_folders_are_skipped(tmp_path):
    root = tmp_path / "Documents"
    touch(root / ".git" / "x.pdf")
    touch(root / "AppData" / "y.pdf")
    touch(root / "ok" / "z.pdf")
    hits, _ = search([root.resolve()], Query(exts=frozenset({".pdf"})))
    assert [h.path.name for h in hits] == ["z.pdf"]


# --- the path check --------------------------------------------------------------------------

def test_inside_roots_accepts_a_file_in_a_root(tree):
    _, root, _ = tree
    assert inside_roots(root / "sub" / "budget.xlsx", [root.resolve()]) is not None


def test_inside_roots_refuses_dotdot(tree):
    _, root, _ = tree
    assert inside_roots(os.sep.join([str(root), "..", "secret", "passwords.txt"]), [root.resolve()]) is None
    assert inside_roots(str(root) + "/sub/../photo.jpg", [root.resolve()]) is None


def test_inside_roots_refuses_other_places(tree):
    _, root, outside = tree
    assert inside_roots(outside / "passwords.txt", [root.resolve()]) is None
    assert inside_roots(root / "missing.pdf", [root.resolve()]) is None
    assert inside_roots("relative.pdf", [root.resolve()]) is None
    sibling = touch(root.parent / "Downloads-evil" / "a.txt")  # a name that starts like the root's
    assert inside_roots(sibling, [root.resolve()]) is None


@pytest.mark.parametrize("bad", ["\\\\server\\share\\a.pdf", "//server/share/a.pdf", "\\\\?\\C:\\a.pdf",
                                 "\\\\.\\C:\\a.pdf", "D:\\other\\a.pdf", "C:a.pdf"])
def test_inside_roots_refuses_unc_device_and_other_drives(bad, tree):
    _, root, _ = tree
    assert inside_roots(bad, [root.resolve()]) is None


def test_inside_roots_refuses_alternate_data_streams(tree):
    _, root, _ = tree
    assert inside_roots(str(root / "photo.jpg") + ":secret", [root.resolve()]) is None
    assert inside_roots(str(root / "photo.jpg") + ":evil:$DATA", [root.resolve()]) is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need a privilege on Windows")
async def test_symlinks_leading_outside_are_refused_and_not_followed(tree):
    _, root, outside = tree
    (root / "linkdir").symlink_to(outside, target_is_directory=True)
    (root / "linkfile.txt").symlink_to(outside / "passwords.txt")
    assert inside_roots(root / "linkdir" / "passwords.txt", [root.resolve()]) is None
    assert inside_roots(root / "linkfile.txt", [root.resolve()]) is None
    _, _, tools = make([root])
    assert (await find(tools, name="passwords")).text == NOTHING


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_junction_leading_outside_is_refused(tree):  # pragma: no cover
    import subprocess

    _, root, outside = tree
    link = root / "junc"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    assert inside_roots(link / "passwords.txt", [root.resolve()]) is None
    assert not search([root.resolve()], Query(words=("passwords",)))[0]


def test_clean_roots_drops_bad_nested_and_duplicate(tree, tmp_path):
    _, root, outside = tree
    got = clean_roots([str(root), str(root / "sub"), str(root), "relative", "\\\\srv\\share",
                       str(tmp_path / "missing"), str(root / "photo.jpg"), str(outside)])
    assert got == [root.resolve(), outside.resolve()]


def test_skill_is_off_without_usable_roots(tmp_path):
    assert not FilesSkill([str(tmp_path / "nope")], FakeOpener()).setup(SkillContext())


def test_skill_is_off_when_switched_off(monkeypatch, tree):
    monkeypatch.setenv("ARVEX_FILE_SEARCH", "off")
    assert not FilesSkill([str(tree[1])], FakeOpener()).setup(SkillContext())


def test_roots_come_from_the_setting(monkeypatch, tree):
    _, root, outside = tree
    monkeypatch.setenv("ARVEX_FILE_ROOTS", str(root) + ";" + str(outside))
    skill = FilesSkill(opener=FakeOpener())
    assert skill.setup(SkillContext())
    assert skill.state.roots == [root.resolve(), outside.resolve()]


# --- reveal ---------------------------------------------------------------------------------

async def test_reveal_shows_the_result_without_opening_it(tree):
    _, root, _ = tree
    _, opener, tools = make([root])
    await find(tools, name="invoice")
    r = await reveal(tools)
    assert r.ok and r.text == "Shown in Explorer."
    assert opener.shown == [(root / "invoice-march.pdf").resolve()]
    await reveal(tools, item=2)
    assert opener.shown[1].name == "Invoice-old.PDF"


async def test_reveal_without_or_after_stale_results(tree):
    _, root, _ = tree
    now = [0.0]
    skill = FilesSkill([str(root)], FakeOpener(), clock=lambda: now[0])
    skill.setup(SkillContext())
    tools = {t.name: t for t in skill.tools()}
    assert (await reveal(tools)).text == NO_RESULT
    await find(tools, name="invoice")
    assert (await reveal(tools, item=9)).text == NO_RESULT
    now[0] = 601
    assert (await reveal(tools)).text == NO_RESULT


async def test_reveal_has_no_path_argument_and_ignores_one(tree):
    _, root, outside = tree
    _, opener, tools = make([root])
    await find(tools, name="invoice")
    await reveal(tools, path=str(outside / "passwords.txt"))
    assert opener.shown and all(p.parent == root.resolve() for p in opener.shown)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need a privilege on Windows")
async def test_reveal_checks_again_when_the_file_became_a_link(tree):
    _, root, outside = tree
    _, opener, tools = make([root])
    await find(tools, name="photo")
    (root / "photo.jpg").unlink()
    (root / "photo.jpg").symlink_to(outside / "passwords.txt")
    r = await reveal(tools)
    assert not r.ok and opener.shown == []


async def test_reveal_survives_explorer_failing_and_a_cancel(tree):
    _, root, _ = tree
    _, _, tools = make([root], FakeOpener(fail=True))
    await find(tools, name="invoice")
    assert (await reveal(tools)).text == NO_EXPLORER
    ctx = ToolContext()
    ctx.cancelled.set()
    assert (await reveal(tools, ctx)).text == "Cancelled."


async def test_a_new_search_replaces_the_old_results(tree):
    _, root, _ = tree
    _, opener, tools = make([root])
    await find(tools, name="invoice")
    await find(tools, name="photo")
    await reveal(tools)
    assert opener.shown[0].name == "photo.jpg"
    await find(tools, name="zzz")  # finding nothing clears the old list
    assert (await reveal(tools)).text == NO_RESULT


async def test_bad_item_value(tree):
    _, root, _ = tree
    _, _, tools = make([root])
    assert not (await reveal(tools, item="x")).ok


# --- voice commands --------------------------------------------------------------------------

async def test_show_it_only_with_fresh_results(tree):
    _, root, _ = tree
    skill, opener, tools = make([root])
    assert skill.match("show it") is None
    await find(tools, name="invoice")
    for phrase in ("show it", "Show me.", "open the folder", "show it in explorer", "ARVEX, show it"):
        assert skill.match(phrase) == "reveal", phrase
    assert skill.match("show me the second one") is None
    assert skill.match("find the invoice I downloaded last week") is None
    assert await skill.run(SkillContext(), "reveal") == "Shown in Explorer."
    assert opener.shown[0].name == "invoice-march.pdf"


def test_show_it_expires():
    last = LastResults(clock=iter([0.0, 5.0, 700.0]).__next__)
    last.set([Path("/x")])
    assert last.fresh
    assert not last.fresh


async def test_which_folders_reads_the_names_not_the_paths(tree):
    _, root, outside = tree
    skill, _, _ = make([root, outside])
    assert skill.match("ARVEX, which folders can you search?") == "roots"
    said = await skill.run(SkillContext(), "roots")
    assert said == "I can search Downloads and secret."
    assert str(root) not in said
    single, _, _ = make([root])
    assert await single.run(SkillContext(), "roots") == "I can search Downloads."
