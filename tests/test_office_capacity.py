from datetime import datetime, timedelta, timezone

from scripts.office_capacity import group_of, spans, summary, table

NOW = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)


def job(name, start_h_ago, end_h_ago=None, conclusion="success"):
    def stamp(h):
        return (NOW - timedelta(hours=h)).isoformat().replace("+00:00", "Z")
    return {"name": name, "started_at": stamp(start_h_ago),
            "completed_at": stamp(end_h_ago) if end_h_ago is not None else None, "conclusion": conclusion}


def test_jobs_are_grouped_by_their_last_name_part():
    assert group_of("developer") == "Developers"
    assert group_of("fix (map[number:597])") == "Developers"
    assert group_of("review / code-reviewer") == "Reviewers"
    assert group_of("review / fix") == "Developers"
    assert group_of("recheck (map[number:591])") == "Reviewers"
    assert group_of("find") == "" and group_of("test (ubuntu-latest, 3.12)") == ""


def test_busy_and_idle_time():
    start = NOW - timedelta(hours=10)
    s = summary([(NOW - timedelta(hours=9), NOW - timedelta(hours=7)),
                 (NOW - timedelta(hours=8), NOW - timedelta(hours=6))], start, NOW)
    assert s["busy_h"] == 4 and s["most"] == 2
    assert round(s["covered"], 2) == 0.3  # 3 of 10 hours with someone at work
    assert s["longest_idle_h"] == 6  # the last 6 hours nobody worked


def test_running_and_skipped_jobs():
    got = spans([job("developer", 2), job("approver", 3, 1, conclusion="skipped"), job("find", 5, 4)],
                NOW - timedelta(hours=24), NOW)
    assert got["Developers"] == [(NOW - timedelta(hours=2), NOW)]
    assert got["Reviewers"] == [] and got["Planning"] == []


def test_table():
    text = table([job("developer", 30, 20), job("review / qa-tester", 3, 2)], NOW, 24)
    assert "| Developers | 4.0 h | 17% | 1 | 20.0 h |" in text  # cut to the 24-hour window
    assert "| Reviewers | 1.0 h | 4% | 1 | 21.0 h |" in text
    assert "| Planning | 0.0 h | 0% | 0 | 24.0 h |" in text
