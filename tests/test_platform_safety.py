"""Platform-safety limits: ceilings that stay on under "no limits", and a speed alarm that pauses once."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts import platform_safety as ps

NOW = datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def test_limits_can_be_lowered_never_raised_or_turned_off():
    assert ps.limit("merged_per_day", {}) == 45
    assert ps.limit("merged_per_day", {"MERGED_PER_DAY": "20"}) == 20
    assert ps.limit("merged_per_day", {"MERGED_PER_DAY": "500"}) == 45
    assert ps.limit("merged_per_day", {"MERGED_PER_DAY": "0"}) == 45
    assert ps.limit("open_prs", {"OPEN_PRS": "oops"}) == 12
    assert ps.limit("new_tickets_per_day", {}) == 30


def test_on_our_own_server_there_are_no_pace_caps():
    own = {"OFFICE_HOST_SELF_HOSTED": "1"}
    assert ps.self_hosted(own) and all(ps.limit(n, own) == 0 for n in ps.LIMITS)
    assert ps.capped(0, ps.limit("open_prs", own)) == 0 and ps.capped(20, 0) == 20


def test_unclear_or_missing_host_setting_stays_calm():
    for raw in ("", "0", "maybe", "self", "false"):
        env = {"OFFICE_HOST_SELF_HOSTED": raw}
        assert not ps.self_hosted(env) and ps.limit("merged_per_day", env) == 45
    assert not ps.self_hosted({})


def test_github_com_keeps_the_caps_even_when_the_variable_says_own_server():
    for url in ("https://github.com", "https://github.com/", "HTTPS://GitHub.com", " https://github.com/ "):
        env = {"OFFICE_HOST_SELF_HOSTED": "1", "GITHUB_SERVER_URL": url}
        assert not ps.self_hosted(env), url
        assert ps.limit("merged_per_day", env) == 45 and ps.limit("open_prs", env) == 12


def test_another_or_missing_server_url_leaves_the_variable_in_charge():
    for url in ("https://gitea-host.example-tailnet.ts.net:8443", "http://127.0.0.1:3000", "",
                "https://github.com.example.net"):
        assert ps.self_hosted({"OFFICE_HOST_SELF_HOSTED": "1", "GITHUB_SERVER_URL": url}), url
        assert not ps.self_hosted({"GITHUB_SERVER_URL": url}), url
    assert ps.self_hosted({"OFFICE_HOST_SELF_HOSTED": "1"})


def alarm_env(monkeypatch, topic="office-test-topic"):
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.delenv("OFFICE_HOST_SELF_HOSTED", raising=False)
    monkeypatch.setenv("NTFY_TOPIC", topic)
    pushes = []
    monkeypatch.setattr(ps, "ntfy", lambda t, text: pushes.append((t, text)))
    monkeypatch.setattr(ps, "gh", lambda *a: (_ for _ in ()).throw(AssertionError(f"no gh after a failed count: {a}")))
    return pushes


def test_a_failed_count_sends_one_push_and_fails_the_run(monkeypatch, capsys):
    pushes = alarm_env(monkeypatch)

    def broken(*a):
        raise ps.subprocess.CalledProcessError(1, ["gh"], output="secret-ish body", stderr="HTTP 403 token abc")
    monkeypatch.setattr(ps, "read_counts", broken)
    assert ps.main(["alarm"]) == 1
    out = capsys.readouterr().out
    assert "Warning:" in out and "CalledProcessError" in out
    assert len(pushes) == 1 and pushes[0][0] == "office-test-topic"
    assert "CalledProcessError" in pushes[0][1]
    assert "403" not in pushes[0][1] and "token" not in pushes[0][1] and "body" not in pushes[0][1]


def test_bad_json_from_gh_is_a_failed_count_too(monkeypatch, capsys):
    pushes = alarm_env(monkeypatch)
    monkeypatch.setattr(ps, "read_counts", lambda *a: ps.json.loads("<html>"))
    assert ps.main(["alarm"]) == 1
    assert len(pushes) == 1 and "JSONDecodeError" in pushes[0][1]
    assert "JSONDecodeError" in capsys.readouterr().out


def test_a_failed_count_in_a_dry_run_prints_and_pushes_nothing(monkeypatch, capsys):
    pushes = alarm_env(monkeypatch)
    monkeypatch.setattr(ps, "read_counts", lambda *a: (_ for _ in ()).throw(OSError("no network")))
    assert ps.main(["alarm", "--dry-run"]) == 1
    assert pushes == []
    assert "could not count" in capsys.readouterr().out


def test_the_alarm_is_off_on_our_own_server(monkeypatch, capsys):
    monkeypatch.setenv("OFFICE_HOST_SELF_HOSTED", "1")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gitea-host.example-tailnet.ts.net:8443")  # a made-up tailnet
    monkeypatch.setattr(ps, "read_counts", lambda *a: (_ for _ in ()).throw(AssertionError("no counting")))
    assert ps.main(["alarm"]) == 0 and "full speed" in capsys.readouterr().out


def test_a_mirror_push_goes_in_calm_batches():
    assert ps.mirror_batches([f"b{i}" for i in range(23)]) == [
        [f"b{i}" for i in range(10)], [f"b{i}" for i in range(10, 20)], ["b20", "b21", "b22"]]


def test_an_office_cap_of_0_still_gets_the_ceiling():
    assert ps.capped(0, 12) == 12
    assert ps.capped(40, 12) == 12
    assert ps.capped(6, 12) == 6


def test_within_counts_a_rolling_window():
    times = [NOW - timedelta(minutes=30), NOW - timedelta(hours=5), NOW - timedelta(hours=30)]
    assert ps.within(times, NOW, 1) == 1
    assert ps.within(times, NOW, 24) == 2


def test_alarm_only_over_a_threshold():
    calm = {"prs_per_hour": 15, "issues_per_day": 60, "comments_per_day": 150, "role_runs_per_day": 400}
    assert ps.alarm_reasons(calm) == []
    busy = {**calm, "prs_per_hour": 16, "role_runs_per_day": 401}
    assert ps.alarm_reasons(busy) == ["16 pull requests opened in the last hour (limit 15)",
                                      "401 Claude role runs in 24 hours (limit 400)"]


def test_one_alert_per_day_even_if_the_labels_come_off():
    alert = {"body": ps.MARKER + "\n### Speed alarm", "user": {"login": "github-actions[bot]"},
             "created_at": "2026-10-28T02:00:00Z"}
    fake = {**alert, "user": {"login": "stranger"}, "created_at": "2026-10-28T11:00:00Z"}
    assert ps.alerted_lately([alert], NOW)
    assert not ps.alerted_lately([alert], NOW + timedelta(hours=15))
    assert not ps.alerted_lately([fake], NOW), "only the office's own alert counts"


def test_alert_names_the_reasons_and_how_to_resume():
    text = ps.alert_text(["16 pull requests opened in the last hour (limit 15)"], "dilshan")
    assert text.startswith(ps.MARKER) and "@dilshan" in text
    assert "office-paused" in text and "speed-alarm" in text and "remove both labels" in text


def test_the_manager_never_lifts_a_speed_alarm_pause():
    manager = (ROOT / "scripts" / "office_manager.py").read_text(encoding="utf-8")
    assert "platform_safety.SPEED_ALARM not in t.labels" in (ROOT / "scripts" / "office" / "queue.py").read_text(
        encoding="utf-8")  # usage_pause moved there
    assert 'platform_safety.limit("merged_per_day")' in manager
    assert 'platform_safety.capped(int(env("OFFICE_MAX_TOTAL_PRS")' in manager


def test_workflows_use_the_limits_and_skip_idle_claude_runs():
    flows = ROOT / ".github" / "workflows"
    ideas = (flows / "office-ideas.yml").read_text(encoding="utf-8")
    assert "platform_safety.py limit new_tickets_per_day" in ideas
    assert '[ "$GITHUB_EVENT_NAME" = schedule ] || [ "$backlog" -lt "$LOW" ]' not in ideas, \
        "the hourly schedule alone must not start the product manager"
    owner_by_hand = '[ "$GITHUB_EVENT_NAME" = workflow_dispatch ] && [ "$GITHUB_ACTOR" = "$OFFICE_OWNER" ]'
    assert owner_by_hand in ideas, \
        "on a schedule GITHUB_ACTOR is whoever last edited the cron, so the owner check needs workflow_dispatch"
    assert "NEW_TICKETS_PER_DAY: ${{ vars.NEW_TICKETS_PER_DAY }}" in ideas
    manager = (flows / "office-manager.yml").read_text(encoding="utf-8")
    assert "MERGED_PER_DAY: ${{ vars.MERGED_PER_DAY }}" in manager and "OPEN_PRS: ${{ vars.OPEN_PRS }}" in manager
    alarm = (flows / "office-speed-alarm.yml").read_text(encoding="utf-8")
    assert "platform_safety.py alarm" in alarm and "cron:" in alarm
    assert "OFFICE_AUTOPILOT" not in alarm, "the alarm only slows the office down, so it is always on"
