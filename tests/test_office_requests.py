"""Dilshan's own office requests (#1060): the saved ticket numbers, and office_control remembering them."""

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from arvex.skills import SkillContext
from arvex.skills.office_control import OfficeControlSkill
from arvex.watch import office_requests
from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import MergedFacts
from arvex.watch.office_requests import (
    KEEP_FOR,
    MAX_TICKETS,
    give_back,
    ready_line,
    ready_tickets,
    remember,
    take_ready,
)
from tests.test_skill_office_control import FakeGitea

NOW = datetime(2026, 10, 29, 10, 0, tzinfo=timezone.utc)


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def saved(path):
    return json.loads(path.read_text(encoding="utf-8"))["tickets"]


# --- the saved list ----------------------------------------------------------
def test_remember_keeps_numbers_and_times_and_refreshes_a_repeat(tmp_path):
    path = tmp_path / "office_requests.json"
    remember(path, [1022], ago(60))
    remember(path, [1046, 1022], ago(5))
    assert saved(path) == {"1022": "2026-10-29T09:55:00Z", "1046": "2026-10-29T09:55:00Z"}


def test_at_most_fifty_the_newest_kept(tmp_path):
    path = tmp_path / "office_requests.json"
    for n in range(1, MAX_TICKETS + 6):
        remember(path, [n], ago(1000 - n))
    kept = {int(k) for k in saved(path)}
    assert len(kept) == MAX_TICKETS and kept == set(range(6, MAX_TICKETS + 6))


def test_each_kept_for_fourteen_days(tmp_path):
    path = tmp_path / "office_requests.json"
    remember(path, [1], NOW - KEEP_FOR)
    remember(path, [2], NOW - KEEP_FOR + timedelta(minutes=1))
    remember(path, [3], NOW)
    assert set(saved(path)) == {"2", "3"}
    merged = (MergedFacts(NOW, frozenset({1, 2})),)
    assert take_ready(path, merged, NOW + timedelta(minutes=2)) == {}  # 2 has expired by now
    assert set(saved(path)) == {"3"}


def test_take_ready_takes_each_once(tmp_path):
    path = tmp_path / "office_requests.json"
    remember(path, [1022, 1046], ago(60))
    merged = (MergedFacts(ago(1), frozenset({1046, 7})), MergedFacts(ago(2), frozenset({1022})))
    assert take_ready(path, merged, NOW) == {1022: ago(60), 1046: ago(60)}
    assert saved(path) == {}
    assert take_ready(path, merged, NOW) == {}


def test_given_back_tickets_keep_their_times_and_are_ready_again(tmp_path):
    path = tmp_path / "office_requests.json"
    remember(path, [1022, 1046], ago(60))
    merged = (MergedFacts(ago(1), frozenset({1022, 1046})),)
    taken = take_ready(path, merged, NOW)
    remember(path, [1046], NOW)  # asked again meanwhile: the newer time stays
    give_back(path, taken, NOW)
    assert saved(path) == {"1022": "2026-10-29T09:00:00Z", "1046": "2026-10-29T10:00:00Z"}
    assert list(take_ready(path, merged, NOW)) == [1022]


def test_ready_needs_a_merge_after_the_request():
    asked = {1022: ago(30), 1046: ago(30)}
    merged = [MergedFacts(ago(40), frozenset({1022})), MergedFacts(ago(30), frozenset({1046}))]
    assert ready_tickets(asked, merged) == [1046]
    assert ready_tickets(asked, []) == []


def test_take_ready_without_a_file_writes_nothing(tmp_path):
    path = tmp_path / "office_requests.json"
    assert take_ready(path, (MergedFacts(NOW, frozenset({1})),), NOW) == {} and not path.exists()


@pytest.mark.parametrize("text", ["not json", "[]", '{"v": 2, "tickets": {}}', '{"v": 1, "tickets": []}'])
def test_a_broken_file_starts_afresh(tmp_path, caplog, text):
    path = tmp_path / "office_requests.json"
    path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        remember(path, [5], NOW)
    assert saved(path) == {"5": "2026-10-29T10:00:00Z"} and "can't be read" in caplog.text


