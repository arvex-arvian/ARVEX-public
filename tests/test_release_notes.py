import pytest

from scripts.release_notes import NO_ENTRY, changelog_section, main, read_version

CHANGELOG = """# Changelog

## [0.0.2] - 2026-11-01

### Fixed
- The wake word works in a noisy room.

## [0.0.1] - 2026-10-25

### Added
- ARVEX answers out loud.
"""


def test_read_version():
    assert read_version('[project]\nname = "arvex"\nversion = "0.0.1"\n') == "0.0.1"


def test_read_version_missing():
    with pytest.raises(ValueError):
        read_version('[project]\nname = "arvex"\n')


def test_changelog_section_stops_at_the_next_entry():
    assert changelog_section(CHANGELOG, "0.0.2") == "### Fixed\n- The wake word works in a noisy room."
    assert changelog_section(CHANGELOG, "0.0.1") == "### Added\n- ARVEX answers out loud."


def test_changelog_section_missing():
    assert changelog_section(CHANGELOG, "0.1.0") == ""


def test_main_writes_the_notes(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text('version = "0.0.1"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    notes = tmp_path / "notes.md"
    assert main(["--root", str(tmp_path), "--notes", str(notes)]) == 0
    assert capsys.readouterr().out.strip() == "0.0.1"
    assert notes.read_text(encoding="utf-8") == "### Added\n- ARVEX answers out loud.\n"


def test_changelog_section_stops_at_any_heading():
    text = "## [0.0.1] - 2026-10-25\n- First.\n\n## Unreleased\n- Later.\n"
    assert changelog_section(text, "0.0.1") == "- First."


def test_main_without_an_entry(tmp_path):
    (tmp_path / "pyproject.toml").write_text('version = "0.1.0"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    assert main(["--root", str(tmp_path), "--notes", str(tmp_path / "notes.md")]) == NO_ENTRY


def test_main_without_a_changelog(tmp_path):
    (tmp_path / "pyproject.toml").write_text('version = "0.1.0"\n', encoding="utf-8")
    assert main(["--root", str(tmp_path), "--notes", str(tmp_path / "notes.md")]) == NO_ENTRY


def test_main_fails_without_a_version(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "arvex"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    with pytest.raises(ValueError):
        main(["--root", str(tmp_path), "--notes", str(tmp_path / "notes.md")])
