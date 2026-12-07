"""Changelog fragments (#941): PRs add changelog.d files; the release build applies them."""

import subprocess

import pytest

from scripts import changelog_fragments as cf

CHANGELOG = "# Changelog\n\nIntro.\n\n## [Unreleased]\n\n## [0.0.11] - 2026-10-27\n\n### Added\n- Old.\n"
README = ("# ARVEX\n\n## What ARVEX can do\n\nIntro line.\n\n- **Talk:** wake it and ask.\n"
          "- **Your PC:** volume and lock.\n\n## Setup\n\n- **Not a feature:** stays.\n")


def repo(tmp_path, **fragments):
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d" / "README.md").write_text("# How to\n", encoding="utf-8")
    for name, text in fragments.items():
        (tmp_path / "changelog.d" / f"{name}.md").write_text(text, encoding="utf-8")
    return tmp_path


def test_changelog_lines_go_under_unreleased_by_section(tmp_path):
    root = repo(tmp_path, a="## Added\n- **One.** First.\n", b="## Fixed\n- Two.\n\n## Added\n- **Three.** Third.\n")
    changelog, _ = cf.build(root)
    unreleased = changelog.split("## [Unreleased]\n", 1)[1].split("## [0.0.11]")[0]
    assert unreleased == "\n### Added\n- **One.** First.\n- **Three.** Third.\n\n### Fixed\n- Two.\n\n"
    assert changelog.endswith("### Added\n- Old.\n")


def test_lines_join_a_part_unreleased_already_has(tmp_path):
    root = repo(tmp_path, a="## Added\n- New.\n")
    earlier = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Added\n- Earlier.\n")
    (root / "CHANGELOG.md").write_text(earlier, encoding="utf-8")
    changelog, _ = cf.build(root)
    assert "## [Unreleased]\n\n### Added\n- Earlier.\n- New.\n\n## [0.0.11]" in changelog


def test_a_readme_bullet_replaces_the_one_with_its_label(tmp_path):
    root = repo(tmp_path, a="## README\n- **Your PC:** volume, lock and screens.\n")
    _, readme = cf.build(root)
    assert "- **Your PC:** volume, lock and screens." in readme
    assert "volume and lock." not in readme
    assert readme.count("**Your PC:**") == 1


def test_a_new_readme_bullet_goes_at_the_end_of_the_list(tmp_path):
    root = repo(tmp_path, a="## Added\n- New.\n\n## README\n- **Briefing:** \"good morning\" gives the day.\n")
    _, readme = cf.build(root)
    lines = readme.split("\n")
    new = lines.index('- **Briefing:** "good morning" gives the day.')
    assert new == lines.index("- **Your PC:** volume and lock.") + 1
    assert "- **Not a feature:** stays." in readme


def test_two_fragments_changing_one_bullet_stop_the_build(tmp_path):
    root = repo(tmp_path, a="## README\n- **Talk:** one.\n", b="## README\n- **Talk:** two.\n")
    with pytest.raises(cf.FragmentError, match="both change the README 'Talk' bullet"):
        cf.build(root)


@pytest.mark.parametrize("text, why", [
    ("## Notes\n- x\n", "unknown part"),
    ("## README\nnot a bullet\n", "one bullet"),
    ("just text\n", "no changelog lines"),
])
def test_a_bad_fragment_says_what_is_wrong(tmp_path, text, why):
    root = repo(tmp_path, a=text)
    with pytest.raises(cf.FragmentError, match=why):
        cf.build(root)


def test_build_writes_both_files_and_removes_the_fragments(tmp_path, monkeypatch):
    root = repo(tmp_path, a="## Added\n- New.\n")
    monkeypatch.setattr(cf, "ROOT", root)
    assert cf.main(["--build"]) == 0
    assert "### Added\n- New." in (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert [p.name for p in (root / "changelog.d").iterdir()] == ["README.md"]


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


@pytest.fixture
def pr(tmp_path, monkeypatch):
    root = repo(tmp_path)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "feature/x")
    monkeypatch.setattr(cf, "ROOT", root)
    monkeypatch.delenv("GITHUB_HEAD_REF", raising=False)
    return root


def commit(root, path, text):
    (root / path).write_text(text, encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-qm", "change")


def test_check_passes_a_pr_with_a_fragment(pr):
    commit(pr, "changelog.d/941.md", "## Added\n- New.\n")
    assert cf.check("main") == []


def test_check_fails_a_pr_that_edits_the_changelog(pr):
    commit(pr, "CHANGELOG.md", CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n- Sneaky.\n"))
    assert any("CHANGELOG.md is edited directly" in p for p in cf.check("main"))


def test_check_fails_a_pr_that_edits_the_feature_bullets_but_not_other_readme_text(pr):
    commit(pr, "README.md", README.replace("Intro line.", "A better intro."))
    assert cf.check("main") == []
    commit(pr, "README.md", README.replace("volume and lock", "volume, lock and more"))
    assert any("bullets are edited directly" in p for p in cf.check("main"))


def test_check_passes_bullets_moved_into_groups_but_not_a_changed_word(pr):
    grouped = README.replace("- **Talk:** wake it and ask.\n- **Your PC:** volume and lock.\n",
                             "<details>\n<summary><b>💻 Your PC</b>: \"open Chrome\"</summary>\n\n"
                             "- **Your PC:** volume and lock.\n- **Talk:** wake it and ask.\n\n</details>\n")
    commit(pr, "README.md", grouped)
    assert cf.check("main") == []
    commit(pr, "README.md", grouped.replace("wake it and ask", "wake it and ask it"))
    assert any("bullets are edited directly" in p for p in cf.check("main"))


def test_check_warns_but_passes_a_new_bullet_in_a_group_readme_does_not_have(pr, capsys):
    commit(pr, "README.md", README.replace("- **Talk:**", "<details>\n<summary><b>💻 Your PC</b></summary>\n\n"
                                                        "- **Talk:**").replace("lock.\n", "lock.\n\n</details>\n"))
    commit(pr, "changelog.d/77.md", "## README\ncategory: Money\n- **Sales:** count them.\n")
    assert cf.check("main") == []
    assert "::warning::77.md: README.md has no group called 'Money'" in capsys.readouterr().out


def test_release_branches_may_edit_them(pr, monkeypatch):
    commit(pr, "CHANGELOG.md", CHANGELOG + "- Release.\n")
    monkeypatch.setenv("GITHUB_HEAD_REF", "release/0.1.0")
    assert cf.check("main") == []


def test_a_branch_started_before_fragments_is_not_checked(tmp_path, monkeypatch):
    root = repo(tmp_path)
    (root / "changelog.d" / "README.md").unlink()
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-qm", "before #941")
    git(root, "checkout", "-qb", "feature/old")
    monkeypatch.setattr(cf, "ROOT", root)
    commit(root, "CHANGELOG.md", CHANGELOG + "- Old style.\n")
    assert cf.check("main") == []
