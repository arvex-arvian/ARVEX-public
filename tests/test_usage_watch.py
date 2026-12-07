import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

from scripts import usage_watch
from scripts.usage_watch import (
    current_week_end,
    due_warnings,
    forecast,
    mel,
    parse_usage,
    read_plan_usage,
    spend_since,
    state_of,
    status_body,
    step,
    warning_text,
    week_end,
    week_start,
)

# Wed 28 Oct 2026, 1:00 am Melbourne (AEDT, UTC+11)
NOW = datetime(2026, 10, 27, 14, 0, tzinfo=timezone.utc)


def test_week_starts_monday_10am_melbourne():
    assert week_start(NOW) == datetime(2026, 10, 25, 23, 0, tzinfo=timezone.utc)
    # Monday 9:59 am Melbourne still belongs to the week before
    assert week_start(datetime(2026, 10, 25, 22, 59, tzinfo=timezone.utc)) == datetime(
        2026, 10, 18, 23, 0, tzinfo=timezone.utc)


def test_melbourne_time_text():
    assert mel(NOW) == "Wed 28 Oct, 1:00 am"


def test_spend_counts_only_this_plan_week():
    arts = [{"name": "office-cost-1234c-1-1-developer-abcdef", "created_at": "2026-10-27T01:00:00Z"},
            {"name": "office-cost-5000c-2-1-approver-abcdef", "created_at": "2026-10-25T20:00:00Z"},
            {"name": "something-else", "created_at": "2026-10-27T01:00:00Z"}]
    assert spend_since(arts, week_start(NOW)) == 12.34


def test_parse_usage():
    assert parse_usage({"seven_day": {"utilization": 71.5, "resets_at": "2026-11-02T00:00:00+00:00"}}) == (
        71.5, datetime(2026, 11, 2, tzinfo=timezone.utc))
    assert parse_usage({"seven_day": {"utilization": 3, "resets_at": "soon"}}) == (3.0, None)
    assert parse_usage({"seven_day": None}) == (None, None)
    assert parse_usage({}) == (None, None)
    assert parse_usage([]) == (None, None)


def test_week_end_prefers_the_plan_reset_to_the_hour():
    plan = datetime(2026, 11, 1, 22, 59, 41, tzinfo=timezone.utc)
    assert week_end(NOW, plan) == datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc)
    assert week_end(NOW, plan + timedelta(seconds=20)) == week_end(NOW, plan)
    assert week_end(NOW, None) == datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc)
    assert week_end(NOW, NOW - timedelta(hours=1)) == week_end(NOW, None)


def test_only_highest_new_threshold_is_sent():
    assert due_warnings(50, []) == []
    assert due_warnings(72, []) == [70]
    assert due_warnings(95, []) == [90]
    assert due_warnings(95, [70]) == [90]
    assert due_warnings(95, [70, 90]) == []


RESET = datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc)


def test_forecast_from_recent_pace():
    readings = [[(NOW - timedelta(hours=4)).isoformat(), 60.0, "plan"]]
    # 10 points in 4 hours = 2.5 an hour; 30 left = 12 hours
    assert forecast(readings, NOW, 70.0) == NOW + timedelta(hours=12)
    assert forecast(readings, NOW, 60.0) is None
    assert forecast([], NOW, 70.0) is None
    old = [[(NOW - timedelta(hours=9)).isoformat(), 10.0, "plan"]]
    assert forecast(old, NOW, 70.0) is None


def test_step_warns_once_per_week_and_resets():
    state, warn, _ = step({}, NOW, 72, "plan", RESET)
    assert warn == [70] and state["sent"] == {"plan": [70]}
    state, warn, eta = step(state, NOW + timedelta(hours=2), 80, "plan", RESET)
    assert warn == [] and eta is not None
    state, warn, _ = step(state, NOW + timedelta(hours=3), 91, "plan", RESET)
    assert warn == [90]
    # Next plan week starts clean
    state, warn, _ = step(state, NOW + timedelta(days=7), 5, "plan", RESET + timedelta(days=7))
    assert warn == [] and state["sent"] == {"plan": []} and len(state["readings"]) == 1
    state, warn, _ = step(state, NOW + timedelta(days=7, hours=1), 75, "plan", RESET + timedelta(days=7))
    assert warn == [70]


def test_estimate_never_warns_or_uses_up_a_warning_once_the_plan_figure_worked():
    state, warn, _ = step({}, NOW, 60, "plan", RESET)
    # One hour the plan read fails and the estimate says 74%: no false alarm
    state, warn, eta = step(state, NOW + timedelta(hours=1), 74, "estimate", RESET)
    assert warn == [] and eta is None  # no slope drawn across the two sources
    # The plan figure really passes 70% later: the warning still goes out
    state, warn, eta = step(state, NOW + timedelta(hours=2), 71, "plan", RESET)
    assert warn == [70]
    assert eta == NOW + timedelta(hours=2) + timedelta(hours=29 / 5.5)


