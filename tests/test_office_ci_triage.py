"""CI triage, the first office job on the local brain (#1100). Rules first; a fake local model; no network."""

import json

from scripts import office_ci_triage as ct
from scripts import office_local_brain as olb

PYTEST = """
tests/test_notes.py ...F..
=========================== short test summary info ============================
FAILED tests/test_notes.py::test_kill_switch - AssertionError: condition not met in time
FAILED tests/test_levels.py::test_frames - AssertionError: assert 105 <= 6
ERROR tests/test_update.py::test_merge - PermissionError: [WinError 32] in use
================= 2 failed, 4627 passed, 1 error in 461.94s ==================
"""


def test_pytest_failures_are_read_without_any_model():
    out = ct.rules(PYTEST)
    assert out.startswith("CI-TRIAGE: 3 test(s) failed: tests/test_notes.py::test_kill_switch")
    assert "AssertionError x2" in out and "PermissionError x1" in out
    assert "Summary: 2 failed, 4627 passed, 1 error in 461.94s" in out


def test_ruff_and_timeouts():
    assert ct.rules("arvex/x.py:12:5: F401 `os` imported but unused\n").startswith("CI-TRIAGE: ruff: 1 problem(s)")
    assert "ran out of time" in ct.rules("##[error] context deadline exceeded\n")
    assert ct.rules("all good\n") is None


def stamped(text: str) -> str:
    """The text as Gitea's actions/jobs/{id}/logs API returns it: a time stamp on every line, CRLF line ends."""
    return "".join(f"2026-11-27T06:12:01.1234567Z {line}\r\n" for line in text.splitlines())


def test_a_real_gitea_job_log_with_time_stamps_and_colours_is_read():
    out = ct.rules(stamped(PYTEST.replace("FAILED", "\x1b[31mFAILED\x1b[0m")))
    assert out.startswith("CI-TRIAGE: 3 test(s) failed: tests/test_notes.py::test_kill_switch, ")
    assert "Summary: 2 failed, 4627 passed, 1 error in 461.94s" in out


def test_ruff_default_output_names_the_file_and_code():
    log = stamped("F401 [*] `os` imported but unused\n --> arvex/x.py:1:8\n  |\n1 | import os\n\nFound 1 error.")
    assert ct.rules(log) == "CI-TRIAGE: ruff: 1 problem(s), first in arvex/x.py (F401)"


def test_a_parametrized_id_with_spaces_and_a_bare_assert():
    out = ct.rules("FAILED tests/t.py::test_x[a b] - assert 105 <= 6\nFAILED tests/t.py::test_y - oops, it broke\n")
    assert "2 test(s) failed: tests/t.py::test_x[a b], tests/t.py::test_y" in out
    assert "Errors: AssertionError x1, other x1" in out


def test_many_failures_a_timeout_and_a_bare_summary():
    many = "".join(f"FAILED tests/t.py::test_{n} - AssertionError\n" for n in range(10))
    out = ct.rules(many + "##[error] context deadline exceeded\n")
    assert "10 test(s) failed: " in out and out.splitlines()[0].endswith("tests/t.py::test_7 and 2 more")
    assert "AssertionError x10" in out and out.splitlines()[-1] == "the job ran out of time (a hang or a busy runner)"
    assert ct.rules("==== 1 failed, 3 passed in 2.0s ====\n") is None  # no test named: the model or Claude reads it


def test_an_unclear_log_goes_to_the_local_brain_only_when_switched_on(tmp_path):
    asked = []

    def ask(system, prompt, check):
        asked.append(prompt)
        text = "CI-TRIAGE: pip install failed: no wheel for eng_to_ipa"
        return olb.Answer(text if check(text) else None, "ok")

    log = "Collecting eng_to_ipa\nERROR: Could not build wheels\n"
    out = ct.triage(log, "off", ask=ask, record_to=tmp_path / "lb.jsonl")
    assert out.endswith("Claude should read it.") and asked == []
    out = ct.triage(log, "on", ask=ask, record_to=tmp_path / "lb.jsonl")
    assert out == "CI-TRIAGE: pip install failed: no wheel for eng_to_ipa" and len(asked) == 1


def test_a_bad_local_answer_is_never_used(tmp_path):
    def ask(system, prompt, check):
        text = "Sure! The build broke."
        return olb.Answer(text if check(text) else None, "answer failed the format check")

    assert ct.triage("weird crash\n", "on", ask=ask).endswith("Claude should read it.")


def test_a_long_or_many_line_local_answer_fails_the_format_check():
    assert ct._looks_right("CI-TRIAGE: pip failed\nno wheel\nfix the pin")
    assert not ct._looks_right("CI-TRIAGE: pip failed\n1\n2\n3")
    assert not ct._looks_right("CI-TRIAGE: " + "x" * 1200)


def test_every_run_is_logged_and_the_usage_adds_up(tmp_path):
    log = tmp_path / "lb.jsonl"
    ct.triage(PYTEST, "off", record_to=log)  # rules: saved even with the local brain off
    ct.triage("weird crash\n", "off", record_to=log)  # nothing found, local brain off: Claude
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert [r["ran"] for r in rows] == ["rules", "claude"]
    saved = olb.LOCAL_KINDS["ci-triage"]
    assert ct.usage(log) == {"ci-triage": {"rules": 1, "local": 0, "claude": 1, "saved_tokens": saved}}
    assert ct.usage(tmp_path / "missing.jsonl") == {}


def test_usage_skips_rows_that_are_not_objects_or_numbers(tmp_path):
    log = tmp_path / "lb.jsonl"
    good = '{"kind": "ci-triage", "ran": "local", "saved_tokens": 9}'
    bad = ["null", "[]", "3", "{", '{"kind": "x", "saved_tokens": "lots"}']
    log.write_text("\n".join([*bad, good]), encoding="utf-8")
    assert ct.usage(log) == {"ci-triage": {"rules": 0, "local": 1, "claude": 0, "saved_tokens": 9}}


def test_the_command(tmp_path, capsys, monkeypatch):
    path = tmp_path / "job.log"
    path.write_text(PYTEST, encoding="utf-8")
    monkeypatch.setenv("OFFICE_LOCAL_BRAIN_LOG", str(tmp_path / "lb.jsonl"))
    assert ct.main([str(path)]) == 0 and capsys.readouterr().out.startswith("CI-TRIAGE: 3 test(s)")
    assert ct.main(["--usage", str(tmp_path / "lb.jsonl")]) == 0 and '"ci-triage"' in capsys.readouterr().out


def test_the_command_writes_no_log_unless_asked_and_a_missing_file_is_one_line(tmp_path, capsys, monkeypatch):
    path = tmp_path / "job.log"
    path.write_text(PYTEST, encoding="utf-8")
    monkeypatch.delenv("OFFICE_LOCAL_BRAIN_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    assert ct.main([str(path)]) == 0 and sorted(p.name for p in tmp_path.iterdir()) == ["job.log"]
    capsys.readouterr()
    assert ct.main([str(tmp_path / "gone.log")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("office_ci_triage: can't read ") and len(err.splitlines()) == 1
