"""The usage pacer's ladder in the Delivery Lead round (#2289, PR 2a): the round state, each guard, the step file,
and nothing created or started. HQ's side and the one line: test_usage_pacer_hq_line.py. Fake Gitea, fake clock."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
from datetime import timedelta, timezone

import pytest

from tests.test_usage_pacer_step import (
    NOW,
    Gitea,
    at,
    guards,
    repo,
    step,
    usage_pacer,
    watch_comment,
)

ladder = step.usage_pacer_ladder

BEHIND_12 = [[at(timedelta(minutes=20)), 28.0, "plan"]]  # 12.1 behind the 40.1 line at Thu noon
LABEL = [{"name": "office-paused"}]
BURN = {"number": 9, "title": "Pause: usage climbing with no merges (burn guard)", "labels": LABEL}
PAUSED = {"number": 8, "title": "Pause the office for the move", "labels": LABEL}


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    """The guards' state files and the HQ step file live in tmp, never on the PC running the tests."""
    found = {"disk": tmp_path / "disk.json", "battery": tmp_path / "battery.json", "private": tmp_path / "pauses.json"}
    monkeypatch.setattr(guards, "FILES", found)
    monkeypatch.setattr(step, "STEP_FILE", tmp_path / "web" / "usage-pacer.json")
    repo(tmp_path)
    return found


def run(tmp_path, state, now=NOW, rows=None, paused=None):
    logs = []
    call = Gitea(comments=[watch_comment(rows or BEHIND_12)], paused=paused)
    return step.check(call, logs.append, now, tmp_path, state=state), logs, call


def report(reason: str, until: timedelta = timedelta(minutes=5)) -> str:
    stamp = (NOW + until).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({"v": 1, "runners": {"PRIVATE": {"state": "paused", "reason": reason, "until": stamp}}})


def test_the_ladder_lives_in_the_round_state_and_climbs_one_step_per_check(tmp_path):
    state = {}
    v, logs, _ = run(tmp_path, state)
    assert v["step"] == 1 and state["usage_pacer"] == {"step": 1, "changed_at": NOW.timestamp(), "on": True,
                                                       "gap": -12.1, "reading": 28.0, "target": 40.1,
                                                       "at": NOW.timestamp()}
    assert logs == ["usage pacer: reading 28.0 (plan 11:40) target 40.1 gap -12.1 step 1"]
    v, logs, _ = run(tmp_path, state, NOW + timedelta(minutes=10))
    assert v["step"] == 2 and logs == [logs[0]] and logs[0].endswith(" step 2 (PRIVATE not wired)")
    v, _, _ = run(tmp_path, state, NOW + timedelta(minutes=20))
    assert v["step"] == 2  # Thursday noon: DILSHAN stays light, so never step 3 in work hours


def test_the_pacer_off_puts_the_ladder_at_zero_and_reads_no_guards(tmp_path):
    state = {"usage_pacer": {"step": 2, "changed_at": NOW.timestamp() - 60}}
    v, logs, call = run(tmp_path, state, rows=[[at(timedelta(minutes=5)), 10.0, "estimate"]])
    assert v["step"] == 0 and state["usage_pacer"]["step"] == 0 and logs[0].endswith("step 0")
    assert not any("office-paused" in p for p in call.paths)


@pytest.mark.parametrize("name, paused, written", [
    ("burn guard", [PAUSED, BURN], {}),
    ("office-paused", [PAUSED], {}),
    ("disk watch", [], {"disk": '{"low": true, "pushed": 1}'}),
    ("battery guard", [], {"battery": '{"last": {"ac": false, "pct": 40}}'}),
    ("battery guard", [], {"battery": '{"last": {"ac": true}, "paused_by": "battery"}'}),
    ("PRIVATE in use", [], {"private": report("in use")}),
    ("memory", [], {"private": report("low memory")}),
])
def test_each_guard_holds_the_step_up_and_is_named_in_the_log_and_the_step_file(tmp_path, files, name, paused,
                                                                                written):
    for key, text in written.items():
        files[key].write_text(text, encoding="utf-8")
    (tmp_path / "web").mkdir()
    v, logs, _ = run(tmp_path, {}, paused=paused)
    # the guard holds the ladder, not yet the usage watch's boost, and the line says so
    assert v["step"] == 0 and v["held_by"] == name
    assert logs[0].endswith(f"step 0; held by {name} (the boost isn't held by it yet)")
    saved = json.loads((tmp_path / "web" / "usage-pacer.json").read_text(encoding="utf-8"))
    assert saved == {"v": 1, "step": 0, "held_by": name, "at": "2026-12-03T01:00:00+00:00"}
    assert name in usage_pacer.GUARDS  # the only names HQ puts on the card


@pytest.mark.parametrize("paused, written", [
    ([{"number": 3, "title": "x (burn guard)", "labels": [{"name": "bug"}]}], {}),  # Gitea dropped the label filter
    ([], {"disk": "{}", "battery": '{"last": {"ac": true}}'}),  # the guards say all is well
    ([], {"disk": "not json", "battery": "[1, 2]", "private": "{broken"}),  # a broken file holds nothing
    ([], {"private": report("in use", timedelta(minutes=-1))}),  # PRIVATE's report has run out
    ([], {"private": report("activity unknown")}),  # fewer jobs at once is not "in use"
])
def test_no_guard_that_applies_lets_the_step_climb(tmp_path, files, paused, written):
    for key, text in written.items():
        files[key].write_text(text, encoding="utf-8")
    v, logs, _ = run(tmp_path, {}, paused=paused)
    assert v["step"] == 1 and v["held_by"] is None and "held" not in logs[0]


def test_only_real_tickets_the_pacer_never_creates_or_starts_anything(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"the pacer ran a process: {args!r}")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    state, now = {}, NOW
    for _ in range(4):  # far behind for 40 minutes: the ladder climbs, yet nothing is created, started or labelled
        v, _, call = run(tmp_path, state, now)  # the fake Gitea fails the test on anything but a GET
        now += timedelta(minutes=10)
    assert v["step"] == 2 and all(p.startswith("/issues") for p in call.paths)


def test_the_step_file_is_written_only_where_the_office_web_folder_exists(tmp_path):
    run(tmp_path, {})
    assert not (tmp_path / "web").exists()  # not DILSHAN: nothing is created
    (tmp_path / "web").mkdir()
    run(tmp_path, {})
    saved = json.loads((tmp_path / "web" / "usage-pacer.json").read_text(encoding="utf-8"))
    assert saved["step"] == 1 and saved["held_by"] is None and not list((tmp_path / "web").glob("*.tmp"))


def test_a_step_file_that_cannot_be_written_keeps_the_step_and_says_so(tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()

    def full(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(step.os, "replace", full)
    state = {}
    v, logs, _ = run(tmp_path, state)
    assert v["step"] == 1 and state["usage_pacer"]["step"] == 1
    assert logs[1] == "usage pacer: step file not written: PermissionError"


def test_a_step_file_path_that_is_not_absolute_writes_nothing(tmp_path, monkeypatch):
    """STEP_FILE is a Windows path: on Linux it reads as relative, and must not land in the current folder."""
    (tmp_path / "cwd" / "web").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.setattr(step, "STEP_FILE", pathlib.Path("web") / "usage-pacer.json")
    v, logs, _ = run(tmp_path, {})
    assert v["step"] == 1 and len(logs) == 1 and os.listdir("web") == []