def test_estimate_never_warns_even_when_the_plan_figure_never_worked():
    state, warn, _ = step({}, NOW, 95, "estimate", RESET)
    assert warn == [] and state["sent"] == {}


def test_state_round_trips_through_the_comment():
    state, _, _ = step({}, NOW, 40, "plan", RESET)
    body = status_body(state, 40, "plan figure", None, NOW, RESET)
    assert state_of(body) == state
    assert state_of("no state here") == {}


def test_warning_mentions_dilshan_in_melbourne_time():
    text = warning_text(70, 71, "plan figure", NOW + timedelta(hours=10), NOW + timedelta(days=5))
    assert text.startswith("@arvex-arvian") and "71%" in text and "Wed 28 Oct, 11:00 am" in text
    assert "before the week resets" in text
    flat = warning_text(70, 71, "plan figure", None, RESET)
    assert "Usage isn't rising right now. The week resets" in flat and "after the week" not in flat


def test_estimate_hour_keeps_the_plan_week_when_the_resets_differ():
    plan_reset = datetime(2026, 10, 29, 8, 0, tzinfo=timezone.utc)  # Thu, not Monday 10:00 Melbourne
    state = {}
    reset = current_week_end(state, NOW, plan_reset)
    state, warn, _ = step(state, NOW, 60, "plan", reset)
    # The plan read times out; the estimate says 74% and its own week would end on Monday
    reset = current_week_end(state, NOW + timedelta(hours=1), None)
    assert reset == plan_reset
    state, warn, _ = step(state, NOW + timedelta(hours=1), 74, "estimate", reset)
    assert warn == [] and state["plan_at"]
    # Back on the plan figure: same week, one 70% warning
    reset = current_week_end(state, NOW + timedelta(hours=2), plan_reset)
    state, warn, _ = step(state, NOW + timedelta(hours=2), 71, "plan", reset)
    assert warn == [70]
    state, warn, _ = step(state, NOW + timedelta(hours=3), 72, "plan",
                          current_week_end(state, NOW + timedelta(hours=3), plan_reset))
    assert warn == []
    # After the stored end passes, a new week starts
    later = plan_reset + timedelta(minutes=5)
    assert current_week_end(state, later, plan_reset + timedelta(days=7)) == plan_reset + timedelta(days=7)
    # The plan reporting a clearly different reset moves the week early
    assert current_week_end(state, NOW, plan_reset + timedelta(days=3)) == plan_reset + timedelta(days=3)


def test_plan_week_rolls_over_on_its_own_weekday_when_the_read_fails():
    plan_reset = datetime(2026, 10, 29, 8, 0, tzinfo=timezone.utc)
    state, _, _ = step({}, plan_reset - timedelta(minutes=50), 95, "plan", plan_reset)
    after = plan_reset + timedelta(minutes=10)
    reset = current_week_end(state, after, None)
    assert reset == plan_reset + timedelta(days=7)
    state, warn, _ = step(state, after, 80, "estimate", reset)
    assert warn == [] and state["plan_at"] and state["sent"] == {}
    # The next hour the plan works again: same week, nothing wiped
    assert current_week_end(state, after + timedelta(hours=1), plan_reset + timedelta(days=7)) == reset


def test_estimate_stays_silent_for_a_whole_week_once_the_plan_read_stays_broken():
    plan_reset = datetime(2026, 10, 29, 8, 0, tzinfo=timezone.utc)
    state, _, _ = step({}, plan_reset - timedelta(hours=1), 40, "plan", plan_reset)
    warnings = []
    for h in range(2, 26 + 24 * 5):  # the rest of that plan week, estimate only
        hour = plan_reset + timedelta(hours=h)
        state, warn, _ = step(state, hour, 50 + h / 5, "estimate", current_week_end(state, hour, None))
        warnings += warn
    assert warnings == [] and "estimate" not in state["sent"]


def test_the_plan_figure_still_owes_a_level_the_estimate_passed():
    plan_reset = datetime(2026, 10, 29, 8, 0, tzinfo=timezone.utc)
    state, warn, _ = step({}, NOW, 60, "plan", plan_reset)
    state, warn, _ = step(state, NOW + timedelta(hours=25), 76, "estimate", plan_reset)
    assert warn == [] and "estimate" not in state["sent"]
    state, warn, _ = step(state, NOW + timedelta(hours=26), 71, "plan", plan_reset)
    assert warn == [70]


class FakeReply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return io.BytesIO(json.dumps(self.data).encode())

    def __exit__(self, *exc):
        return False


def read_with(monkeypatch, outcome, token="sk-secret-token"):
    def urlopen(req, timeout=0):
        if isinstance(outcome, Exception):
            raise outcome
        return FakeReply(outcome)
    monkeypatch.setattr(usage_watch.urllib.request, "urlopen", urlopen)
    return read_plan_usage(token)


