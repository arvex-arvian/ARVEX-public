from datetime import datetime, timezone

from scripts.office_board import (
    AREA,
    DEVELOPER,
    EPIC,
    ETA,
    SIZE,
    STAGE,
    TYPE,
    board_changes,
    details_of,
    on_board,
    stage_of,
)

NOW = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)


def issue(number, *labels, state="OPEN", title="Ticket", closed_at=None):
    return {"number": number, "title": title, "state": state, "closedAt": closed_at,
            "labels": [{"name": label} for label in labels]}


def test_stage_follows_the_labels():
    assert stage_of(issue(1)) == "Backlog"
    assert stage_of(issue(2, "in-progress", "dev: Ava")) == "In progress"
    assert stage_of(issue(3, "in-review")) == "In review"
    assert stage_of(issue(4, "needs-info")) == "Blocked"
    assert stage_of(issue(5, "office-failed")) == "Backlog"  # one failure still gets a retry
    assert stage_of(issue(6, "office-failed", "office-retried")) == "Blocked"
    assert stage_of(issue(7, "idea")) == "Ideas"
    assert stage_of(issue(8, "idea", "office-queue")) == "Backlog"
    assert stage_of(issue(9, "in-progress", state="CLOSED")) == "Done"


def test_board_shows_open_tickets_epics_and_recent_done_ones():
    assert on_board(issue(1), NOW)
    assert on_board(issue(2, title="Epic: Phase 5"), NOW)
    assert on_board(issue(3, state="CLOSED", closed_at="2026-10-20T12:00:00Z"), NOW)
    assert not on_board(issue(4, state="CLOSED", closed_at="2026-10-01T12:00:00Z"), NOW)


def test_changes_add_new_tickets_and_only_touch_fields_that_differ():
    issues = [issue(1, "in-progress", "dev: Ava"), issue(2), issue(3, "in-review", "dev: Ben")]
    items = {2: {STAGE: "Backlog", DEVELOPER: ""}, 3: {STAGE: "In progress", DEVELOPER: "Ben"}}
    changes = [c for c in board_changes(issues, items, NOW) if c[1] in (STAGE, DEVELOPER)]
    assert changes == [(1, STAGE, "In progress"), (1, DEVELOPER, "Ava"), (3, STAGE, "In review")]


def test_a_retried_ticket_clears_the_old_developer():
    have = {5: {STAGE: "Backlog", DEVELOPER: "Cleo", TYPE: "Task"}}
    assert board_changes([issue(5)], have, NOW) == [(5, DEVELOPER, "")]


def test_details_come_from_labels_and_body():
    body = ("Part of Phase 3 (epic #161), area: **Brain: Claude or local**.\n"
            "**Size:** M · **ETA:** 40 min · **Owner role:** backend-developer")
    t = {**issue(170, "feature"), "body": body}
    assert details_of(t, {161: "Epic: Phase 3"}) == {
        TYPE: "Feature", SIZE: "M", EPIC: "#161 Epic: Phase 3", AREA: "Brain: Claude or local", ETA: "40 min"}
    assert details_of(issue(161, "epic"), {})[TYPE] == "Epic"
    assert details_of(issue(5, "bug", "size: S"), {})[SIZE] == "S"
    assert details_of(issue(6, "idea"), {})[TYPE] == "Idea"
    assert details_of(issue(7, "idea", "bug"), {})[TYPE] == "Bug"


def test_dry_run_never_creates_the_project(monkeypatch):
    import scripts.office_board as board

    calls = []

    def fake(query, **variables):
        calls.append(query)
        return {"user": {"id": "U", "projectsV2": {"nodes": []}}}

    monkeypatch.setattr(board, "graphql", fake)
    assert board.find_project("me", "ARVEX office", "me/ARVEX", create=False) is None
    assert not any("mutation" in q for q in calls)


def test_items_are_read_page_by_page(monkeypatch):
    import scripts.office_board as board

    def node(number, stage):
        return {"id": f"I{number}", "content": {"number": number, "repository": {"nameWithOwner": "me/ARVEX"}},
                "f0": {"name": stage}, "f1": None, "f6": {"text": "40 min"}}

    pages = [
        {"pageInfo": {"hasNextPage": True, "endCursor": "c1"}, "nodes": [node(1, "Backlog")]},
        {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [node(2, "Done")]},
    ]
    seen = []

    def fake(query, **variables):
        seen.append(variables.get("after"))
        return {"node": {"items": pages[len(seen) - 1]}}

    monkeypatch.setattr(board, "graphql", fake)
    items = board.read_items("P", "me/ARVEX")
    assert seen == [None, "c1"]
    assert items[1]["id"] == "I1" and items[1][STAGE] == "Backlog" and items[1][DEVELOPER] == ""
    assert items[2][STAGE] == "Done" and items[2][ETA] == "40 min"


def test_dry_run_never_creates_a_missing_field(monkeypatch):
    import scripts.office_board as board

    def fail(query, **variables):
        raise AssertionError("a dry run must not call GitHub to create anything")

    monkeypatch.setattr(board, "graphql", fail)
    project = {"id": "P", "fields": {"nodes": [{"id": "F", "name": DEVELOPER, "options": []}]}}
    assert board.ensure_field(project, STAGE, board.STAGES, create=False) is None
    assert board.ensure_field(project, DEVELOPER, {}, create=False)["id"] == "F"


def test_graphql_errors_carry_githubs_message(monkeypatch):
    import subprocess

    import pytest

    import scripts.office_board as board

    def failed(args, **kw):
        return subprocess.CompletedProcess(args, 1, stdout='{"errors":[{"message":"Name has already been taken"}]}',
                                           stderr="gh: Name has already been taken")
    monkeypatch.setattr(board.subprocess, "run", failed)
    with pytest.raises(board.GraphQLError, match="already been taken"):
        board.graphql("mutation { x }")

    def errors_with_ok_exit(args, **kw):
        body = '{"data":null,"errors":[{"message":"bad field"}]}'
        return subprocess.CompletedProcess(args, 0, stdout=body, stderr="")
    monkeypatch.setattr(board.subprocess, "run", errors_with_ok_exit)
    with pytest.raises(board.GraphQLError, match="bad field"):
        board.graphql("query { x }")

    def partial(args, **kw):  # partial data plus errors is still used
        body = '{"data":{"x":1},"errors":[{"message":"one field missing"}]}'
        return subprocess.CompletedProcess(args, 0, stdout=body, stderr="")
    monkeypatch.setattr(board.subprocess, "run", partial)
    assert board.graphql("query { x }") == {"x": 1}


def test_kind_is_not_githubs_reserved_type_field():
    assert TYPE == "Kind"
