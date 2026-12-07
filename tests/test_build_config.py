"""config.d fragments build .env.example and docs/CONFIGURATION.md (#1629)."""

import pytest

from scripts import build_config as bc


def repo(tmp_path, **files):
    folder = tmp_path / "config.d"
    folder.mkdir()
    for name, text in files.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    return tmp_path


def test_the_committed_files_match_the_fragments():
    assert bc.stale() == [], "run python scripts/build_config.py and commit the result"


def test_check_fails_when_a_built_file_is_stale(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, **{"010-a.env": "A=1\n", "010-a.md": "# A\n"})
    (root / "docs").mkdir()
    (root / ".env.example").write_bytes(b"A=1\n")
    (root / "docs" / "CONFIGURATION.md").write_bytes(b"# Old\n")
    assert bc.stale(root) == ["docs/CONFIGURATION.md"]
    monkeypatch.setattr(bc, "ROOT", root)
    assert bc.main(["--check"]) == 1
    assert "CONFIGURATION.md is out of date" in capsys.readouterr().err


def test_a_missing_built_file_is_stale(tmp_path):
    root = repo(tmp_path, **{"010-a.env": "A=1\n"})
    assert ".env.example" in bc.stale(root)


def test_fragments_join_in_name_order_and_readme_is_skipped(tmp_path):
    root = repo(
        tmp_path,
        **{"020-b.env": "B=2\n", "010-a.env": "A=1\n\n", "README.md": "# how to\n", "010-a.md": "# A\n"},
    )
    built = bc.build(root)
    assert built[".env.example"] == b"A=1\n\nB=2\n"
    assert built["docs/CONFIGURATION.md"] == b"# A\n"


@pytest.mark.parametrize(
    "name, text, message",
    [
        ("notes.env", "A=1\n", "name must look like"),
        ("010-a.env", "A=1", "must end with a newline"),
        ("010-a.env", "A=1\r\n", "LF line ends"),
    ],
)
def test_bad_fragments_stop_the_build(tmp_path, name, text, message):
    root = repo(tmp_path, **{name: text})
    with pytest.raises(bc.FragmentError, match=message):
        bc.build(root)


def test_the_api_key_stays_blank_in_the_built_example():
    lines = bc.build()[".env.example"].decode("utf-8").splitlines()
    assert "ANTHROPIC_API_KEY=" in lines
    assert not [x for x in lines if x.startswith("ANTHROPIC_API_KEY=") and x != "ANTHROPIC_API_KEY="]


def test_each_fragment_is_small():
    for path in (bc.ROOT / bc.FRAGMENTS).glob("*.*"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 300, path.name