def test_read_plan_usage_says_why_it_failed(monkeypatch):
    assert read_plan_usage("") == (None, None, "no token")
    http = urllib.error.HTTPError("u", 403, "Forbidden", {"Authorization": "Bearer sk-secret-token"},
                                  io.BytesIO(b"sk-secret-token"))
    assert read_with(monkeypatch, http) == (None, None, "HTTP 403")
    assert read_with(monkeypatch, urllib.error.URLError("dns")) == (None, None, "network error")
    assert read_with(monkeypatch, TimeoutError()) == (None, None, "network error")
    assert read_with(monkeypatch, ValueError("bad json")) == (None, None, "unexpected reply")
    assert read_with(monkeypatch, {"something": "else"}) == (None, None, "unexpected reply")
    assert read_with(monkeypatch, {"seven_day": {"utilization": 56}}) == (56.0, None, "ok")


def test_the_token_never_reaches_the_log_or_the_reason(monkeypatch, capsys):
    http = urllib.error.HTTPError("u", 401, "Bearer sk-secret-token", {"Authorization": "Bearer sk-secret-token"},
                                  io.BytesIO(b"sk-secret-token"))
    reason = read_with(monkeypatch, http)[2]
    out = capsys.readouterr()
    assert "sk-secret-token" not in reason + out.out + out.err


def run_main(monkeypatch, capsys, ops, plan=(None, None, "HTTP 403"), argv=()):
    """main() with a faked gh. Returns (exit code, the gh calls, stdout)."""
    calls = []

    def gh(*args):
        calls.append(args)
        if args[:2] == ("issue", "list"):
            return json.dumps(ops)
        if args[0] == "api" and "--paginate" in args:
            return "[]"
        return ""
    monkeypatch.setattr(usage_watch, "gh", gh)
    monkeypatch.setattr(usage_watch, "read_plan_usage", lambda token: plan)
    monkeypatch.setattr(usage_watch.sys, "argv", ["usage_watch", *argv])
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setenv("NTFY_TOPIC", "")
    code = usage_watch.main()
    return code, calls, capsys.readouterr().out


def test_no_ops_issue_posts_nothing(monkeypatch, capsys):
    code, calls, out = run_main(monkeypatch, capsys, [])
    assert code == 0 and "No open Office ops issue" in out
    assert not [c for c in calls if c[0] == "issue" and c[1] == "comment"]
    assert not [c for c in calls if "PATCH" in c]


def test_estimate_run_posts_a_labelled_status_and_no_warning(monkeypatch, capsys):
    code, calls, out = run_main(monkeypatch, capsys, [{"number": 5}])
    assert code == 0 and "HTTP 403" in out and usage_watch.ESTIMATE_NAME in out
    posted = [c for c in calls if c[:2] == ("issue", "comment")]
    assert len(posted) == 1 and posted[0][2] == "5"  # the status only, no @-mention
    assert usage_watch.ESTIMATE_NAME in posted[0][-1] and "@arvex-arvian" not in posted[0][-1]
    assert "Real usage unreadable never read this week (HTTP 403), warnings off." in posted[0][-1]


def test_dry_run_posts_nothing(monkeypatch, capsys):
    code, calls, _ = run_main(monkeypatch, capsys, [{"number": 5}], plan=(95.0, None, "ok"), argv=["--dry-run"])
    assert code == 0
    assert not [c for c in calls if c[:2] == ("issue", "comment") or "PATCH" in c]


def test_plan_figure_over_70_still_warns(monkeypatch, capsys):
    _, calls, _ = run_main(monkeypatch, capsys, [{"number": 5}], plan=(72.0, None, "ok"))
    posted = [c for c in calls if c[:2] == ("issue", "comment")]
    assert len(posted) == 2 and "@arvex-arvian" in posted[1][-1]


def test_status_says_when_the_plan_figure_went_unreadable():
    state, _, _ = step({}, NOW, 40, "plan", RESET)
    later = NOW + timedelta(hours=30)
    state, _, _ = step(state, later, 12, "estimate", RESET)
    state["plan_error"] = "no token"
    body = status_body(state, 12, usage_watch.ESTIMATE_NAME, None, later, RESET)
    assert f"Real usage unreadable since {mel(NOW)} (no token), warnings off." in body
    fresh = status_body(state, 40, "plan figure", None, NOW + timedelta(hours=1), RESET)
    assert "unreadable" not in fresh


def test_ntfy_sends_the_title_and_says_whether_it_went(monkeypatch):
    sent = []

    def urlopen(req, timeout=0):
        if req.full_url.endswith("/down"):
            raise urllib.error.URLError("dns")
        sent.append((req.full_url, req.get_header("Title"), req.data, timeout))
        return io.BytesIO()
    monkeypatch.setattr(usage_watch.urllib.request, "urlopen", urlopen)
    assert usage_watch.ntfy("", "x") is False and sent == []
    assert usage_watch.ntfy("topic", "hi") is True
    assert usage_watch.ntfy("topic", "audit", title="ARVEX security audit") is True
    assert sent == [("https://ntfy.sh/topic", "ARVEX usage", b"hi", 20),
                    ("https://ntfy.sh/topic", "ARVEX security audit", b"audit", 20)]
    assert usage_watch.ntfy("down", "x") is False
