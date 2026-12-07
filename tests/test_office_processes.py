"""Office processes guard (#1478): every workflow has a row in the runbook's "Office processes" table."""

import pathlib

import pytest

ROOT = pathlib.Path(__file__).parents[1]
RUNBOOK = (ROOT / "docs" / "office-runbook.md").read_text(encoding="utf-8")
WORKFLOWS = sorted(p.name for p in (ROOT / ".github" / "workflows").glob("*.yml"))


def table_rows(text: str) -> list[list[str]]:
    """The cell lists of the "Office processes" table, header and divider left out."""
    start = text.index("## Office processes")
    end = text.find("\n## ", start + 1)
    rows = []
    for line in text[start:end if end != -1 else None].splitlines():
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[2:]


def test_the_table_is_found_and_is_not_empty():
    assert len(table_rows(RUNBOOK)) >= len(WORKFLOWS)


@pytest.mark.parametrize("name", WORKFLOWS)
def test_every_workflow_has_a_row(name):
    assert any(f"`{name}`" in row[0] for row in table_rows(RUNBOOK)), f"{name} has no row in Office processes"


def test_no_cell_is_blank_and_every_row_has_five_cells():
    for row in table_rows(RUNBOOK):
        assert len(row) == 5 and all(row), row


def test_an_unknown_answer_names_a_ticket():
    for row in table_rows(RUNBOOK):
        for cell in row:
            if "unknown" in cell.lower():
                assert "unknown, ticket #" in cell, row


def test_a_workflow_missing_from_the_table_is_caught():
    text = RUNBOOK.replace("`ci.yml`", "`gone.yml`")
    assert not any("`ci.yml`" in row[0] for row in table_rows(text))
