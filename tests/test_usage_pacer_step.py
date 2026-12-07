"""The usage pacer in the Delivery Lead round and on HQ (#2289, PR 1). Fake Gitea, fake clock, no network."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import sys
from datetime import datetime, timedelta

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
OFFICE = ROOT / "scripts" / "office-pc"
sys.path.insert(0, str(ROOT / "scripts"))
import hq_data_usage  # noqa: E402
import usage_pacer  # noqa: E402

spec = importlib.util.spec_from_file_location("usage_pacer_step", OFFICE / "usage_pacer_step.py")
step = importlib.util.module_from_spec(spec)
spec.loader.exec_module(step)
guards = sys.modules["usage_pacer_guards"]  # loaded by the step from scripts/office-pc

MEL = usage_pacer.usage_plan.MELBOURNE
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=MEL)  # Thu noon: target 40.1 with the Wed anchor
OPS = {"number": 42, "labels": [{"name": "office-ops"}]}


def watch_comment(rows: list, login: str = "gitea-actions") -> dict:
    state = {"week_end": "2026-12-06T23:00:00+00:00", "plan_at": None, "sent": {}, "readings": rows}
    return {"user": {"login": login}, "body": f"<!-- usage-watch -->\n### Usage watch\n"
                                              f"<!-- usage-watch-state: {json.dumps(state)} -->"}


class Gitea:
    def __init__(self, issues=None, comments=None, fail=None, paused=None):
        self.issues = [OPS] if issues is None else issues
        self.comments, self.fail, self.paths, self.paused = comments or [], fail, [], paused or []

    def __call__(self, method, path, *args, **kwargs):
        assert method == "GET"  # the pacer only reads: never an issue create, comment or label
        self.paths.append(path)
        if self.fail:
            raise self.fail
        if "labels=office-paused" in path:
            return self.paused
        return self.issues if path.startswith("/issues?") else self.comments


@pytest.fixture(autouse=True)
def no_real_files(tmp_path, monkeypatch):
    """The guards' state files and the HQ step file live in tmp, never on the PC running the tests."""
    files = {"disk": tmp_path / "disk.json", "battery": tmp_path / "battery.json", "private": tmp_path / "pauses.json"}
    monkeypatch.setattr(guards, "FILES", files)
    monkeypatch.setattr(step, "STEP_FILE", tmp_path / "web" / "usage-pacer.json")
    return files


def repo(tmp_path, anchor=True):
    """A checkout with no screenshot rows, and the committed pacer.json when `anchor`."""
    if anchor:
        (tmp_path / usage_pacer.ANCHOR_FILE).parent.mkdir(parents=True)
        shutil.copy(ROOT / usage_pacer.ANCHOR_FILE, tmp_path / usage_pacer.ANCHOR_FILE)
    return tmp_path


def at(delta: timedelta) -> str:
    return (NOW - delta).isoformat(timespec="seconds")


def test_a_fresh_plan_reading_logs_reading_target_and_gap(tmp_path):
    logs = []
    call = Gitea(comments=[watch_comment([[at(timedelta(hours=5)), 20.0, "plan"],
                                          [at(timedelta(minutes=49)), 35.5, "plan"],
                                          [at(timedelta(minutes=10)), 60.0, "estimate"]])])
    v = step.check(call, logs.append, NOW, repo(tmp_path))
    assert v["on"] and v["reading_pct"] == 35.5 and v["source"] == "plan"  # the real figure beats a newer estimate
    # 4.6 behind: the ladder's first step (the usage watch's boost on the same line)
    assert logs == [f"usage pacer: reading 35.5 (plan 11:11) target {v['target_pct']:.1f} gap {v['gap']:+.1f} step 1"]
    assert v["target_pct"] == 40.1 and v["gap"] == -4.6  # 36 h past the Wed anchor at 80/130 points an hour
    # Thu noon AEDT is 01:00 UTC: only the comments edited since 22:00 UTC the day before; then the paused check
    assert call.paths == ["/issues?state=open&type=issues&labels=office-ops&limit=1",
                          "/issues/42/comments?since=2026-12-02T22:00:00Z",
                          "/issues?state=open&type=issues&labels=office-paused&limit=5"]


