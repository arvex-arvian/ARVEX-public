"""The autopilot's day summary (#980): today's runs from the log, counts and last results only."""

from datetime import date

from arvex.autopilot.summary import read_log, report_lines, runs_on, spoken_summary, summary_for

DAY = date(2026, 10, 28)
LOG = "\n".join([
    '{"time": "2026-10-28T07:00:00", "job": "sales_check", "result": "no new sales"}',
    '{"time": "2026-10-28T08:00:00", "job": "email_check", "result": "1 reply draft"}',
    '{"time": "2026-10-28T09:00:00", "job": "email_check", "result": "failed"}',
    '{"time": "2026-10-28T10:00:00", "job": "email_check", "result": "2 reply drafts"}',
    '{"time": "2026-10-28T11:00:00", "job": "gig_check", "result": "not built yet: gig finder"}',
    '{"time": "2026-10-27T23:00:00", "job": "short", "result": "1 Short script"}',
    "not json",
    '{"time": "bad", "job": "short", "result": "x"}',
])


def test_today_counts_runs_and_names_failures(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text(LOG, encoding="utf-8")
    assert summary_for(path, DAY) == (
        "Today the autopilot ran 4 jobs: the sales check once, no new sales; "
        "the email check 3 times, 2 reply drafts. Failed: the email check once.")


def test_no_log_and_no_runs(tmp_path):
    assert read_log(tmp_path / "missing.jsonl") == []
    assert spoken_summary([]) == "Today the autopilot hasn't run any jobs."
    assert spoken_summary([], today=False) == "That day the autopilot ran no jobs."


def test_not_built_skips_are_left_out(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text(LOG, encoding="utf-8")
    assert all(r["job"] != "gig_check" for r in runs_on(read_log(path), DAY))


def test_report_lines(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text(LOG, encoding="utf-8")
    lines = report_lines(runs_on(read_log(path), DAY), DAY)
    assert lines == ["Autopilot on 2026-10-28: 4 runs.",
                     "- the sales check: 1 run, last: no new sales",
                     "- the email check: 3 runs, 1 failed, last: 2 reply drafts"]


def test_report_lines_skip_broken_runs_and_trim_the_full_stop():
    runs = [{"job": "email_check", "result": "2 reply drafts."}, {"job": "email_check"}, {"result": "x"},
            {"job": None, "result": "y"}]
    assert report_lines(runs, DAY) == ["Autopilot on 2026-10-28: 1 run.",
                                       "- the email check: 1 run, last: 2 reply drafts"]
