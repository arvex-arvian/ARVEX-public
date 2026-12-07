"""#2338: the daily summary's line for last night's full test run, from nightly_result.json. Fake files in tmp_path
and a fixed clock."""

import json
import pathlib
import sys
import time

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))

import daily_summary as ds  # noqa: E402
import daily_summary_nightly as dn  # noqa: E402

NOW = time.mktime((2026, 12, 2, 10, 0, 0, 0, 0, -1))  # 10am on the PC clock
AT = time.mktime((2026, 12, 2, 1, 26, 0, 0, 0, -1))  # the run finished at 1:26am
H = 3600


@pytest.mark.parametrize("result, line", [
    ({"at": AT, "passed": True, "jobs": 6, "ticket": None}, ("ok", "Last night's full run: passed at 01:26, 6 jobs.")),
    ({"at": AT, "passed": False, "jobs": 6, "ticket": 2340},
     ("done", "Last night's full run: failed at 01:26: ticket #2340 is first in the queue.")),
    ({"at": AT, "passed": False, "jobs": 6, "ticket": None},
     ("dilshan", "Last night's full run: failed at 01:26: needs Dilshan.")),
    ({"at": NOW - 25 * H, "passed": True, "jobs": 6, "ticket": None},
     ("dilshan", "Last night's full run: did not run: needs Dilshan.")),
    (None, ("unknown", "Last night's full run: unknown.")),
])
def test_each_state(result, line):
    assert dn.nightly_line(result, NOW) == line


@pytest.mark.parametrize("result", [
    {"at": "01:26", "passed": True}, {"at": AT, "passed": "yes"}, {"at": True, "passed": True},
    {"at": NOW + H, "passed": True},  # from the future: a wrong clock, not last night
    {"at": 0, "passed": True},  # Gitea left the finish time empty: not "did not run"
])
def test_odd_results_are_unknown(result):
    assert dn.nightly_line(result, NOW) == ("unknown", "Last night's full run: unknown.")


def test_odd_job_count_and_ticket_are_left_out():
    assert dn.nightly_line({"at": AT, "passed": True, "jobs": "6"}, NOW)[1] == "Last night's full run: passed at 01:26."
    assert dn.nightly_line({"at": AT, "passed": False, "ticket": -1}, NOW)[0] == "dilshan"


@pytest.mark.parametrize("text", ["{cut off", "[1, 2]", json.dumps({"at": AT, "passed": None})])
def test_an_odd_file_is_unknown_and_the_other_six_lines_still_print(tmp_path, text):
    paths = {k: tmp_path / v.name for k, v in ds.PATHS.items()}
    paths["nightly"].write_text(text, encoding="utf-8")
    lines = ds.build(NOW, paths, {})
    assert len(lines) == 7 and lines[6] == ("unknown", "Last night's full run: unknown.")


def test_the_summary_reads_the_file_the_guard_writes(tmp_path):
    import nightly_guard

    nightly_guard.check(lambda *a, **k: None, lambda line: None, lambda *a: None, newest=lambda: (4, 1, [], AT, 6),
                        state_file=tmp_path / "nightly_guard_state.json")
    lines = ds.build(NOW, {k: tmp_path / v.name for k, v in ds.PATHS.items()}, {})
    assert lines[6] == ("ok", "Last night's full run: passed at 01:26, 6 jobs.")
