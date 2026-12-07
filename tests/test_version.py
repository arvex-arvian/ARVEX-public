from pathlib import Path

from arvex import __version__
from scripts.release_notes import changelog_section, read_version

ROOT = Path(__file__).resolve().parent.parent


def test_package_version_matches_pyproject():
    assert __version__ == read_version((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_changelog_has_an_entry_for_the_version():
    # Without one, the publish workflow has no notes and the release never appears.
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert changelog_section(changelog, __version__)
