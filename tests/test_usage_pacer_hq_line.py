"""The usage pacer's step on HQ and its one line (#2289, PR 2a): the round's step file on the card, and the card's gap
being the boost's drift on the same anchored line. Split from test_usage_pacer_round.py (200-line rule). No network."""

from __future__ import annotations

import json
import pathlib
from datetime import timedelta

import pytest

from tests.test_usage_pacer_round import BEHIND_12, ladder
from tests.test_usage_pacer_step import NOW, ROOT, at, hq_data_usage, repo, usage_pacer


@pytest.fixture(autouse=True)
def anchored(tmp_path):
    """The checkout's pacer.json, in tmp."""
    repo(tmp_path)


def step_file(tmp_path, data) -> pathlib.Path:
    path = tmp_path / "usage-pacer.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_hq_puts_the_rounds_fresh_step_and_guard_on_the_card(tmp_path):
    state = {"week_end": "2026-12-06T23:00:00+00:00", "readings": BEHIND_12}
    fresh = step_file(tmp_path, {"v": 1, "step": 2, "held_by": "disk watch", "at": at(timedelta(minutes=29))})
    pacer = hq_data_usage.usage(NOW, [], state, tmp_path, fresh)["pacer"]
    assert pacer["step"] == 2 and pacer["held_by"] == "disk watch" and pacer["step_at"] == "2026-12-03T11:31+11:00"
    assert hq_data_usage.usage(NOW, [], state, tmp_path)["pacer"]["step"] == 0  # no step file given: as before


@pytest.mark.parametrize("data", [
    {"v": 1, "step": 2, "held_by": None, "at": at(timedelta(minutes=31))},  # the round stopped writing it
    {"v": 1, "step": 2, "held_by": None, "at": at(timedelta(minutes=-5))},  # from the future
    {"v": 1, "step": True, "held_by": None, "at": at(timedelta(minutes=1))},
    {"v": 1, "step": 4, "held_by": None, "at": at(timedelta(minutes=1))},
    {"v": 2, "step": 1, "held_by": None, "at": at(timedelta(minutes=1))},
    {"v": 1, "step": 1, "held_by": None, "at": "2026-12-03T00:59:00"},  # no zone
    [1], "{broken",
])
def test_a_stale_or_odd_step_file_is_unknown_on_the_card(tmp_path, data):
    unknown = {"step": None, "held_by": None, "step_at": None}
    assert hq_data_usage.pacer_step(step_file(tmp_path, data), NOW) == unknown
    assert hq_data_usage.pacer_step(tmp_path / "missing.json", NOW) == unknown


def test_an_unknown_guard_name_never_reaches_the_card(tmp_path):
    odd = step_file(tmp_path, {"v": 1, "step": 0, "held_by": "<img src=x>", "at": at(timedelta(minutes=1))})
    assert hq_data_usage.pacer_step(odd, NOW) == {"step": 0, "held_by": None, "step_at": "2026-12-03T11:59+11:00"}


def test_one_line_the_cards_gap_is_the_boosts_drift(tmp_path):
    import usage_watch_rules

    anchor = hq_data_usage.pacer_anchor(tmp_path, NOW)
    assert anchor is not None
    target = usage_pacer.target_at(NOW, anchor)
    for pct in (28.0, target - 3.004, target - 3.0, target - 2.996, target, 44.0):  # 3.00 behind is not boost yet
        reading = {"pool": "all", "pct": pct, "read_at": NOW.isoformat(), "source": "plan"}
        card = usage_pacer.view(NOW, reading, anchor)
        rules = usage_watch_rules.evaluate_rules({}, NOW, (pct, None), None, True, anchor)
        assert rules["line"] == pytest.approx(card["target_pct"], abs=0.05)
        # the card shows 1 decimal of a 1-decimal reading, so its gap may be 0.1 off the boost's exact drift
        assert rules["drift"] == card["drift"] and card["gap"] == pytest.approx(rules["drift"], abs=0.11)
        # with no guard and a fresh reading, the boost starts exactly where the ladder asks for step 1
        assert (rules["mode"] == "boost") == (ladder.wanted(card["drift"]) >= 1)


def test_the_usage_watch_reads_the_same_anchor_file(tmp_path):
    import usage_watch
    import usage_watch_rules

    assert pathlib.Path(usage_watch.PACER).resolve() == (ROOT / usage_pacer.ANCHOR_FILE).resolve()
    assert usage_watch_rules.pacer_anchor(str(tmp_path / usage_pacer.ANCHOR_FILE), NOW) == \
        hq_data_usage.pacer_anchor(tmp_path, NOW)
    assert usage_watch_rules.pacer_anchor(str(tmp_path / "none.json"), NOW) is None
    (tmp_path / "bad.json").write_text("{nope", encoding="utf-8")
    assert usage_watch_rules.pacer_anchor(str(tmp_path / "bad.json"), NOW) is None