def test_a_stale_plan_reading_turns_the_pacer_off_and_says_since_when(tmp_path):
    logs = []
    call = Gitea(comments=[watch_comment([[at(timedelta(hours=2, minutes=1)), 35.5, "plan"],
                                          [at(timedelta(minutes=10)), 60.0, "estimate"]])])
    v = step.check(call, logs.append, NOW, repo(tmp_path))
    assert not v["on"] and v["note"] == "pacer off: no real reading since 03 Dec 09:59"
    assert logs[0].startswith("usage pacer: pacer off: no real reading since 03 Dec 09:59; target ")


def test_only_an_estimate_turns_the_pacer_off(tmp_path):
    logs = []
    v = step.check(Gitea(comments=[watch_comment([[at(timedelta(minutes=5)), 60.0, "estimate"]])]), logs.append, NOW,
                   repo(tmp_path))
    assert not v["on"] and v["note"] == "pacer off: no real reading this week" and "60" not in logs[0]


def test_a_marker_comment_from_someone_else_is_not_the_watch(tmp_path):
    logs = []
    call = Gitea(comments=[watch_comment([[at(timedelta(minutes=5)), 90.0, "plan"]], login="mallory")])
    v = step.check(call, logs.append, NOW, repo(tmp_path))
    assert not v["on"] and v["note"].endswith("(no usage watch update in the last 3 h)")


def test_an_issue_without_the_ops_label_is_never_read(tmp_path):
    # Gitea drops an unknown label filter and lists every open issue
    call = Gitea(issues=[{"number": 7, "labels": [{"name": "bug"}]}])
    v = step.check(call, [].append, NOW, repo(tmp_path))
    assert not v["on"] and len(call.paths) == 1


def test_no_anchor_file_gives_the_line_from_zero(tmp_path):
    v = step.check(Gitea(issues=[]), [].append, NOW, repo(tmp_path, anchor=False))
    assert v["anchor"] is None and v["target_pct"] == round(usage_pacer.target_at(NOW), 1)


def test_a_gitea_error_reaches_the_rounds_guard_and_logs_nothing_half_done(tmp_path):
    logs = []
    with pytest.raises(TimeoutError):  # the round's guard() logs "usage pacer skipped: TimeoutError"
        step.check(Gitea(fail=TimeoutError()), logs.append, NOW, repo(tmp_path))
    assert logs == []


def test_the_lead_round_runs_the_pacer_through_its_budgeted_guard():
    text = (OFFICE / "lead_guards.py").read_text(encoding="utf-8")
    assert 'guard("usage pacer", lambda: mod("usage_pacer_step").check(gitea, dl.log, state=state))' in text


def test_hq_usage_carries_the_pacer_view_from_the_all_models_pool(tmp_path):
    state = {"week_end": "2026-12-06T23:00:00+00:00",
             "readings": [[at(timedelta(minutes=30)), 35.5, "plan"]]}
    u = hq_data_usage.usage(NOW, [], state, repo(tmp_path))
    assert u["pacer"]["on"] and u["pacer"]["reading_pct"] == 35.5
    assert u["pacer"]["anchor"] == {"at": "2026-12-02T00:00+11:00", "pct": 18.0}
    off = hq_data_usage.usage(NOW, [], None)["pacer"]  # an old caller with no checkout: no anchor, pacer off
    assert not off["on"] and off["anchor"] is None and off["note"] == "pacer off: no real reading this week"
    (tmp_path / usage_pacer.ANCHOR_FILE).write_text("{not json", encoding="utf-8")
    assert hq_data_usage.usage(NOW, [], state, tmp_path)["pacer"]["anchor"] is None  # a broken file is no anchor
