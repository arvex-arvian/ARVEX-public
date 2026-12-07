"""One unreadable ticket timeline must not stop the queue top-up, and runs that can't read Gitea get told (#1725).

From 15 to 18 Nov one ticket's timeline came back in an odd shape, every hourly run ended "unreadable", nothing was
queued and nobody was told. Fake Gitea, fake ntfy, fake clock.
"""

import json

import pytest

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import ReadOnlyGitea
from scripts.office_queue_topup import read_office
from tests.test_office_queue_topup import NOW, SETTINGS, FakeGitea, World, issue

UNREADABLE_PUSH = "The office queue top-up couldn't read Gitea 3 runs in a row, so nothing is queued."
RECOVERED_PUSH = "Back to normal: the office queue top-up reads Gitea again."


class OddGitea(FakeGitea):
    """FakeGitea that can answer a path with something that isn't a list."""

    def __init__(self):
        super().__init__()
        self.odd = {}  # path -> the answer

    async def call(self, method, path, params=None, body=None):
        if method == "GET" and path in self.odd:
            self.calls.append((method, path, params))
            return self.odd[path]
        return await super().call(method, path, params, body)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.gitea = OddGitea()
    return w


def break_timeline(world, how, number=100):
    path = f"/issues/{number}/timeline"
    if how == "odd":
        world.gitea.odd[path] = {"message": "not a list"}
    else:
        world.gitea.broken[path] = GiteaError(500)


# -- one bad timeline skips only its ticket

@pytest.mark.parametrize("how", ["odd", "http 500"])
async def test_a_bad_timeline_skips_that_ticket_and_the_rest_still_get_queued(world, how):
    world.gitea.issues = [issue(100, "office-queue"), issue(101, "office-queue"), issue(500), issue(501)]
    break_timeline(world, how)
    out = await world.run()
    assert world.gitea.posts == [500, 501]
    assert "ready 1;" in out and "timeline unreadable, skipped: #100" in out  # #100 isn't counted as ready


@pytest.mark.parametrize("how", ["odd", "http 500"])
async def test_a_ticket_whose_timeline_cant_be_read_is_never_counted_as_queued(world, how):
    world.gitea.issues = [issue(100, "office-queue"), issue(101, "office-queue")]
    break_timeline(world, how)
    office = await read_office(ReadOnlyGitea(world.gitea), SETTINGS)
    by_number = {t.number: t for t in office.tickets}
    assert office.unread_timelines == (100,)
    assert by_number[100].queued_by_owner is False and by_number[101].queued_by_owner is True


async def test_a_bad_timeline_and_bad_comments_are_both_named(world):
    world.gitea.issues = [issue(100, "office-queue"), issue(500, created_at="2026-01-01T00:00:00Z"), issue(501)]
    break_timeline(world, "odd")
    world.gitea.broken["/issues/500/comments"] = GiteaError(500)
    out = await world.run()
    assert world.gitea.posts == [501]
    assert "timeline unreadable, skipped: #100; comments unreadable, skipped: #500" in out


async def test_a_dry_run_names_the_skipped_timeline_too(world):
    world.gitea.issues = [issue(100, "office-queue"), issue(500)]
    break_timeline(world, "odd")
    out = await world.run(dry_run=True)
    assert world.gitea.posts == [] and "would add: #500" in out and "timeline unreadable, skipped: #100" in out


@pytest.mark.parametrize("path", ["/issues", "/pulls", "/labels"])
async def test_an_odd_issue_pr_or_label_list_still_ends_the_run(world, path):
    world.gitea.issues = [issue(500)]
    world.gitea.odd[path] = {"message": "not a list"}
    out = await world.run()
    assert world.gitea.posts == [] and f"unreadable: {path} came back in an odd shape" in out


# -- the alert for runs that can't read Gitea

def unreadable(world):
    world.gitea.broken["/issues"] = GiteaError(500)


def readable(world):
    world.gitea.broken.pop("/issues", None)
    world.gitea.issues = [issue(n, "office-queue") for n in (100, 101, 102)]  # three ready: no "queue dry" push


