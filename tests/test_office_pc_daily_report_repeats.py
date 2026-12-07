"""Short office report (#2374): an incident marked "Repeat of" in the window shows up with why its guard missed.
Fixture incident files in tmp_path only."""

import datetime as dt
import pathlib
import sys

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))

import daily_report_repeats as rp  # noqa: E402

FIRST, LAST = dt.date(2026, 12, 3), dt.date(2026, 12, 4)
EARLIER = """### Runner broken (2026-11-22)

- **Root cause**: Docker stopped.
- **Guard**: `tests/test_office_pc_runner_guard_logs.py`
- **Repeat of**: none
"""
REPEAT = """### Runner broken again (2026-12-04)

- **Root cause**: Docker stopped after an update.
- **Guard**: runner guard log causes
- **Repeat of**: 210
- **Guard missed**: it only read jobs that failed in under 90 s, and these took “two” minutes each, so none counted.
"""


def write(folder, name, text):
    (folder / name).write_text(text, encoding="utf-8")


def test_a_repeat_in_the_window_shows_and_a_non_repeat_does_not(tmp_path):
    write(tmp_path, "210-2026-11-22-runner-broken.md", EARLIER)
    write(tmp_path, "260-2026-12-04-runner-broken-again.md", REPEAT)
    write(tmp_path, "261-2026-12-03-something-new.md", EARLIER.replace("2026-11-22", "2026-12-03"))
    assert rp.repeats(tmp_path, FIRST, LAST) == [
        "Repeat of incident 210: guard test_office_pc_runner_guard_logs.py missed: "
        "it only read jobs that failed in under 90 s, and these."]


def test_an_unpadded_number_finds_the_zero_padded_incident(tmp_path):
    write(tmp_path, "010-2026-11-22-runner-broken.md", EARLIER)
    write(tmp_path, "260-2026-12-04-again.md", "- **Repeat of**: 10\n- **Guard missed**: slow jobs\n")
    assert rp.repeats(tmp_path, FIRST, LAST) == [
        "Repeat of incident 010: guard test_office_pc_runner_guard_logs.py missed: slow jobs."]


def test_reason_is_plain_ascii(tmp_path):
    write(tmp_path, "260-2026-12-04-again.md", "- **Repeat of**: 210\n- **Guard missed**: “quoted” `code` é\n")
    assert rp.repeats(tmp_path, FIRST, LAST) == ["Repeat of incident 210: guard unnamed missed: quoted code."]


def test_a_repeat_outside_the_window_is_left_out(tmp_path):
    write(tmp_path, "260-2026-12-02-runner-broken-again.md", REPEAT)
    write(tmp_path, "262-2026-12-05-later.md", REPEAT)
    assert rp.repeats(tmp_path, FIRST, LAST) == []


def test_missing_earlier_incident_and_reason_still_show(tmp_path):
    write(tmp_path, "260-2026-12-03-again.md", "- **Repeat of**: #999\n")
    assert rp.repeats(tmp_path, FIRST, LAST) == ["Repeat of incident 999: guard unnamed missed: not written."]


def test_odd_file_names_and_unreadable_files_are_skipped(tmp_path):
    write(tmp_path, "notes.md", REPEAT)
    write(tmp_path, "260-2026-13-45-bad-date.md", REPEAT)
    (tmp_path / "261-2026-12-04-binary.md").write_bytes(b"\xff\xfe\x00bad")
    assert rp.repeats(tmp_path, FIRST, LAST) == []


def test_missing_folder_is_unknown(tmp_path):
    assert rp.repeats(tmp_path / "nope", FIRST, LAST) is None
