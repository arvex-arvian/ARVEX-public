"""Red tickets (#1515): one open ticket per red cause, and a comeback names the ticket that failed. No Gitea."""

import importlib.util
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "red_tickets", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "red_tickets.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


@pytest.fixture(autouse=True)
def roomy_disk(monkeypatch):
    """The office PC's real disk guard file must not decide these tests."""
    monkeypatch.setattr(rt, "disk_low", lambda path=None: False)


NOW = 1_800_000_000.0


class Gitea:
    def __init__(self, issues=None, milestones=("Office wiring",)):
        self.issues = issues or {}  # number -> {"state", "title"}
        self.milestones, self.posted = milestones, []

    def __call__(self, method, path, body=None):
        if method == "POST":
            n = 2000 + len(self.posted)
            self.posted.append(body)
            self.issues[n] = {"state": "open", "title": body["title"]}
            return {"number": n}
        if path.startswith("/issues?"):
            return [{"number": n, "title": i["title"]} for n, i in self.issues.items() if i["state"] == "open"]
        if path.startswith("/issues/"):
            return self.issues.get(int(path.rsplit("/", 1)[1]))
        if path.startswith("/labels"):  # 50 a page, like Gitea: a full first page, then a short one
            filler = [{"name": f"label-{i}", "id": 100 + i} for i in range(49)]
            page = {"1": [{"name": "mistake", "id": 1}] + filler, "2": [{"name": "office-queue", "id": 2}]}
            return page.get(path.rsplit("page=", 1)[-1], [])
        return [{"title": t, "id": 7} for t in self.milestones]


def red(**found):
    return {"digest": {"found": found}}


def test_a_new_red_files_one_ticket_with_the_queue_label_and_milestone():
    gitea, state = Gitea(), red(approved="2 approved PR(s) have waited over an hour to merge (1, 2).")
    assert rt.check(gitea, lambda m: None, state, NOW) == [2000]
    sent = gitea.posted[0]
    assert sent["title"] == "Red guard: approved PRs wait over an hour to merge"
    assert sent["labels"] == [1, 2] and sent["milestone"] == 7 and "root cause" in sent["body"]
    assert rt.check(gitea, lambda m: None, state, NOW + 600) == [] and len(gitea.posted) == 1


def test_a_pause_is_not_ticketed_twice_the_burn_guard_already_filed_it():
    assert rt.causes(red(paused="The office is paused by the usage burn guard (ticket 1600)."), NOW) == {}


def test_a_red_that_lasts_past_the_hourly_recheck_still_has_only_one_ticket():
    gitea, state = Gitea(), red(slow="The last Delivery Lead round took 14 minutes, so a round was skipped.")
    rt.check(gitea, lambda m: None, state, NOW)
    assert rt.check(gitea, lambda m: None, state, NOW + 7200) == [] and len(gitea.posted) == 1


def test_a_known_cause_points_at_its_existing_ticket():
    gitea = Gitea({1518: {"state": "open", "title": "Wiring: clear the pile"}})
    assert rt.check(gitea, lambda m: None, red(sent_back="6 sent-back PR(s)."), NOW) == [] and gitea.posted == []


def test_a_red_that_comes_back_after_its_ticket_closed_names_the_old_ticket():
    gitea, state, logged = Gitea(), red(approved="x"), []
    rt.check(gitea, logged.append, state, NOW)
    gitea.issues[2000]["state"] = "closed"
    state["digest"]["found"] = {}
    rt.check(gitea, logged.append, state, NOW + 600)  # green: the fix worked for a while
    state["digest"]["found"] = {"approved": "x"}
    assert rt.check(gitea, logged.append, state, NOW + 1200) == [2001]
    assert "came back after #2000" in gitea.posted[1]["body"] and "came back after #2000" in logged[-1]
    assert gitea.posted[1]["labels"] == [1, 2]


def test_a_ticket_closed_while_its_red_never_went_away_files_nothing_new():
    gitea, state, logged = Gitea(), red(approved="x"), []
    rt.check(gitea, logged.append, state, NOW)
    gitea.issues[2000]["state"] = "closed"  # its PR merged, but the live copy is not updated yet
    for hour in range(1, 6):
        assert rt.check(gitea, logged.append, state, NOW + hour * 3600) == []
    assert len(gitea.posted) == 1 and sum("never went green" in m for m in logged) == 1


def test_a_red_that_clears_while_its_ticket_is_open_and_returns_keeps_that_ticket():
    gitea, state = Gitea(), red(slow="x")
    rt.check(gitea, lambda m: None, state, NOW)
    state["digest"]["found"] = {}
    rt.check(gitea, lambda m: None, state, NOW + 600)
    state["digest"]["found"] = {"slow": "x"}
    assert rt.check(gitea, lambda m: None, state, NOW + 1200) == [] and len(gitea.posted) == 1
    assert "cleared" not in state["red_tickets"]["digest:slow"]


def flap(gitea, state, at):
    """Close the cause's ticket, go green for a round, then red again."""
    for n in gitea.issues:
        gitea.issues[n]["state"] = "closed"
    found = state["digest"]["found"]
    state["digest"]["found"] = {}
    rt.check(gitea, lambda m: None, state, at)
    state["digest"]["found"] = found
    return rt.check(gitea, lambda m: None, state, at + 600)