async def test_three_unreadable_runs_in_a_row_push_once_and_a_clean_run_pushes_recovered(world):
    unreadable(world)
    await world.run()
    await world.run(minutes=60)
    assert world.ntfy.sent == [] and world.saved()["unreadable_runs"] == 2
    out = await world.run(minutes=60)
    assert world.ntfy.sent == [UNREADABLE_PUSH] and "push: sent" in out
    await world.run(minutes=60)
    assert len(world.ntfy.sent) == 1 and world.saved()["unreadable_runs"] == 4  # told once, not every hour

    readable(world)
    await world.run(minutes=60)
    assert world.ntfy.sent == [UNREADABLE_PUSH, RECOVERED_PUSH]
    assert world.saved()["unreadable_runs"] == 0 and world.saved()["problems"] == {}
    await world.run(minutes=60)
    assert len(world.ntfy.sent) == 2


async def test_a_clean_run_resets_the_count(world):
    for setup in (unreadable, unreadable, readable, unreadable, unreadable):
        setup(world)
        await world.run(minutes=60)
    assert world.ntfy.sent == [] and world.saved()["unreadable_runs"] == 2


async def test_a_switched_off_top_up_is_not_counted_as_unreadable(world):
    unreadable(world)
    await world.run()
    world.gitea.variables["OFFICE_AUTO_QUEUE"] = "false"
    await world.run(minutes=60)
    assert world.saved()["unreadable_runs"] == 0


async def test_one_bad_timeline_is_not_an_unreadable_run(world):
    for _ in range(3):
        world.gitea.issues = [issue(100, "office-queue"), *(issue(n, "office-queue") for n in (101, 102, 103))]
        break_timeline(world, "odd")
        await world.run(minutes=60)
    assert world.ntfy.sent == [] and world.saved()["unreadable_runs"] == 0


async def test_a_dry_run_never_pushes_and_never_changes_the_count(world):
    unreadable(world)
    await world.run()
    await world.run(minutes=60)
    out = await world.run(minutes=60, dry_run=True)
    assert world.ntfy.sent == [] and "would send" in out and world.saved()["unreadable_runs"] == 2
    readable(world)
    await world.run(minutes=1, dry_run=True)
    assert world.saved()["unreadable_runs"] == 2


async def test_a_push_ntfy_refuses_is_tried_again_on_the_next_run(world):
    async def refuses(text, urgency):
        return False

    unreadable(world)
    world.ntfy.send = refuses
    for _ in range(3):
        await world.run(minutes=60)
    assert "queue_unreadable" in world.saved()["problems"]
    assert world.saved()["problems"]["queue_unreadable"]["told"] is None
    del world.ntfy.send
    await world.run(minutes=60)
    assert world.ntfy.sent == ["The office queue top-up couldn't read Gitea 4 runs in a row, so nothing is queued."]


# -- the state file

async def test_a_state_file_from_before_the_count_still_keeps_the_hour(world):
    world.state_path.write_text(json.dumps({"v": 1, "problems": {}, "cooldown": {},
                                            "last_run": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}), encoding="utf-8")
    assert await world.run(minutes=5) is None


@pytest.mark.parametrize("count", [-1, "2", 2.5, True, None])
async def test_a_broken_count_starts_afresh(world, count):
    world.state_path.write_text(json.dumps({"v": 1, "problems": {}, "cooldown": {}, "unreadable_runs": count,
                                            "last_run": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}), encoding="utf-8")
    unreadable(world)
    assert await world.run(minutes=5) is not None  # the broken file's last_run isn't trusted
    assert world.saved()["unreadable_runs"] == 1


async def test_an_unknown_key_in_the_state_file_still_starts_afresh(world):
    world.state_path.write_text(json.dumps({"v": 1, "problems": {}, "cooldown": {}, "other": 1,
                                            "last_run": NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}), encoding="utf-8")
    assert await world.run(minutes=5) is not None
