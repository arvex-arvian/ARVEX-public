"""The weekly release rule (#2298): Monday after 10am Melbourne, once a week, on a clean nightly run. Fixed clocks."""

import io
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from scripts import release_due
from scripts.release_due import due_at, main, newest_nightly, next_patch

UTC = timezone.utc
SHA = "b" * 40
# Melbourne is UTC+11 in summer: Monday 30 Nov 2026 10:00 there is Sunday 29 Nov 23:00 UTC.
OPENS = datetime(2026, 11, 29, 23, 0, tzinfo=UTC)
LAST_WEEK = datetime(2026, 11, 23, 6, 30, tzinfo=UTC)  # v0.0.15, Monday 23 Nov 5:30pm Melbourne


def run(conclusion="success", finished=OPENS - timedelta(hours=9), sha=SHA, status="completed", event="schedule"):
    return {"status": status, "conclusion": conclusion, "event": event, "headSha": sha,
            "updatedAt": finished.isoformat().replace("+00:00", "Z")}


def due(now, runs=None, version="0.0.15", released=LAST_WEEK, ahead=3, in_line=lambda sha: True):
    return due_at(now, version, released, ahead, [run()] if runs is None else runs, in_line)


def test_monday_10am_in_melbourne_and_not_a_minute_before():
    assert due(OPENS - timedelta(hours=10, minutes=1)) is None  # Sunday 23:59
    assert due(OPENS - timedelta(minutes=1)) is None  # Monday 09:59
    assert due(OPENS) == OPENS  # the green nightly ran at 1am: due from 10am
    assert due(OPENS + timedelta(days=6, hours=13, minutes=59)) == OPENS  # still due on Sunday 23:59


def test_a_second_tick_after_this_weeks_release_starts_nothing():
    released = OPENS + timedelta(hours=7)  # Monday 5pm, quiet hours over
    assert due(released + timedelta(minutes=15), released=released) is None
    assert due(OPENS + timedelta(days=6), released=released) is None  # nor later that week
    assert due(OPENS + timedelta(days=7), released=released, runs=[run(finished=OPENS + timedelta(days=6))]) \
        == OPENS + timedelta(days=7)  # next Monday


def test_a_red_nightly_holds_the_release_until_the_next_clean_one():
    red = [run("failure"), run(finished=OPENS - timedelta(days=1))]
    assert due(OPENS, red) is None
    assert due(OPENS + timedelta(days=1), [run("failure", OPENS + timedelta(hours=15)), *red]) is None
    wednesday = OPENS + timedelta(days=1, hours=15)  # Wednesday 2am Melbourne
    assert due(wednesday + timedelta(minutes=5), [run(finished=wednesday), *red]) == wednesday


def test_a_week_with_no_clean_nightly_has_no_release():
    assert due(OPENS + timedelta(days=6, hours=13, minutes=59), [run("failure", OPENS + timedelta(days=6))]) is None


@pytest.mark.parametrize("runs", [
    [],
    [run("timed_out")],
    [run(sha="")],
    [{**run(), "updatedAt": "soon"}],
    [run(event="push"), run(event="workflow_dispatch")],
    [run(finished=LAST_WEEK)],  # the schedule stopped: its last green run only tested what last week shipped
])
def test_a_missing_unreadable_or_stale_nightly_starts_nothing(runs):
    assert due(OPENS, runs) is None


def test_with_two_scheduled_runs_a_day_the_newest_clean_one_unlocks_monday():
    # #2372: the full suite runs at 12:30am and 12:30pm Melbourne. A red 12:30am run is passed by the clean 12:30pm
    # one, and the runs read still reach back over a week (2 a day for 7 days).
    assert release_due.NIGHTLY_RUNS >= 2 * 7
    midnight = OPENS - timedelta(hours=9, minutes=30)  # Monday 12:30am Melbourne
    week = [run("failure", midnight - timedelta(hours=12 * n)) for n in range(release_due.NIGHTLY_RUNS)]
    assert due(OPENS, week) is None
    noon = OPENS + timedelta(hours=2, minutes=30)  # Monday 12:30pm Melbourne, clean
    assert due(noon + timedelta(minutes=45), [run(finished=noon), *week]) == noon
    assert due(noon + timedelta(minutes=45), [run("failure", noon), run(finished=midnight), *week]) is None


