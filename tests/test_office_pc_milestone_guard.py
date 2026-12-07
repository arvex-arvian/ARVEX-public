"""Milestone guard (#1594): fake Gitea, fake clock, no network, no push."""

import importlib.util
import pathlib
import time

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mg = load_module("milestone_guard")
gs = load_module("guard_status")

NOW = time.mktime((2026, 11, 13, 10, 0, 0, 0, 0, -1))
IDS = {"Office wiring": 1, "v0.1.0": 2, "Earning": 3}


def ticket(n, *labels, title="Something", body="", milestone=None):
    return {"number": n, "title": title, "body": body, "labels": [{"name": x} for x in labels],
            "milestone": {"title": milestone} if milestone else None}


class FakeGitea:
    def __init__(self, tickets, merged_bodies=(), milestones=IDS, fail=()):
        self.tickets = {t["number"]: t for t in tickets}
        self.prs = [{"merged_at": "2026-11-12T00:00:00Z", "body": b} for b in merged_bodies]
        self.milestones = milestones
        self.fail = set(fail)
        self.writes = []
        self.read_error = None

    def __call__(self, method, path, body=None, timeout=60):
        if self.read_error and method == "GET":
            raise self.read_error
        if method == "GET":
            page = int(path.split("page=")[1])
            if path.startswith("/issues"):
                items = [t for t in self.tickets.values() if t.get("state") != "closed"]
            elif path.startswith("/milestones"):
                items = [{"title": t, "id": i} for t, i in self.milestones.items()]
            else:
                items = self.prs
            return items if page == 1 else []
        n = int(path.split("/")[2])
        if n in self.fail:
            raise OSError("boom")
        self.writes.append((method, path, body))
        if method == "PATCH" and "milestone" in body:
            title = next(t for t, i in IDS.items() if i == body["milestone"])
            self.tickets[n]["milestone"] = {"title": title}
        if method == "PATCH" and body.get("state") == "closed":
            self.tickets[n]["state"] = "closed"
        return {}


def run_check(gitea, tmp_path, now=NOW):
    pushes, logs = [], []
    result = mg.check(gitea, lambda t, m: pushes.append((t, m)), logs.append, now, tmp_path / "state.json")
    return result, pushes, logs


def test_mapping_of_labels_and_area_to_milestone_on_sample_tickets():
    samples = [
        (ticket(1, "bug", title="Bug: mic drops"), ("milestone", "v0.1.0")),
        (ticket(2, "feature", body="area: **voice**"), ("milestone", "v0.1.0")),
        (ticket(3, "mistake"), ("milestone", "Office wiring")),
        (ticket(4, title="Red guard: runner offline"), ("milestone", "Office wiring")),
        (ticket(5, "feature", body="Size: S\narea: **Office**"), ("milestone", "Office wiring")),
        (ticket(6, "earning", "feature"), ("milestone", "Earning")),
        (ticket(7, body="area: **earning**"), ("milestone", "Earning")),
        (ticket(8, "report"), ("close", "note: a report or note, nothing left to build")),
        (ticket(9, "crypto", "feature"), ("park", "")),
        (ticket(10, "waiting-on-dilshan", "bug"), ("park", "")),
        (ticket(11, title="Just a thought"), ("unclassified", "")),
    ]
    for item, expected in samples:
        assert mg.classify(item) == expected, item["number"]


def test_a_merged_pr_that_closed_it_means_done_not_a_milestone():
    assert mg.classify(ticket(12, "bug"), {12}) == ("close", "done: a merged PR closed it")


def test_full_run_sets_milestones_closes_notes_and_leaves_parked_ones(tmp_path):
    g = FakeGitea([ticket(1, "bug"), ticket(2, "mistake"), ticket(3, "report"), ticket(4, "crypto"),
                   ticket(5, "bug", milestone="v0.1.0"), ticket(6, "feature")], merged_bodies=["Closes #6"])
    result, pushes, _ = run_check(g, tmp_path)
    assert result == "ran" and pushes == []  # everything was placeable: no push
    assert g.tickets[1]["milestone"]["title"] == "v0.1.0"
    assert g.tickets[2]["milestone"]["title"] == "Office wiring"
    assert g.tickets[3]["state"] == "closed" and g.tickets[6]["state"] == "closed"
    assert g.tickets[4]["milestone"] is None and g.tickets[4].get("state") != "closed"  # parked, untouched
    st = mg.load(tmp_path / "state.json")
    assert (st["found"], st["fixed"], st["closed"]) == (5, 2, 2)
    assert mg.summary_line(st, time.strftime("%Y-%m-%d", time.localtime(NOW))) == \
        "tickets without milestone: 5 found, 2 fixed, 2 closed, 1 parked"


def test_only_a_line_that_starts_with_closes_counts_as_done(tmp_path):
    g = FakeGitea([ticket(6, "bug"), ticket(7, "bug"), ticket(8, "bug")],
                  merged_bodies=["Part of #1594. This does not fix #6.\n> Fixes #7 was the old plan", "Fixes: #8"])
    run_check(g, tmp_path)
    assert g.tickets[6]["milestone"]["title"] == g.tickets[7]["milestone"]["title"] == "v0.1.0"
    assert g.tickets[8]["state"] == "closed"


