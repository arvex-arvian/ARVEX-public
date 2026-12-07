"""Office report by voice (#2374): speaks the saved short report. A fake file and a fixed clock, no network."""

import asyncio
import json
from datetime import datetime

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.office_report import NO_REPORT, OfficeReportSkill, report_text
from arvex.skills.office_status import OfficeStatusSkill

MADE = datetime(2026, 12, 4, 17, 0).timestamp()
LINES = ["10:00 to 17:00: 7 tickets ready to build.", "PRs merged: 3.", "Issues: none."]


def skill(tmp_path, monkeypatch, now=MADE + 60):
    monkeypatch.setenv("ARVEX_OFFICE_REPORT_FILE", str(tmp_path / "last.json"))
    s = OfficeReportSkill(clock=lambda: now)
    assert s.setup(SkillContext())
    return s


def save(tmp_path, data):
    (tmp_path / "last.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("said", ["ARVEX, office report", "office report", "read me the office report",
                                  "What's the latest office report?", "give me the office report please"])
def test_matches_office_report_asks(said, tmp_path, monkeypatch):
    assert skill(tmp_path, monkeypatch).match(said) == "report"


@pytest.mark.parametrize("said", ["how's the office", "office status", "office update",
                                  "write an office report about the merges", "report a problem"])
def test_leaves_other_asks_alone(said, tmp_path, monkeypatch):
    assert skill(tmp_path, monkeypatch).match(said) is None


def test_hows_the_office_stays_with_office_status():
    assert OfficeStatusSkill().match("how's the office") is not None
    assert OfficeStatusSkill().match("office report") is None


def test_fresh_report_is_spoken_without_the_link(tmp_path, monkeypatch):
    save(tmp_path, {"at": MADE, "window": "10:00 to 17:00", "lines": LINES})
    said = asyncio.run(skill(tmp_path, monkeypatch).run(SkillContext(), "report"))
    assert said == " ".join(LINES)
    assert "http" not in said


def test_no_report_yet(tmp_path, monkeypatch):
    assert asyncio.run(skill(tmp_path, monkeypatch).run(SkillContext(), "report")) == NO_REPORT


@pytest.mark.parametrize("raw", ["{broken", "[]", json.dumps({"at": MADE, "lines": "text"}),
                                 json.dumps({"lines": LINES}), json.dumps({"at": MADE, "lines": [1, "", "x" * 300]})])
def test_broken_or_odd_file_is_no_report(raw, tmp_path):
    save(tmp_path, raw)
    assert report_text(tmp_path / "last.json", MADE) == NO_REPORT


def test_old_report_says_when_it_was_made(tmp_path, monkeypatch):
    save(tmp_path, {"at": MADE, "lines": LINES})
    said = asyncio.run(skill(tmp_path, monkeypatch, now=MADE + 25 * 3600).run(SkillContext(), "report"))
    assert said == "This report is from 4 December at 17:00. " + " ".join(LINES)


@pytest.mark.parametrize("at", ["-Infinity", "-1e20"])
def test_out_of_range_time_is_no_report(at, tmp_path):
    save(tmp_path, f'{{"at": {at}, "lines": ["17:00 to 10:00: 7 tickets ready to build."]}}')
    assert report_text(tmp_path / "last.json", MADE) == NO_REPORT


def test_found_by_discovery():
    assert OfficeReportSkill in discover()
