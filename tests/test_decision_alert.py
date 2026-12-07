"""Decision alerts (#2335): question first, priorities, quiet hours, the 15-minute rule. Faked send, no network."""

import io
import os
import sys
import urllib.error
from datetime import datetime

import decision_alert  # scripts/office-pc, on the path from conftest
import office_push
import pytest

TOPIC = "secret_topic-123"
# local time, as the PC's clock: the 15-minute reminder rule is quiet from 11pm to 7am
EVENING = datetime(2026, 12, 2, 19, 0).timestamp()
LATE = datetime(2026, 12, 2, 22, 59).timestamp()
NIGHT = datetime(2026, 12, 3, 2, 0).timestamp()
DAWN = datetime(2026, 12, 3, 6, 59).timestamp()
MORNING = datetime(2026, 12, 3, 7, 0).timestamp()
WORK = datetime(2026, 12, 3, 11, 0).timestamp()  # a weekday working hour: not quiet


@pytest.fixture
def sent(monkeypatch, tmp_path):
    monkeypatch.setattr(decision_alert, "STATE", tmp_path / "decision-alert-state.json")
    monkeypatch.setattr(decision_alert, "LOG", tmp_path / "decision-alert.log")
    monkeypatch.setattr(decision_alert, "LOCK", tmp_path / "decision-alert.lock")
    return []


def ask(sent, now, question="Merge #123 now?", options=("Yes", "Wait"), urgent=False, fail=False):
    def send(title, message, priority):
        if fail:
            raise urllib.error.URLError(f"https://ntfy.sh/{TOPIC} unreachable")
        sent.append((title, message, priority))

    decision_alert.run(question, list(options), urgent, send, now=now)


def flush(sent, now):
    decision_alert.run(None, [], False, lambda *a: sent.append(a), now=now)


def test_question_first_then_numbered_options(sent):
    ask(sent, EVENING, question="Merge #123\nnow?", options=["Yes, merge", "Wait"])
    title, message, priority = sent[0]
    assert title.startswith("Decision needed")
    assert message.splitlines() == ["Merge #123 now?", "1. Yes, merge", "2. Wait"]
    assert priority == "4"


def test_long_question_is_cut_to_one_line():
    line = decision_alert.body("why " * 100, ["a"]).splitlines()[0]
    assert len(line) <= decision_alert.MAX_QUESTION and line.endswith("…")


def test_urgent_is_max_priority(sent):
    ask(sent, EVENING, urgent=True)
    assert sent[0][2] == "5" and "urgent" in sent[0][0]


def test_night_hold_a_normal_alert_until_7am(sent, capsys):
    ask(sent, NIGHT)
    assert sent == [] and "decision alert held: quiet hours" in capsys.readouterr().out
    flush(sent, DAWN)
    assert sent == []  # 6:59 is still quiet: still held
    flush(sent, MORNING)
    assert [(m.splitlines()[0], p) for _, m, p in sent] == [("Merge #123 now?", "4")]
    flush(sent, MORNING + 3600)
    assert len(sent) == 1  # sent once, not again


def test_urgent_at_2am_goes_out_without_the_ring(sent):
    ask(sent, NIGHT, urgent=True)
    assert sent[0][2] == "3"


def test_quiet_hours_start_at_11pm(sent):
    ask(sent, LATE, question="Before 11pm?")
    ask(sent, LATE + 60, question="After 11pm?")
    assert [m.splitlines()[0] for _, m, _ in sent] == ["Before 11pm?"]


def test_working_hours_are_not_quiet(sent):
    ask(sent, WORK)
    ask(sent, WORK + 60, question="Urgent?", urgent=True)
    assert [p for _, _, p in sent] == ["4", "5"]


def test_a_held_alert_older_than_a_day_is_dropped_not_sent(sent, capsys):
    ask(sent, NIGHT)
    flush(sent, NIGHT + decision_alert.KEEP + 3600)  # 3am the next night: quiet, and the hold is over a day old
    flush(sent, MORNING + decision_alert.KEEP)
    assert sent == [] and "dropped: held over a day" in capsys.readouterr().out


def test_held_alerts_are_capped(sent, capsys):
    for n in range(decision_alert.PER_DAY + 3):
        ask(sent, NIGHT + n, question=f"Question {n}?")
    state = decision_alert.state_file.load(decision_alert.STATE, print)
    assert sum(bool(e.get("held")) for e in state["questions"].values()) == decision_alert.PER_DAY
    assert "not held" in capsys.readouterr().out