def test_a_cancelled_or_running_nightly_is_passed_over_for_the_newest_finished_one():
    runs = [run(status="in_progress", conclusion=""), run("cancelled"), run("failure"), run()]
    assert newest_nightly(runs)["conclusion"] == "failure"
    assert due(OPENS, runs) is None
    assert due(OPENS, [run(status="in_progress", conclusion=""), run("cancelled"), run()]) == OPENS


def test_no_new_commits_starts_nothing():
    assert due(OPENS, ahead=0) is None


def test_a_nightly_on_a_commit_outside_mains_line_starts_nothing():
    seen = []
    assert due(OPENS, in_line=lambda sha: seen.append(sha) or False) is None
    assert seen == [SHA]


def test_the_0_0_15_bootstrap_cuts_at_the_first_clean_nightly_on_any_day():
    thursday = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)  # Thursday 2am Melbourne
    tuesday = thursday - timedelta(days=2)  # 0.0.14 was cut earlier this week
    early = dict(version="0.0.14", released=tuesday)
    assert due(thursday + timedelta(minutes=9), [run(finished=thursday)], **early) == thursday
    assert due(thursday + timedelta(minutes=9), [run("failure", thursday)], **early) is None
    assert due(thursday + timedelta(minutes=9), [run(finished=thursday)], ahead=0, **early) is None
    assert due(thursday + timedelta(minutes=9), [run(finished=tuesday - timedelta(hours=1))], **early) is None
    # Once 0.0.15 is out, the weekly rule applies again: nothing until Monday 10am.
    after = dict(version="0.0.15", released=thursday + timedelta(hours=3))
    assert due(thursday + timedelta(days=1), [run(finished=thursday + timedelta(days=1))], **after) is None


def test_a_dst_week_follows_melbourne_time():
    # Daylight saving starts Sunday 4 Oct 2026: Monday 10am is 23:00 UTC, not midnight.
    opens = datetime(2026, 10, 4, 23, 0, tzinfo=UTC)
    week = dict(released=opens - timedelta(days=7), runs=[run(finished=opens - timedelta(hours=9))])
    assert due(opens - timedelta(minutes=1), **week) is None
    assert due(opens + timedelta(minutes=30), **week) == opens
    # It ends Sunday 4 Apr 2027: Monday 10am is back to midnight UTC.
    opens = datetime(2027, 4, 5, 0, 0, tzinfo=UTC)
    week = dict(released=opens - timedelta(days=7), runs=[run(finished=opens - timedelta(hours=9))])
    assert due(opens - timedelta(minutes=30), **week) is None
    assert due(opens, **week) == opens


def test_next_patch():
    assert next_patch("0.0.4") == "0.0.5"
    assert next_patch("0.1.9\n") == "0.1.10"
    with pytest.raises(ValueError):
        next_patch("v0.0.4")


class FakeRun:
    """git and gh as release_due calls them. `runs` is gh's JSON; `fail` makes that command fail."""

    def __init__(self, runs, ahead="3", ancestor=0, fail=None, in_tag=False):
        self.runs, self.ahead, self.ancestor, self.fail, self.calls = runs, ahead, ancestor, fail, []
        self.in_tag = in_tag  # whether the nightly's commit is the last tag or an ancestor of it

    def __call__(self, args, **kw):
        self.calls.append(list(args))
        assert kw["timeout"] and kw["check"]
        if self.fail in (args[0], args[1]):
            raise subprocess.CalledProcessError(1, args, "", "HTTP 403: Resource not accessible\n")
        if self.fail == "timeout":
            raise subprocess.TimeoutExpired(args, kw["timeout"])
        if args[:2] == ("git", "merge-base") and self.ancestor:
            raise subprocess.CalledProcessError(self.ancestor, args, "", "fatal: Not a valid commit name\n")
        if args[:2] == ("git", "merge-base") and args[-1] != "HEAD" and not self.in_tag:
            raise subprocess.CalledProcessError(1, args, "", "")
        out = {"log": LAST_WEEK.isoformat() + "\n", "rev-list": self.ahead + "\n", "merge-base": ""}.get(args[1])
        return subprocess.CompletedProcess(args, 0, self.runs if out is None else out, "")


