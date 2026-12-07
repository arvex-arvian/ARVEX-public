"""Daily reports stay out of the shared Index in dilshans-requests/README.md (#1934, step 4).

Three daily-report PRs once each added a line at the same spot in the Index and clashed with
main. Reports now only add their files to daily-reports/; the folder and the HQ Reports card
list them. This test catches a report PR that adds an Index line again, before review.
"""
import re
from pathlib import Path

README = Path(__file__).parent.parent / "dilshans-requests" / "README.md"
_LINK = re.compile(r"\]\(\s*(?:\./)?(?:dilshans-requests/)?daily-reports/", re.IGNORECASE)


def index_lines(text: str) -> list[str]:
    """The lines under '## Index', up to the next '## ' heading."""
    out, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == "## Index"
            continue
        if inside:
            out.append(line)
    return out


def daily_report_links(text: str) -> list[str]:
    return [line for line in index_lines(text) if _LINK.search(line)]


def test_index_has_no_daily_report_lines():
    assert daily_report_links(README.read_text(encoding="utf-8")) == []


def test_index_still_lists_the_other_requests():
    lines = [line for line in index_lines(README.read_text(encoding="utf-8")) if line.startswith("- ")]
    assert any("](usage-savings/" in line for line in lines)
    assert any("](earning/" in line for line in lines)


def test_folder_row_says_where_daily_reports_are():
    row = next(line for line in README.read_text(encoding="utf-8").splitlines()
               if line.startswith("| [daily-reports/]"))
    assert "not listed in the Index" in row and "HQ Reports card" in row


def test_a_report_line_in_the_index_is_caught():
    text = ("# Dilshan's requests\n| [daily-reports/](daily-reports/) | x |\n## Index\n"
            "- 2026-10-26: [Cut usage](usage-savings/a/README.md)\n"
            "- 2026-11-23: [Daily report](daily-reports/2026-11-23-arvex-report.md)\n"
            "- 2026-11-24: [Daily report](./daily-reports/2026-11-24-arvex-report.html)\n"
            "- 2026-11-25: [Daily report](dilshans-requests/daily-reports/2026-11-25-arvex-report.md)\n")
    assert [line[2:12] for line in daily_report_links(text)] == ["2026-11-23", "2026-11-24", "2026-11-25"]


def test_daily_report_links_outside_the_index_are_ignored():
    text = ("| [daily-reports/](daily-reports/) | x |\n## Index\n- [a](earning/a.md)\n"
            "## Later\n- [b](daily-reports/b.md)\n")
    assert daily_report_links(text) == []
