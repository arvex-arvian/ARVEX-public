"""#2342: a sent-back PR parked on purpose (`blocked`, `waiting-on-dilshan`) does not keep the page red.

No network, no Gitea: `pr_problems` only reads the PR list it is given.
"""

import importlib.util
import pathlib
import time

import pytest

spec = importlib.util.spec_from_file_location(
    "digest_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "digest_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)
import digest_problems as dp  # noqa: E402 - digest_guard put its folder on sys.path, so this is the copy it uses

NOW = time.mktime((2026, 12, 2, 15, 0, 0, 0, 0, -1))  # 3pm local
OLD = 2 * 86400


def stamp(age):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - age))


def pr(n, *labels, age=OLD):
    return {"number": n, "labels": [{"name": x} for x in ("changes-requested", *labels)], "updated_at": stamp(age)}


@pytest.mark.parametrize("label", ["blocked", "waiting-on-dilshan"])
def test_the_2_dec_red_a_sent_back_pr_parked_on_purpose_is_not_stuck(label):
    assert dp.pr_problems([pr(2128, label)], NOW) == {}  # parked for Dilshan's OK


def test_an_unparked_stale_sent_back_pr_is_still_stuck_next_to_a_parked_one():
    found = dp.pr_problems([pr(2128, "blocked"), pr(2285), pr(2304, "in-review")], NOW)  # other labels don't park
    assert found["sent_back"] == "2 sent-back PR(s) have had no change for a day (2285, 2304)."


def test_the_sent_back_line_names_at_most_five_prs():
    found = dp.pr_problems([pr(n) for n in range(1, 8)], NOW)
    assert found["sent_back"] == "7 sent-back PR(s) have had no change for a day (1, 2, 3, 4, 5)."


def test_a_parked_pr_keeps_its_clock_so_unparking_an_old_one_shows_at_once():
    seen = {}
    head = {"sha": "a" * 40}
    assert dp.pr_problems([dict(pr(9, "blocked"), head=head)], NOW, seen) == {}
    unparked = dict(pr(9, age=60), head=head)  # taking the label off moved updated_at
    assert "(9)" in dp.pr_problems([unparked], NOW, seen)["sent_back"]


def test_the_parking_labels_also_hold_a_ticket():
    assert dp.PARKED <= dp.HOLD  # one meaning for "parked" across the digest
