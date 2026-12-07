""""Report a problem" (#1099 point 2): the last 2 minutes of the log, with the phone's lines, saved on the PC."""
import asyncio
from datetime import datetime
from pathlib import Path

import pytest

from arvex import problem_report
from arvex.skills.report_problem import ReportProblemSkill

NOW = datetime(2026, 11, 27, 10, 5, 0)
LOG = """\
2026-11-27 10:01:00,001 INFO  arvex.assistant: too old, more than 2 minutes before
2026-11-27 10:03:05,100 INFO  arvex.phone: [phone] audio play start (phone 10.03.05.090)
2026-11-27 10:03:06,200 WARNING arvex.phone: [phone] audio interrupted audio-session (phone 10.03.06.150)
2026-11-27 10:03:07,000 ERROR arvex.tts: Voice failed
Traceback (most recent call last):
  File "x.py", line 1, in <module>
ValueError: boom
2026-11-27 10:04:59,999 INFO  arvex.assistant: Reply finished
2026-11-27 10:07:00,000 INFO  arvex.assistant: from the future, after the ask
"""


@pytest.fixture
def log_file(tmp_path: Path) -> Path:
    path = tmp_path / "arvex.log"
    path.write_text(LOG, encoding="utf-8")
    return path


def test_window_keeps_the_last_two_minutes_and_tracebacks():
    kept = problem_report.window(LOG.splitlines(), NOW)
    assert kept[0].endswith("audio play start (phone 10.03.05.090)")
    assert "ValueError: boom" in kept
    assert kept[-1].endswith("Reply finished")
    assert not any("too old" in line or "future" in line for line in kept)


def test_save_writes_three_files(log_file: Path, tmp_path: Path):
    report = problem_report.save(log_file, tmp_path / "reports", NOW)
    assert report.folder.name == "20261127-100500"
    assert (report.lines, report.phone_events, report.warnings, report.errors) == (7, 2, 1, 1)
    assert (report.folder / "arvex.log").read_text(encoding="utf-8").count("\n") == 7
    phone = (report.folder / "phone-events.txt").read_text(encoding="utf-8").splitlines()
    assert len(phone) == 2 and all("[phone]" in line for line in phone)
    summary = (report.folder / "summary.txt").read_text(encoding="utf-8")
    assert "Phone events: 2" in summary and "Errors: 1" in summary and "last 120 s" in summary


def test_save_twice_in_one_second_makes_two_folders(log_file: Path, tmp_path: Path):
    first = problem_report.save(log_file, tmp_path / "r", NOW)
    second = problem_report.save(log_file, tmp_path / "r", NOW)
    assert first.folder != second.folder and second.folder.name.endswith("-2")


def test_only_the_newest_reports_are_kept(log_file: Path, tmp_path: Path):
    root = tmp_path / "r"
    for minute in range(5):
        problem_report.save(log_file, root, NOW.replace(minute=minute), keep=3)
    assert sorted(p.name for p in root.iterdir()) == ["20261127-100200", "20261127-100300", "20261127-100400"]


def test_missing_log_still_saves_an_empty_report(tmp_path: Path):
    report = problem_report.save(tmp_path / "none.log", tmp_path / "r", NOW)
    assert report.lines == 0 and (report.folder / "summary.txt").is_file()


def test_a_window_split_by_rotation_reads_the_older_file_first(tmp_path: Path):
    lines = LOG.splitlines()
    (tmp_path / "arvex.log.1").write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")
    (tmp_path / "arvex.log").write_text("\n".join(lines[3:]) + "\n", encoding="utf-8")
    report = problem_report.save(tmp_path / "arvex.log", tmp_path / "r", NOW)
    assert (report.lines, report.phone_events, report.warnings, report.errors) == (7, 2, 1, 1)
    saved = (report.folder / "arvex.log").read_text(encoding="utf-8").splitlines()
    assert saved[0].endswith("audio play start (phone 10.03.05.090)")
    assert "Cut short" not in (report.folder / "summary.txt").read_text(encoding="utf-8")


def test_the_rotated_file_is_skipped_when_the_current_one_covers_the_window(log_file: Path, tmp_path: Path):
    (tmp_path / "arvex.log.1").write_text("2026-11-27 10:04:00,000 INFO  arvex.x: stale copy\n", encoding="utf-8")
    report = problem_report.save(log_file, tmp_path / "r", NOW)
    assert "stale copy" not in (report.folder / "arvex.log").read_text(encoding="utf-8")


def test_summary_says_when_the_log_starts_inside_the_window(tmp_path: Path):
    path = tmp_path / "arvex.log"
    path.write_text("\n".join(LOG.splitlines()[3:]) + "\n", encoding="utf-8")  # starts at 10:03:07, no .1
    report = problem_report.save(path, tmp_path / "r", NOW)
    summary = (report.folder / "summary.txt").read_text(encoding="utf-8")
    assert "Cut short: the log starts at 2026-11-27 10:03:07" in summary


def test_summary_says_when_there_is_no_log(tmp_path: Path):
    report = problem_report.save(tmp_path / "none.log", tmp_path / "r", NOW)
    assert "Cut short: no log lines" in (report.folder / "summary.txt").read_text(encoding="utf-8")


def test_a_folder_made_between_the_check_and_mkdir_gets_the_next_name(log_file: Path, tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "r"
    real_mkdir = Path.mkdir

    def racing_mkdir(self: Path, *args, **kwargs):
        if self.name == "20261127-100500":  # the other ask won the same second
            real_mkdir(self)
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", racing_mkdir)
    assert problem_report.save(log_file, root, NOW).folder.name == "20261127-100500-2"


def test_a_long_log_reads_only_its_tail(tmp_path: Path):
    path = tmp_path / "big.log"
    path.write_text("x" * 5000 + "\n" + LOG, encoding="utf-8")
    assert problem_report._tail(path, size=len(LOG) + 10)[0].startswith("2026-11-27 10:01:00")


@pytest.mark.parametrize("said", ["report a problem", "ARVEX, report a problem.", "save this problem",
                                  "report an issue", "report the issue", "something went wrong, report it",
                                  "something's wrong", "can you report a problem for me please"])
def test_matches(said: str):
    assert ReportProblemSkill().match(said) == "report"


@pytest.mark.parametrize("said", ["report a bug", "file a bug captions flicker", "report the weather",
                                  "something went wrong with my car", "problem"])
def test_does_not_match(said: str):
    assert ReportProblemSkill().match(said) is None


def test_run_saves_and_says_so(log_file: Path, tmp_path: Path):
    skill = ReportProblemSkill(log_path=lambda: log_file, reports_root=tmp_path / "r")
    assert asyncio.run(skill.run(None, "report")) == "Saved. I'll look at it."
    assert len(list((tmp_path / "r").iterdir())) == 1


def test_run_answers_when_saving_fails(tmp_path: Path):
    def broken(*_args):
        raise OSError("disk full")

    skill = ReportProblemSkill(log_path=lambda: tmp_path / "x.log", reports_root=tmp_path, save=broken)
    assert asyncio.run(skill.run(None, "report")) == "I couldn't save the report."


def test_guests_cannot_ask():
    assert ReportProblemSkill.guest_ok is False
