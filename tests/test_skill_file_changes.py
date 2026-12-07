"""Move, copy, rename, new folder and delete to the Recycle Bin (#80), on a temp tree with a fake recycler."""

import errno
import os
import sys

import pytest

from arvex.skills import SkillContext
from arvex.skills import files as fm
from arvex.skills.files import (
    BAD_NAME,
    BIN_FAILED,
    CANCELLED,
    NO_BIN,
    NO_RESULT,
    NOT_YOURS,
    ONLY_FILES,
    OTHER_DRIVE,
    FilesSkill,
    NoRecycleBin,
    plain_name,
)
from arvex.tools import Tier, ToolContext

from .test_skill_files import FakeOpener, touch


class FakeRecycler:
    def __init__(self, fail=None, keep=False):
        self.binned, self.fail, self.keep = [], fail, keep

    def recycle(self, path):
        if self.fail:
            raise self.fail
        self.binned.append(path.name)
        if not self.keep:
            path.unlink()  # stands in for the Recycle Bin


@pytest.fixture
def home(tmp_path):
    docs, desk = tmp_path / "Documents", tmp_path / "Desktop"
    touch(docs / "Invoices" / "old.txt")
    touch(desk / "invoice-0423.pdf", 1, "pdf")
    touch(desk / "notes.txt", 2, "notes")
    outside = tmp_path / "secret"
    touch(outside / "keys.txt")
    return tmp_path, docs, desk, outside


def make(home, recycler=None):
    _, docs, desk, _ = home
    skill = FilesSkill([str(docs), str(desk)], FakeOpener(), recycler=recycler or FakeRecycler())
    assert skill.setup(SkillContext())
    return skill, {t.name: t for t in skill.tools()}


async def found(tools, name="invoice"):
    return await tools["find_files"].run({"name": name}, ToolContext())


async def call(tools, tool, **args):
    return await tools[tool].run(args, ToolContext())


def test_five_tools_with_their_tiers_and_no_paths(home):
    _, tools = make(home)
    for name in ("move_file", "copy_file", "rename_file", "make_folder"):
        assert tools[name].tier is Tier.CONFIRM and not tools[name].untrusted
    assert tools["delete_file"].tier is Tier.STRONG
    assert tools["move_file"].input_schema["properties"]["to"]["enum"] == ["Documents", "Desktop"]
    for tool in tools.values():
        assert "path" not in tool.input_schema.get("properties", {})


def test_the_setting_turns_them_off(home, monkeypatch):
    monkeypatch.setenv("ARVEX_FILE_CHANGES", "0")
    _, tools = make(home)
    assert "move_file" not in tools and "find_files" in tools


async def test_move_into_a_subfolder_says_names_only(home):
    _, docs, desk, _ = home
    _, tools = make(home)
    await found(tools)
    args = {"item": 1, "to": "documents", "subfolder": ["Invoices"]}
    assert tools["move_file"].precheck(args) is None
    assert tools["move_file"].describe(args) == "move invoice-0423.pdf to Documents, Invoices"
    result = await tools["move_file"].run(args, ToolContext())
    assert result.ok and result.text == "Moved invoice-0423.pdf to Documents, Invoices."
    assert (docs / "Invoices" / "invoice-0423.pdf").read_text() == "pdf" and not (desk / "invoice-0423.pdf").exists()
    assert str(docs) not in result.text


async def test_copy_and_never_overwrite(home):
    _, docs, desk, _ = home
    _, tools = make(home)
    await found(tools)
    assert (await call(tools, "copy_file", item=1, to="Documents")).text == "Copied invoice-0423.pdf to Documents."
    assert (docs / "invoice-0423.pdf").read_text() == "pdf" and (desk / "invoice-0423.pdf").exists()
    touch(desk / "x.pdf")
    again = await call(tools, "copy_file", item=1, to="Documents")
    assert not again.ok and "already something called invoice-0423.pdf" in again.text
    (docs / "invoice-0423.pdf").write_text("mine")
    moved = await call(tools, "move_file", item=1, to="Documents")
    assert not moved.ok and (docs / "invoice-0423.pdf").read_text() == "mine" and (desk / "invoice-0423.pdf").exists()


async def test_rename_keeps_the_extension(home):
    _, _, desk, _ = home
    _, tools = make(home)
    await found(tools)
    assert tools["rename_file"].describe({"item": 1, "new_name": "setup.exe"}) == \
        "rename invoice-0423.pdf to setup.exe.pdf"
    assert (await call(tools, "rename_file", item=1, new_name="tax 2026")).text == \
        "Renamed invoice-0423.pdf to tax 2026.pdf."
    assert (desk / "tax 2026.pdf").exists()
    await found(tools, "notes")
    assert (await call(tools, "rename_file", item=1, new_name="Notes.TXT")).ok and (desk / "Notes.TXT").exists()


@pytest.mark.parametrize("new_name", ["run.bat", "run.CMD", "x.ps1", "setup.exe", "go.vbs", "a.lnk"])
async def test_a_file_with_no_extension_never_gets_a_programs_one(home, new_name):
    _, _, desk, _ = home
    touch(desk / "todo", 3, "todo")
    _, tools = make(home)
    await found(tools, "todo")
    assert tools["rename_file"].describe({"item": 1, "new_name": new_name}) is None
    assert (await call(tools, "rename_file", item=1, new_name=new_name)).text == fm.RUNNABLE_NAME
    assert (desk / "todo").exists() and not (desk / new_name).exists()
    assert (await call(tools, "rename_file", item=1, new_name="todo list")).ok and (desk / "todo list").exists()