def test_bad_entries_are_skipped(tmp_path):
    path = tmp_path / "office_requests.json"
    path.write_text(json.dumps({"v": 1, "tickets": {"x": "2026-10-29T09:00:00Z", "0": "2026-10-29T09:00:00Z",
                                                    "7": "yesterday", "8": "2026-10-29T09:00:00", "9": 5,
                                                    "10": "2026-10-29T09:00:00Z"}}), encoding="utf-8")
    remember(path, [], NOW)
    assert saved(path) == {"10": "2026-10-29T09:00:00Z"}


@pytest.mark.parametrize("numbers, line", [
    ([1022], "Your request is ready: ticket 1022 is merged."),
    ([1022, 1046], "Two of your requests are ready: tickets 1022 and 1046 are merged."),
    ([1022, 1046, 1050], "Three of your requests are ready: tickets 1022, 1046 and 1050 are merged."),
    ([1, 2, 3, 4], "Four of your requests are ready."),
    (list(range(1, 13)), "12 of your requests are ready."),
])
def test_ready_lines_match_the_wording(numbers, line):
    assert ready_line(numbers) == line


# --- office_control remembers what he asked for ------------------------------
def control(tmp_path):
    gitea = FakeGitea()
    skill = OfficeControlSkill(gitea, requests_path=tmp_path / "office_requests.json", now=lambda: NOW)
    return skill, gitea, SkillContext()


async def test_steer_and_queue_remember_the_ticket(tmp_path):
    skill, gitea, ctx = control(tmp_path)
    gitea.add(932)
    gitea.add(933)
    assert await skill.run(ctx, ("steer", 932)) == "Ticket 932 goes first."
    assert await skill.run(ctx, ("queue", 933)) == "Ticket 933 is queued."
    assert await skill.run(ctx, ("queue", 70)) == "Ticket 70 is already being built."  # still his request
    assert set(saved(tmp_path / "office_requests.json")) == {"932", "933", "70"}


async def test_a_ticket_that_isnt_open_is_not_remembered(tmp_path):
    skill, gitea, ctx = control(tmp_path)
    assert await skill.run(ctx, ("queue", 71)) == "Ticket 71 isn't an open ticket."
    assert await skill.run(ctx, ("steer", 99999)) == "There's no ticket 99999."
    assert not (tmp_path / "office_requests.json").exists()


async def test_start_working_remembers_only_the_tickets_it_queued(tmp_path):
    skill, gitea, ctx = control(tmp_path)
    for n in (80, 81, 82):
        gitea.add(n, "earning")
    gitea.add(83, "earning", "needs-info")  # held: not queued, so not his request
    gitea.fail_labels_after = 2
    assert await skill.run(ctx, "start") == ("I queued 2 of 3 earning tickets before the office's server stopped "
                                             "answering.")
    assert set(saved(tmp_path / "office_requests.json")) == {"80", "81"}


async def test_a_failed_save_never_changes_the_reply(tmp_path, monkeypatch, caplog):
    skill, gitea, ctx = control(tmp_path)
    gitea.add(932)

    def broken(*args):
        raise PermissionError("locked")

    monkeypatch.setattr("arvex.skills.office_control.remember", broken)
    with caplog.at_level(logging.WARNING):
        assert await skill.run(ctx, ("queue", 932)) == "Ticket 932 is queued."
    assert "Couldn't save the office requests" in caplog.text


async def test_a_gitea_failure_remembers_nothing(tmp_path):
    skill, gitea, ctx = control(tmp_path)
    gitea.fail = GiteaError(None)
    assert await skill.run(ctx, ("queue", 932)) == "I can't reach the office's server right now."
    assert not (tmp_path / "office_requests.json").exists()


def test_the_path_comes_from_the_database_folder(tmp_path):
    from types import SimpleNamespace

    skill = OfficeControlSkill()
    skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.requests_path == tmp_path / office_requests.SAVED_FILE
