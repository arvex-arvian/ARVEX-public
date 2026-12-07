"""The daily repo backup: a verified bundle, the last N kept, nothing else in the folder touched."""

import shutil
import subprocess
from datetime import datetime

import pytest

from scripts import backup_repo as br

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def test_old_bundles_keep_the_newest_and_ignore_other_files(tmp_path):
    for day in range(1, 10):
        (tmp_path / br.bundle_name(datetime(2026, 10, day, 3, 0))).write_text("x")
    (tmp_path / "notes.txt").write_text("mine")
    old = br.old_bundles(tmp_path, 7)
    assert [p.name for p in old] == ["arvex-2026-10-01-0300.bundle", "arvex-2026-10-02-0300.bundle"]


@needs_git
def test_backup_writes_a_cloneable_bundle_and_prunes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("hello")
    subprocess.run([*git, "add", "a.txt"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "first"], check=True)
    dest = tmp_path / "backups"
    dest.mkdir()
    (dest / br.bundle_name(datetime(2026, 10, 1, 3, 0))).write_text("old")
    target = br.backup(repo, dest, keep=1, now=datetime(2026, 10, 28, 3, 0))
    assert [p.name for p in dest.iterdir()] == [target.name]
    subprocess.run(["git", "clone", "-q", str(target), str(tmp_path / "copy")], check=True)
    assert (tmp_path / "copy" / "a.txt").read_text() == "hello"


@needs_git
def test_a_failed_verify_leaves_no_partial_file(tmp_path, monkeypatch):
    real = subprocess.run

    def fake(cmd, **kw):
        if "verify" in cmd:
            raise subprocess.CalledProcessError(1, cmd, stderr="bad bundle")
        return real(cmd, **kw)

    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("x")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "add", "a.txt"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "c"], check=True)
    monkeypatch.setattr(br.subprocess, "run", fake)
    with pytest.raises(subprocess.CalledProcessError):
        br.backup(repo, tmp_path / "b", keep=7, now=datetime(2026, 10, 28, 3, 0))
    assert list((tmp_path / "b").iterdir()) == []


@needs_git
def test_a_failed_backup_keeps_the_old_bundles(tmp_path):
    dest = tmp_path / "backups"
    dest.mkdir()
    old = dest / br.bundle_name(datetime(2026, 10, 1, 3, 0))
    old.write_text("old")
    assert br.main(["--repo", str(tmp_path / "not-a-repo"), "--dest", str(dest), "--keep", "1"]) == 1
    assert old.exists()
