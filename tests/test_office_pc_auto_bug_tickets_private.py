"""Auto bug tickets for two laptops (#1905): DILSHAN's and PRIVATE's feeds, each ticket marked with its laptop."""

import json

import pytest

from .test_office_pc_auto_bug_tickets import CRASH, NOW, Gitea, abt


def run_two(tmp_path, dilshan, private, gitea, now=NOW, private_beat=None, host="private"):
    feed = tmp_path / "events.json"
    feed.write_text(json.dumps({"host": "dilshan", "beat": now, "events": dilshan}), encoding="utf-8")
    if private is not None:
        (tmp_path / "events-private.json").write_text(json.dumps(
            {"host": host, "beat": now if private_beat is None else private_beat, "events": private}),
            encoding="utf-8")
    return abt.run(gitea, lambda m: None, now=now, feed=feed, state_file=tmp_path / "state.json")


def test_a_private_crash_becomes_a_ticket_marked_private(tmp_path):
    g = Gitea()
    assert run_two(tmp_path, [], [CRASH], g) == ["filed #100"]
    t = g.issues[100]
    assert t["title"] == "Bug: [PRIVATE] ARVEX crashed" and t["body"].startswith("Laptop: PRIVATE")
    assert t["labels"] == [1, 2, 3]  # a crash is high priority on either laptop
    assert run_two(tmp_path, [], [CRASH], g, now=NOW + 600) == []  # not news twice


def test_the_same_crash_on_both_laptops_makes_two_marked_tickets(tmp_path):
    g = Gitea()
    assert run_two(tmp_path, [CRASH], [CRASH], g) == ["filed #100", "filed #101"]
    assert {i["title"] for i in g.issues.values()} == {"Bug: ARVEX crashed", "Bug: [PRIVATE] ARVEX crashed"}
    assert any(i["body"].startswith("Laptop: DILSHAN") for i in g.issues.values())


@pytest.mark.parametrize("kwargs", [
    {"private": None},  # no file: no data
    {"private_beat": NOW - 600},  # stale: no data, not a ticket
    {"host": "dilshan"},  # a file that says it isn't PRIVATE's
])
def test_a_missing_stale_or_mislabelled_private_feed_makes_no_ticket(tmp_path, kwargs):
    g = Gitea()
    args = {"private": [CRASH], **kwargs}
    assert run_two(tmp_path, [], args.pop("private"), g, **args) == [] and not g.issues


def test_a_missing_dilshan_feed_never_hides_a_private_crash(tmp_path):
    g = Gitea()
    (tmp_path / "events-private.json").write_text(
        json.dumps({"host": "private", "beat": NOW, "events": [CRASH]}), encoding="utf-8")
    logs = []
    got = abt.run(g, logs.append, now=NOW, feed=tmp_path / "events.json", state_file=tmp_path / "state.json")
    assert got == ["filed #100"] and g.issues[100]["title"].startswith("Bug: [PRIVATE]")
    assert any("DILSHAN skipped" in m for m in logs)
    assert abt.run(g, logs.append, now=NOW, feed=tmp_path / "nofile.json", state_file=tmp_path / "s2.json",
                   private_feed=tmp_path / "none.json") == ["skipped"]


def test_an_unreadable_private_feed_never_blocks_dilshans(tmp_path):
    g = Gitea()
    (tmp_path / "events-private.json").write_text("{broken", encoding="utf-8")
    logs = []
    feed = tmp_path / "events.json"
    feed.write_text(json.dumps({"beat": NOW, "events": [CRASH]}), encoding="utf-8")
    assert abt.run(g, logs.append, now=NOW, feed=feed, state_file=tmp_path / "state.json") == ["filed #100"]
    assert any("PRIVATE feed" in m for m in logs)
