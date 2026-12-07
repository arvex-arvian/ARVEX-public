"""docs/office-runbook.d fragments build docs/office-runbook.md (#1635)."""

import pytest

from scripts import build_runbook as br


def repo(tmp_path, incidents=None, **files):
    folder = tmp_path / "docs" / "office-runbook.d"
    (folder / "incidents").mkdir(parents=True)
    for name, text in files.items():
        (folder / name).write_bytes(text.encode("utf-8"))
    for name, text in (incidents or {}).items():
        (folder / "incidents" / name).write_bytes(text.encode("utf-8"))
    return tmp_path


def small(tmp_path):
    return repo(
        tmp_path,
        incidents={"020-2026-10-01-b.md": "### B\n\n", "010-2026-11-01-a.md": "### A\n\n"},
        **{
            "100-adding.md": "## Adding\n",
            "090-incidents.md": "## Incidents\n\n",
            "000-intro.md": "# Runbook\n\n",
            "README.md": "# how to\n",
        },
    )


def test_the_committed_runbook_matches_the_fragments():
    assert not br.stale(), "run python scripts/build_runbook.py and commit the result"


def test_sections_join_in_name_order_with_incidents_after_090_and_readme_skipped(tmp_path):
    built = br.build(small(tmp_path))
    assert built == br.NOTE + b"# Runbook\n\n## Incidents\n\n### A\n\n### B\n\n## Adding\n"


def test_check_fails_when_the_runbook_is_stale(tmp_path, monkeypatch, capsys):
    root = small(tmp_path)
    (root / "docs" / "office-runbook.md").write_bytes(b"# Old\n")
    assert br.stale(root)
    monkeypatch.setattr(br, "ROOT", root)
    assert br.main(["--check"]) == 1
    assert "office-runbook.md is out of date" in capsys.readouterr().err


def test_building_writes_the_page_and_check_then_passes(tmp_path, monkeypatch):
    root = small(tmp_path)
    assert br.stale(root), "a missing page counts as stale"
    monkeypatch.setattr(br, "ROOT", root)
    assert br.main([]) == 0
    assert br.main(["--check"]) == 0


@pytest.mark.parametrize(
    "where, name, text, message",
    [
        ("", "notes.md", "x\n", "name must look like 010-topic.md"),
        ("", "desktop.ini", "x\n", "unexpected file"),
        ("", "010-Topic.md", "x\n", "name must look like 010-topic.md"),
        ("", "010-a.md", "x", "must end with a newline"),
        ("", "010-a.md", "x\r\n", "LF line ends"),
        ("incidents", "200-what-happened.md", "### X\n", "name must look like 200-2026-11-18"),
        ("incidents", "2026-11-18-x.md", "### X\n", "name must look like 200-2026-11-18"),
        ("incidents", "200-2026-11-18-x.md", "### X", "must end with a newline"),
    ],
)
def test_bad_fragments_stop_the_build(tmp_path, monkeypatch, capsys, where, name, text, message):
    root = small(tmp_path)
    (root / "docs" / "office-runbook.d" / where / name).write_bytes(text.encode("utf-8"))
    with pytest.raises(br.FragmentError, match=message):
        br.build(root)
    monkeypatch.setattr(br, "ROOT", root)
    assert br.main(["--check"]) == 1
    assert message in capsys.readouterr().err


def test_a_missing_incidents_anchor_or_folder_stops_the_build(tmp_path):
    root = repo(tmp_path, **{"000-intro.md": "# Runbook\n"})
    with pytest.raises(br.FragmentError, match="090-incidents.md is missing"):
        br.build(root)
    (root / "docs" / "office-runbook.d" / "incidents").rmdir()
    (root / "docs" / "office-runbook.d" / "090-incidents.md").write_bytes(b"## Incidents\n")
    with pytest.raises(br.FragmentError, match="incidents/ is missing"):
        br.build(root)


def test_each_fragment_is_at_most_200_lines():
    for path in (br.ROOT / br.FRAGMENTS).rglob("*.md"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 200, path.name


def test_the_incident_files_alone_fill_the_page_between_090_and_100_in_order():
    folder = br.ROOT / br.FRAGMENTS
    files = sorted((folder / br.INCIDENTS).iterdir())
    assert len(files) >= 19
    built = br.build()
    anchor = (folder / br.INCIDENTS_AFTER).read_bytes()
    start = built.index(anchor) + len(anchor)
    end = built.index((folder / "100-adding-an-incident.md").read_bytes(), start)
    assert built[start:end] == b"".join(p.read_bytes() for p in files)


def test_the_built_page_merges_by_union_so_two_new_fragments_do_not_conflict():
    # Two PRs that each add an incident both insert above "## Adding an incident" (#1800 review).
    lines = (br.ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    page = next(line.split() for line in lines if line.split()[:1] == [br.TARGET])
    assert "merge=union" in page