def test_from_the_second_comeback_a_ticket_waits_for_dilshan_and_five_a_day_at_most():
    gitea, state, logged = Gitea(), red(slow="x"), []
    rt.check(gitea, logged.append, state, NOW)
    assert flap(gitea, state, NOW + 600) == [2001] and gitea.posted[1]["labels"] == [1, 2]
    assert flap(gitea, state, NOW + 1800) == [2002] and gitea.posted[2]["labels"] == [1]  # no office-queue
    flap(gitea, state, NOW + 3000)
    flap(gitea, state, NOW + 4200)
    assert len(gitea.posted) == 5 and flap(gitea, state, NOW + 5400) == []  # the daily cap holds
    assert flap(gitea, state, NOW + 86400) == [2005]  # a new day


def test_one_cause_that_fails_does_not_stop_the_others():
    class Failing(Gitea):
        def __call__(self, method, path, body=None):
            if method == "POST" and "approved" in body["title"]:
                raise OSError("Gitea said 500")
            return super().__call__(method, path, body)

    gitea, logged = Failing(), []
    state = red(approved="a", slow="b")
    assert rt.check(gitea, logged.append, state, NOW) == [2000]
    assert "red tickets skipped for digest:approved: OSError" in logged
    gitea.__class__ = Gitea  # Gitea answers again: the missed one is filed next round
    assert rt.check(gitea, logged.append, state, NOW + 600) == [2001]


def test_an_open_ticket_with_the_same_title_is_reused_when_state_was_lost():
    gitea = Gitea({1600: {"state": "open", "title": "Red guard: a Delivery Lead round took over 10 minutes"}})
    state = red(slow="x")
    assert rt.check(gitea, lambda m: None, state, NOW) == [] and state["red_tickets"]["digest:slow"]["number"] == 1600


def test_at_most_three_new_tickets_a_round_and_no_milestone_is_fine():
    gitea = Gitea(milestones=())
    state = {"digest": {"found": {"approved": "a", "slow": "b"}},
             "runner_guard": {"offline:DILSHAN-3": NOW - 60, "broken:PRIVATE": NOW - 60, "stuck": NOW - 600},
             "runner_now": ["broken:PRIVATE", "offline:DILSHAN-3"],
             "claude_app": {"told_down": True}}
    assert len(rt.check(gitea, lambda m: None, state, NOW)) == 3
    assert "milestone" not in gitea.posted[0]
    assert "runner:stuck" not in rt.causes(state, NOW)  # pushed 10 minutes ago, but fine this round


def test_a_low_disk_from_arvexs_disk_guard_points_at_the_disk_ticket():
    found = rt.causes({}, NOW, disk=True)
    assert list(found) == ["digest:disk"] and "low on space" in found["digest:disk"]
    assert rt.KNOWN["digest:disk"] == 1528


# --- #1763: an empty queue never starts a paid build that can't fix it ---------------------------------------------
def test_a_dry_queue_without_the_topups_word_files_a_ticket_that_is_not_queued():
    gitea, state = Gitea(), red(dry="Nothing queued can start.")  # the top-up's word is missing: still a red
    assert rt.check(gitea, lambda m: None, state, NOW) == [2000]
    sent = gitea.posted[0]
    assert sent["title"] == "Red guard: nothing queued can start"
    assert sent["labels"] == [1]  # mistake only, never office-queue
    assert "waits for Dilshan" in sent["body"]


def test_a_dry_queue_comeback_is_still_not_queued():
    gitea = Gitea({2000: {"state": "closed", "title": "Red guard: nothing queued can start"}})
    state = red(dry="Nothing queued can start.")
    state["red_tickets"] = {"digest:dry": {"number": 2000, "checked": NOW - 10, "cleared": NOW - 100}}
    rt.check(gitea, lambda m: None, state, NOW)
    assert gitea.posted and gitea.posted[0]["labels"] == [1]


def test_dry_is_no_longer_known_as_1517_and_an_old_state_entry_for_it_goes():
    assert "digest:dry" not in rt.KNOWN
    gitea = Gitea({1517: {"state": "closed", "title": "Wiring: tickets that can never start"}})
    state = red(dry="Nothing queued can start.")
    state["red_tickets"] = {"digest:dry": {"number": 1517, "checked": NOW - 7200, "cleared": NOW - 3600}}
    assert rt.check(gitea, lambda m: None, state, NOW) == [2000]
    assert "#1517" not in gitea.posted[0]["body"]  # not a "came back after #1517"
    assert state["red_tickets"]["digest:dry"]["number"] == 2000


def test_an_empty_queue_is_not_a_red_ticket():
    assert rt.causes(red(empty="The office queue is empty."), NOW) == {}


def test_other_reds_are_still_queued():
    gitea = Gitea()
    rt.check(gitea, lambda m: None, red(slow="A round took 14 minutes."), NOW)
    assert gitea.posted[0]["labels"] == [1, 2]


# --- #1539: the ticket says which Claude app alarm fired, under the same cause key --------------------------------
@pytest.mark.parametrize(("app", "words"), [
    ({"told_down": True}, "was closed, so the guard started it again"),
    ({"told_down": True, "told_still_down": True}, "was closed, so the guard started it again"),
    ({"told_down": True, "told_gave_up": True}, "won't stay open after 3 starts"),
    ({"told_quiet": True}, "is open but its Remote Control log went silent"),
])
def test_each_claude_app_alarm_has_its_own_line(app, words):
    found = rt.causes({"claude_app": app}, NOW)
    assert list(found) == ["claude_app"] and words in found["claude_app"]


def test_a_healthy_claude_app_is_not_red():
    assert rt.causes({"claude_app": {"starts": [], "last_run": NOW}}, NOW) == {}
