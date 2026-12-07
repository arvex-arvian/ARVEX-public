"""#2279: the test checklist's 15-minute reminder: quiet hours, stopping, Gitea down and a broken or lost state."""

import urllib.error

import pytest

from tests.office_pc_checklist_fakes import BODY, DAY, NOW, Gitea, checklist, pr, run, tc, ticket


@pytest.fixture
def logs(monkeypatch):
    out = []
    monkeypatch.setattr(tc, "log", out.append)
    return out


def test_reminder_every_15_minutes_but_not_in_quiet_hours(logs):
    gitea, pushes = Gitea(issues={7: ticket(7), 8: ticket(8)}), []
    st = checklist(gitea, BODY)
    run(gitea, st, hour=DAY[1], pushes=pushes)
    run(gitea, st, hour=5, pushes=pushes)
    assert pushes == []
    run(gitea, st, pushes=pushes)
    run(gitea, st, now=NOW + 10 * 60, pushes=pushes)
    run(gitea, st, now=NOW + 15 * 60, pushes=pushes)
    assert pushes == ["2 of 2 left to test: #50"] * 2


@pytest.mark.parametrize("gone", ["closed", "deleted"])
def test_a_checklist_closed_or_deleted_by_hand_stops_the_reminders(logs, gone):
    real, pushes = Gitea(issues={7: ticket(7), 8: ticket(8)}), []
    st = checklist(real, BODY)
    if gone == "closed":
        real.issues[50]["state"] = "closed"

    def gitea(method, path, body=None):
        if gone == "deleted" and path == "/issues/50":
            raise urllib.error.HTTPError(path, 404, "Not Found", None, None)
        return real(method, path, body)

    run(gitea, st, pushes=pushes)
    assert "open" not in st and pushes == []


def test_gitea_down_still_reminds_with_the_last_counts(logs):
    pushes = []
    run(Gitea(down=True), {"open": 50, "total": 3, "left": 1}, pushes=pushes)
    assert pushes == ["1 of 3 left to test: #50"] and any("poll skipped (OSError)" in x for x in logs)


def test_a_broken_state_file_does_not_stop_the_reminders(logs, tmp_path):
    path = tmp_path / "test_checklist_state.json"
    tc.state_file.save(path, {"open": 50, "total": 2, "left": 2}, logs.append)
    path.write_text("", encoding="utf-8")  # cut off mid-write, as on 14 Nov (#1647)
    gitea, pushes = Gitea(issues={7: ticket(7), 8: ticket(8)}), []
    checklist(gitea, BODY)
    run(gitea, tc.state_file.load(path, logs.append), pushes=pushes)
    assert pushes == ["2 of 2 left to test: #50"]


def test_a_lost_state_takes_the_open_checklist_back_without_refiling_his_comments(logs):
    gitea = Gitea([pr(10, "Closes #9")], issues={7: ticket(7), 8: ticket(8)},
                  comments={50: [{"id": 2, "user": {"login": "dilshan"}, "body": "old bug, already filed"}]})
    checklist(gitea, BODY)
    pushes = []
    st = run(gitea, {}, pushes=pushes)
    assert st["open"] == 50 and st["seen"] == [2] and gitea.created == []  # no bug refiled, no second checklist
    assert pushes == ["2 of 2 left to test: #50"]
    gitea.issues[50]["state"] = "closed"
    run(gitea, st, now=NOW + 3600)
    assert gitea.created == []  # the next one still waits a day from the one taken back


def test_only_a_dated_checklist_title_is_taken_back(logs):
    gitea = Gitea(issues={60: {"number": 60, "state": "open", "title": "Test checklist ideas", "body": "",
                               "created_at": "2026-12-01T09:00:00Z"}})
    assert "open" not in run(gitea, {})


def test_a_look_alike_checklist_opened_by_someone_else_is_not_taken_back(logs):
    gitea = Gitea(issues={7: ticket(7)})
    checklist(gitea, "- [x] **x**: y <!-- f:#7 prs: -->")
    gitea.issues[50]["user"] = {"login": "someone-else"}
    run(gitea, {})
    assert gitea.issues[7]["state"] == "open" and gitea.patched == []


def test_a_lost_state_starts_the_next_one_at_the_hidden_cutoff_so_rolled_over_prs_are_listed(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)})
    cutoff = NOW - 5 * 3600  # before the checklist was opened (09:00): PRs after it rolled over
    checklist(gitea, BODY + f"\n\n<!-- next:{cutoff:.3f} -->")
    st = run(gitea, {})
    assert st["open"] == 50 and st["since"] == cutoff and st["keys"] == ["f:#7", "f:#8"]