def test_a_closed_ticket_whose_comment_fails_is_counted_closed_and_not_pushed(tmp_path):
    g = FakeGitea([ticket(3, "report")])

    def comment_fails(method, path, body=None, timeout=60):
        if method == "POST":
            raise OSError("boom")
        return g(method, path, body, timeout)

    result, pushes, logs = run_check(comment_fails, tmp_path)
    assert result == "ran" and pushes == [] and g.tickets[3]["state"] == "closed"
    st = mg.load(tmp_path / "state.json")
    assert st["closed"] == 1 and st["unclassified"] == []
    assert any("could not say why" in line for line in logs)


def test_a_second_run_the_same_day_changes_nothing(tmp_path):
    g = FakeGitea([ticket(1, "bug"), ticket(3, "report")])
    run_check(g, tmp_path)
    before = list(g.writes)
    result, _, _ = run_check(g, tmp_path, NOW + 3600)
    assert result == "done today" and g.writes == before


def test_even_without_the_daily_gate_a_rerun_finds_nothing_to_change(tmp_path):
    g = FakeGitea([ticket(1, "bug"), ticket(3, "report")])
    mg.run(g, lambda m: None)
    before = list(g.writes)
    again = mg.run(g, lambda m: None)
    assert g.writes == before and again["fixed"] == again["closed"] == 0


def test_next_day_runs_again(tmp_path):
    g = FakeGitea([])
    run_check(g, tmp_path)
    result, _, _ = run_check(g, tmp_path, NOW + 86400)
    assert result == "ran"


def test_unclassifiable_ticket_is_left_alone_and_one_push_names_its_number_only(tmp_path):
    g = FakeGitea([ticket(7, title="Secret plan sk-abc", body="no labels at all")])
    result, pushes, _ = run_check(g, tmp_path)
    assert result == "ran" and g.writes == []
    assert len(pushes) == 1 and "#7" in pushes[0][1] and "Secret" not in pushes[0][1] + pushes[0][0]
    assert mg.load(tmp_path / "state.json")["unclassified"] == [7]


def test_a_missing_milestone_in_gitea_is_unclassified_not_a_crash(tmp_path):
    g = FakeGitea([ticket(1, "bug")], milestones={"Earning": 3})
    _, pushes, _ = run_check(g, tmp_path)
    assert g.writes == [] and len(pushes) == 1


def test_one_failing_write_does_not_stop_the_rest(tmp_path):
    g = FakeGitea([ticket(1, "bug"), ticket(2, "bug")], fail={1})
    _, pushes, logs = run_check(g, tmp_path)
    assert g.tickets[2]["milestone"]["title"] == "v0.1.0" and g.tickets[1]["milestone"] is None
    assert "#1" in pushes[0][1] and any("could not change #1" in line for line in logs)


def test_a_failed_close_posts_no_comment_so_the_next_day_does_not_repeat_it(tmp_path):
    g = FakeGitea([ticket(3, "report")])

    def close_fails(method, path, body=None, timeout=60):
        if method == "PATCH":
            raise OSError("boom")
        return g(method, path, body, timeout)

    mg.run(close_fails, lambda m: None)
    mg.run(close_fails, lambda m: None)
    assert g.writes == [] and g.tickets[3].get("state") != "closed"


def test_an_unreadable_gitea_changes_nothing_and_tries_again_next_round(tmp_path):
    g = FakeGitea([ticket(1, "bug")])
    g.read_error = OSError("down")
    result, pushes, logs = run_check(g, tmp_path)
    assert result == "unreadable" and g.writes == [] and pushes == []
    assert not (tmp_path / "state.json").exists() and "skipped" in logs[0]
    g.read_error = None
    assert run_check(g, tmp_path)[0] == "ran"


def test_summary_line_says_when_today_has_not_run():
    assert mg.summary_line({}, "2026-11-13") == "tickets without milestone: not checked yet today"
    assert mg.summary_line({"date": "x", "found": 3, "fixed": 2, "closed": 1}) == \
        "tickets without milestone: 3 found, 2 fixed, 1 closed"


def test_health_page_row_shows_the_same_numbers():
    today = time.strftime("%Y-%m-%d", time.localtime(NOW))
    row = gs.milestone_row({"date": today, "found": 4, "fixed": 3, "closed": 1, "unclassified": []}, today)
    assert row["state"] == "ok" and "4 found, 3 fixed, 1 closed." in row["detail"]
    parked = gs.milestone_row({"date": today, "found": 5, "fixed": 3, "closed": 1, "parked": 1}, today)
    assert "5 found, 3 fixed, 1 closed, 1 parked" in parked["detail"]
    bad = gs.milestone_row({"date": today, "found": 1, "fixed": 0, "closed": 0, "unclassified": [9]}, today)
    assert bad["state"] == "alert"
    assert "Not checked" in gs.milestone_row(None, today)["detail"]
