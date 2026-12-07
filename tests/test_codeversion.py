"""The commit this copy is on, read from .git with no git command (#1968). Fake .git folders in tmp_path."""

from __future__ import annotations

import pytest

from arvex.codeversion import disk_version

SHA = "2fa60729" + "0123456789abcdef0123456789abcdef"  # 40 hex characters
OTHER = "3b5ea6e5" + "fedcba9876543210fedcba9876543210"


def git(tmp_path, head: str, loose: dict[str, str] | None = None, packed: str | None = None):
    root = tmp_path / "copy"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text(head, encoding="utf-8")
    for ref, sha in (loose or {}).items():
        path = root / ".git" / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(sha + "\n", encoding="utf-8")
    if packed is not None:
        (root / ".git" / "packed-refs").write_text(packed, encoding="utf-8")
    return root


def test_a_branch_with_a_loose_ref(tmp_path):
    root = git(tmp_path, "ref: refs/heads/main\n", loose={"refs/heads/main": SHA})
    assert disk_version(root) == SHA[:12]


def test_a_branch_kept_in_packed_refs(tmp_path):
    packed = f"# pack-refs with: peeled fully-peeled sorted\n{OTHER} refs/heads/other\n{SHA} refs/heads/main\n"
    assert disk_version(git(tmp_path, "ref: refs/heads/main\n", packed=packed)) == SHA[:12]


def test_the_loose_ref_wins_over_an_older_packed_one(tmp_path):
    # git writes the newest sha as a loose ref after a pull; packed-refs keeps the old one until the next gc
    root = git(tmp_path, "ref: refs/heads/main\n", loose={"refs/heads/main": OTHER}, packed=f"{SHA} refs/heads/main\n")
    assert disk_version(root) == OTHER[:12]


def test_a_detached_head(tmp_path):
    assert disk_version(git(tmp_path, SHA + "\n")) == SHA[:12]


def test_an_update_changes_the_version(tmp_path):
    root = git(tmp_path, "ref: refs/heads/main\n", loose={"refs/heads/main": SHA})
    before = disk_version(root)
    (root / ".git" / "refs" / "heads" / "main").write_text(OTHER + "\n", encoding="utf-8")
    assert (before, disk_version(root)) == (SHA[:12], OTHER[:12])


@pytest.mark.parametrize("head, loose, packed", [
    ("ref: refs/heads/main\n", {}, None),  # the ref is nowhere: a checkout half done
    ("ref: refs/heads/main\n", {"refs/heads/main": "not a sha"}, None),
    ("ref: refs/heads/main\n", {}, f"{SHA} refs/heads/other\n"),
    ("ref: ../../outside\n", {}, None),  # never read outside .git
    ("ref: refs/../../outside\n", {}, None),
    ("garbage\n", {}, None),
    ("", {}, None),
])
def test_anything_odd_is_none(tmp_path, head, loose, packed):
    assert disk_version(git(tmp_path, head, loose=loose, packed=packed)) is None


def test_no_git_folder_is_none(tmp_path):
    assert disk_version(tmp_path) is None


def test_a_worktree_git_file_is_none(tmp_path):
    (tmp_path / ".git").write_text("gitdir: /somewhere/else\n", encoding="utf-8")
    assert disk_version(tmp_path) is None


def test_a_head_that_isnt_text_is_none(tmp_path):
    root = git(tmp_path, "")
    (root / ".git" / "HEAD").write_bytes(b"\xff\xfe\x00")
    assert disk_version(root) is None