def run_main(monkeypatch, capsys, fake, now=OPENS, env="arvex/ARVEX"):
    monkeypatch.setattr(release_due.subprocess, "run", fake)
    monkeypatch.setattr("sys.stdin", io.StringIO("arvex/brain/claude.py\nweb/face.js\n"))
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    argv = ["--version", "0.0.15"] + (["--repo", env] if env else [])
    assert main(argv, now) == 0
    return capsys.readouterr()


def test_main_releases_on_monday_on_a_clean_nightly(monkeypatch, capsys):
    fake = FakeRun(json.dumps([run()]))
    assert run_main(monkeypatch, capsys, fake).out == "0.0.16\n"
    assert ["git", "rev-list", "--count", "v0.0.15..HEAD"] in fake.calls
    assert ["git", "merge-base", "--is-ancestor", SHA, "HEAD"] in fake.calls
    assert ["git", "merge-base", "--is-ancestor", SHA, "v0.0.15"] in fake.calls
    [gh] = [c for c in fake.calls if c[0] == "gh"]
    assert gh[:3] == ["gh", "run", "list"] and "arvex/ARVEX" in gh and "ci.yml" in gh and "schedule" in gh
    assert not any("release-feature" in c for c in fake.calls)  # the 6 Nov rule (#1402) is gone


def test_main_waits_before_monday_10am_and_on_a_red_nightly(monkeypatch, capsys):
    out = run_main(monkeypatch, capsys, FakeRun(json.dumps([run()])), now=OPENS - timedelta(minutes=1))
    assert out.out == "" and "Monday after 10am" in out.err
    out = run_main(monkeypatch, capsys, FakeRun(json.dumps([run("failure")])))
    assert out.out == "" and "newest nightly: failure" in out.err


def test_main_with_nothing_merged_asks_github_nothing(monkeypatch, capsys):
    fake = FakeRun("[]", ahead="0")
    out = run_main(monkeypatch, capsys, fake)
    assert out.out == "" and "Nothing merged since v0.0.15" in out.err and not any(c[0] == "gh" for c in fake.calls)


def test_main_a_nightly_not_in_mains_line_starts_none(monkeypatch, capsys):
    assert run_main(monkeypatch, capsys, FakeRun(json.dumps([run()]), ancestor=1)).out == ""


def test_main_a_nightly_on_a_commit_the_last_tag_holds_starts_none(monkeypatch, capsys):
    # It finished after the release commit was made, but tested that commit, not the ones merged since.
    out = run_main(monkeypatch, capsys, FakeRun(json.dumps([run()]), in_tag=True))
    assert out.out == "" and "newest nightly: success" in out.err


@pytest.mark.parametrize("fake", [
    FakeRun("[]", fail="gh"), FakeRun("[]", fail="rev-list"), FakeRun("[]", fail="timeout"),
    FakeRun(json.dumps([run()]), ancestor=128),  # git can't read the nightly's commit
    FakeRun("[]", ahead="lots"),
])
def test_a_failed_read_starts_none_and_says_why(monkeypatch, capsys, fake):
    out = run_main(monkeypatch, capsys, fake)
    assert out.out == "" and "Could not check whether the weekly release is due" in out.err
    if fake.fail == "gh":
        assert "HTTP 403" in out.err


@pytest.mark.parametrize("answer", ["not json", '{"message": "x"}', "[1]"])
def test_an_odd_answer_starts_none(monkeypatch, capsys, answer):
    out = run_main(monkeypatch, capsys, FakeRun(answer))
    assert out.out == "" and "Could not check" in out.err


def test_no_repo_starts_none(monkeypatch, capsys):
    fake = FakeRun("[]")
    out = run_main(monkeypatch, capsys, fake, env="")
    assert out.out == "" and "GITHUB_REPOSITORY" in out.err and fake.calls == []


def test_a_missing_gh_starts_none(monkeypatch, capsys):
    def missing(args, **kw):
        raise FileNotFoundError(2, "No such file", args[0])
    assert run_main(monkeypatch, capsys, missing).out == ""