@pytest.mark.parametrize("bad", ["", "a/b", "a\\b", "c:x", "..", ".", "CON", "nul.txt", "com1", "lpt¹", "x.",
                                 "a" * 121, "tab\there", "what?"])
def test_bad_names(bad):
    assert plain_name(bad) is None


def test_good_names():
    assert plain_name("  Receipts 2026 ") == "Receipts 2026" and plain_name("console.txt") == "console.txt"


async def test_make_a_folder(home):
    _, docs, _, _ = home
    _, tools = make(home)
    args = {"to": "Documents", "subfolder": ["Invoices"], "name": "2026"}
    assert tools["make_folder"].describe(args) == "make a folder called 2026 in Documents, Invoices"
    assert (await call(tools, "make_folder", **args)).text == "Made the folder 2026 in Documents, Invoices."
    assert (docs / "Invoices" / "2026").is_dir()
    assert not (await call(tools, "make_folder", **args)).ok
    assert tools["make_folder"].precheck({"to": "Documents", "name": "a/b"}) == BAD_NAME


async def test_delete_goes_only_to_the_recycle_bin(home):
    _, _, desk, _ = home
    bin_ = FakeRecycler()
    _, tools = make(home, bin_)
    await found(tools)
    assert tools["delete_file"].describe({"item": 1}) == "send invoice-0423.pdf to the Recycle Bin"
    assert (await call(tools, "delete_file", item=1)).text == "Sent invoice-0423.pdf to the Recycle Bin."
    assert bin_.binned == ["invoice-0423.pdf"]


@pytest.mark.parametrize("recycler,said", [
    (FakeRecycler(fail=NoRecycleBin("E:\\")), NO_BIN), (FakeRecycler(fail=OSError("x")), BIN_FAILED),
    (FakeRecycler(keep=True), BIN_FAILED)])
async def test_a_recycler_problem_deletes_nothing(home, recycler, said):
    _, _, desk, _ = home
    _, tools = make(home, recycler)
    await found(tools)
    result = await call(tools, "delete_file", item=1)
    assert not result.ok and result.text == said and (desk / "invoice-0423.pdf").exists()


async def test_outside_the_folders_is_refused(home):
    tmp, docs, desk, outside = home
    _, tools = make(home)
    await found(tools)
    for args in ({"to": "secret"}, {"to": "Documents", "subfolder": [".."]}, {"to": "Documents", "subfolder": ["a/b"]},
                 {"to": "Documents", "subfolder": [str(outside)]}):
        assert tools["move_file"].precheck({"item": 1, **args}) is not None
        assert not (await call(tools, "move_file", item=1, **args)).ok
    if sys.platform == "win32":  # a junction needs no admin rights, unlike a symlink
        import _winapi

        _winapi.CreateJunction(str(outside), str(docs / "link"))
    else:
        os.symlink(outside, docs / "link", target_is_directory=True)
    assert not (await call(tools, "move_file", item=1, to="Documents", subfolder=["link"])).ok
    assert (desk / "invoice-0423.pdf").exists() and not (outside / "invoice-0423.pdf").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need admin on Windows")
async def test_a_found_file_that_became_a_link_is_refused(home):
    _, _, desk, outside = home
    _, tools = make(home)
    await found(tools)
    target = desk / "invoice-0423.pdf"
    target.unlink()
    os.symlink(outside / "keys.txt", target)
    assert (await call(tools, "delete_file", item=1)).text == NOT_YOURS
    assert (outside / "keys.txt").exists()


async def test_stale_items_folders_and_cancel(home):
    _, docs, desk, _ = home
    _, tools = make(home)
    assert (await call(tools, "delete_file", item=1)).text == NO_RESULT
    await found(tools, "notes")
    (desk / "notes.txt").unlink()
    (desk / "notes.txt").mkdir()  # the file became a folder after the search
    assert (await call(tools, "move_file", item=1, to="Documents")).text == ONLY_FILES
    await found(tools)
    assert tools["delete_file"].describe({"item": 4}) is None
    assert tools["delete_file"].precheck({"item": 4}) == NO_RESULT
    ctx = ToolContext()
    ctx.cancelled.set()
    assert (await tools["move_file"].run({"item": 1, "to": "Documents"}, ctx)).text == CANCELLED
    assert (desk / "invoice-0423.pdf").exists()


async def test_another_drive_is_refused(home, monkeypatch):
    _, tools = make(home)
    await found(tools)

    def exdev(src, dst):
        raise OSError(errno.EXDEV, "cross-device")

    monkeypatch.setattr(fm, "_rename_no_replace", exdev)
    assert (await call(tools, "move_file", item=1, to="Documents")).text == OTHER_DRIVE


async def test_a_cancelled_copy_leaves_no_part(home, monkeypatch):
    _, docs, desk, _ = home
    (desk / "big.bin").write_bytes(b"x" * (3 * fm.COPY_CHUNK))
    _, tools = make(home)
    await found(tools, "big")
    ctx = ToolContext()
    reads = 0

    def cancel_after_first():
        nonlocal reads
        reads += 1
        return reads > 1

    monkeypatch.setattr(ctx.cancelled, "is_set", cancel_after_first)
    result = await tools["copy_file"].run({"item": 1, "to": "Documents"}, ctx)
    assert not result.ok and result.text == CANCELLED and not (docs / "big.bin").exists()