def test_an_overlapping_run_never_sends_the_same_alert_twice(sent, monkeypatch, capsys):
    ask(sent, NIGHT)
    monkeypatch.setattr(decision_alert, "LOCK_WAIT", 0)

    def send(*a):  # a --flush starts while this run is still pushing
        sent.append(a)
        flush(sent, MORNING)

    decision_alert.run(None, [], False, send, now=MORNING)
    flush(sent, MORNING + 60)
    assert len(sent) == 1 and "another run kept the lock" in capsys.readouterr().out
    assert not decision_alert.LOCK.exists()  # released


def test_a_stale_lock_is_broken(sent):
    decision_alert.LOCK.touch()
    old = decision_alert.time.time() - decision_alert.LOCK_STALE - 60
    os.utime(decision_alert.LOCK, (old, old))
    ask(sent, EVENING)
    assert len(sent) == 1


def test_a_cp1252_stdout_does_not_lose_the_record(sent, monkeypatch):
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    ask(sent, EVENING, question="Ship it 🚀?")
    ask(sent, EVENING + 60, question="Ship it 🚀?")
    assert len(sent) == 1  # the first push was recorded, so the second call is the 15-minute skip


def test_same_question_once_per_15_minutes_and_one_reminder(sent):
    ask(sent, EVENING)
    ask(sent, EVENING + 14 * 60)
    assert len(sent) == 1
    ask(sent, EVENING + 15 * 60)
    assert len(sent) == 2 and sent[1][1].startswith("Reminder: Merge #123 now?")
    ask(sent, EVENING + 60 * 60)
    ask(sent, EVENING + 5 * 3600, urgent=True)
    assert len(sent) == 2  # never more than 2 pushes for one question
    ask(sent, EVENING + 60, question="Another question?")
    assert len(sent) == 3  # other questions are counted on their own


def test_a_failed_push_is_not_counted_and_never_shows_the_topic(sent, capsys):
    ask(sent, EVENING, fail=True)
    out = capsys.readouterr().out
    assert "not sent" in out and TOPIC not in out and "ntfy.sh" not in out
    ask(sent, EVENING + 60)
    assert len(sent) == 1  # the next try goes out


def test_hourly_cap_across_questions(sent):
    for n in range(decision_alert.PER_HOUR + 2):
        ask(sent, EVENING + n, question=f"Question {n}?")
    assert len(sent) == decision_alert.PER_HOUR


def test_main_sends_through_office_push_without_printing_topic_or_link(sent, monkeypatch, capsys, tmp_path):
    link = "https://claude.ai/code/project/chan_X?thread=cmsg_Y"
    requests = []

    class Reply:
        def close(self):
            pass

    def urlopen(req, timeout=0):
        requests.append(req)
        return Reply()

    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", link)
    monkeypatch.setattr(decision_alert, "night", lambda now: False)
    monkeypatch.setattr(office_push, "SENT_LOG", tmp_path / "ntfy-sent.log")
    tmp_path.joinpath("ntfy-sent.log").touch()
    monkeypatch.setattr(office_push.urllib.request, "urlopen", urlopen)
    assert decision_alert.main(["--question", "Merge #123 now?", "--option", "Yes", "--option", "Wait",
                                "--urgent"]) == 0
    req = requests[0]
    assert req.full_url.endswith(TOPIC)
    assert req.get_header("Priority") == "5" and req.get_header("Click") == link
    assert req.data.decode().startswith("Merge #123 now?\n1. Yes\n2. Wait")
    out = capsys.readouterr().out + (tmp_path / "decision-alert.log").read_text(encoding="utf-8")
    out += (tmp_path / "ntfy-sent.log").read_text(encoding="utf-8")
    assert "sent" in out and TOPIC not in out and link not in out


def test_main_without_a_topic_sends_nothing(sent, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ARVEX_NTFY_TOPIC", raising=False)
    monkeypatch.setattr(decision_alert, "ENV_FILE", tmp_path / "missing.env")
    assert decision_alert.main(["--question", "Q?", "--option", "Yes"]) == 1
    assert "no ntfy topic" in capsys.readouterr().out


def test_main_needs_a_question_and_an_option(sent):
    with pytest.raises(SystemExit):
        decision_alert.main(["--question", "Q?"])

