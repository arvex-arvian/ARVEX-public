"""#2275: every office ticket gets a milestone, and a queued ticket with none gets one every round.

Fake Gitea and a fake clock, like tests/test_office_pc_milestone_guard.py. No network, no push.
"""

import importlib.util
import pathlib
import sys
import time

import pytest

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(HERE))  # the guards import bug_milestone and queue_milestones by name, as on the office PC


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look their module up while the class is built
    spec.loader.exec_module(mod)
    return mod


bg, qe, mg = load("burn_guard"), load("queue_empty"), load("milestone_guard")
NOW = time.mktime((2026, 11, 30, 17, 0, 0, 0, 0, -1))
IDS = {"Office wiring": 1, "v0.1.0": 2, "Earning": 3}


class Gone(Exception):
    status = 404


def ticket(n, *labels, milestone=None, pr=False):
    item = {"number": n, "title": f"Ticket {n}", "labels": [{"name": x} for x in labels],
            "milestone": {"title": milestone} if milestone else None}
    return {**item, "pull_request": {"merged": False}} if pr else item


class Gitea:
    def __init__(self, tickets=(), bot="Earning, Office wiring", milestones=IDS, fail=(), office=...):
        self.tickets = {t["number"]: t for t in tickets}
        self.bot, self.milestones, self.fail = bot, milestones, set(fail)
        self.office = bot if office is ... else office  # OFFICE_MILESTONES; the mirror is kept equal unless a test says
        self.posts, self.patches = [], []
        self.comments, self.comment_reads, self.comment_fail = {}, [], set()

    def __call__(self, method, path, body=None, timeout=60):
        if path.endswith("/comments"):
            n = int(path.split("/")[2])
            if n in self.comment_fail:
                raise OSError("boom")
            if method == "GET":
                self.comment_reads.append(n)
                return [{"body": b} for b in self.comments.get(n, [])]
            assert method == "POST"
            self.comments.setdefault(n, []).append(body["body"])
            return {}
        if method == "GET" and path.startswith("/actions/variables/"):
            listed = {"OFFICE_BOT_QUEUE_MILESTONES": self.bot, "OFFICE_MILESTONES": self.office}[path.split("/")[-1]]
            if listed is None:  # not set
                raise Gone
            if isinstance(listed, Exception):
                raise listed
            return {"data": listed}
        if method == "GET" and path.startswith("/milestones"):
            if isinstance(self.milestones, Exception):
                raise self.milestones
            items = [{"title": t, "id": i} for t, i in self.milestones.items()]
            return items if "page=1" in path or "page=" not in path else []
        if method == "GET" and path.startswith("/labels"):
            return [{"name": "office-paused", "id": 69}, {"name": "waiting-on-dilshan", "id": 7}] \
                if "page=1" in path or "page=" not in path else []
        if method == "GET" and path.startswith("/issues?"):
            if "labels=office-paused" in path or "labels=waiting-on-dilshan" in path:
                return []
            items = list(self.tickets.values())  # also unlabelled ones: Gitea drops an unknown label filter
            return items if "page=1" in path else []
        if method == "POST" and path == "/issues":
            self.posts.append(body)
            return {"number": 900}
        if method == "PATCH":
            n = int(path.split("/")[2])
            if n in self.fail:
                raise OSError("boom")
            self.patches.append((n, body["milestone"]))
            title = next(t for t, i in IDS.items() if i == body["milestone"])
            self.tickets[n]["milestone"] = {"title": title}
            return {}
        raise AssertionError(f"{method} {path}")


# ---------------------------------------------------------------- the filers


def test_the_burn_guard_files_its_pause_ticket_in_office_wiring(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None: bg.Burn(60, 40, 0))
    gitea, logs = Gitea(), []
    assert bg.check(gitea, lambda t, m: None, logs.append, {}) == "paused #900"
    assert gitea.posts[0]["milestone"] == 1 and gitea.posts[0]["labels"] == [69]


def test_the_queue_empty_ask_is_filed_in_office_wiring():
    gitea, logs = Gitea(), []
    assert qe.ask(gitea, logs.append, {"digest": {"found": {"empty": qe.EMPTY}}}, NOW) == 900
    assert gitea.posts[0]["milestone"] == 1 and gitea.posts[0]["labels"] == [7]


@pytest.mark.parametrize("milestones, why", [({"Earning": 3}, "'Office wiring' is missing on Gitea"),
                                             (TimeoutError(), "milestones can't be read (TimeoutError)")])
def test_a_filer_without_a_milestone_still_files_and_says_why(milestones, why, monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None: bg.Burn(60, 40, 0))
    gitea, logs = Gitea(milestones=milestones), []
    assert bg.check(gitea, lambda t, m: None, logs.append, {}) == "paused #900"
    gitea, ask_logs = Gitea(milestones=milestones), []
    assert qe.ask(gitea, ask_logs.append, {"digest": {"found": {"empty": qe.EMPTY}}}, NOW) == 900
    assert "milestone" not in gitea.posts[0]
    assert any(line.startswith("burn guard: no milestone") and why in line for line in logs)
    assert any(line.startswith("queue empty: no milestone") and why in line for line in ask_logs)


# ---------------------------------------------------------------- every round


def run_check(gitea, tmp_path, now=NOW):
    logs = []
    mg.check(gitea, lambda t, m: None, logs.append, now, tmp_path / "state.json")
    return logs


def queue_lines(logs):
    return [line for line in logs if line.startswith("queue milestones")]


def test_queued_tickets_without_a_milestone_get_one_on_every_round_not_once_a_day(tmp_path):
    # 30 Nov: #2263-#2265 were queued with no milestone, and the manager skipped them
    gitea = Gitea([ticket(2263, "office-queue"), ticket(2264, "office", "office-queue"),
                   ticket(2265, "bug", "office-queue")])
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [(2263, 1), (2264, 1), (2265, 2)]
    assert "queue milestones: set #2263 to Office wiring" in logs
    assert "queue milestones: set #2265 to v0.1.0; the robot's label doesn't count there, Dilshan decides" in logs
    gitea.tickets[2270] = ticket(2270, "office-queue")  # queued an hour later, the same day
    logs = run_check(gitea, tmp_path, NOW + 3600)
    assert gitea.patches[3:] == [(2270, 1)]
    assert all("Ticket" not in line for line in logs)  # numbers only, never titles


def test_a_queued_ticket_that_has_a_milestone_is_never_moved(tmp_path):
    # OFFICE_BOT_QUEUE_MILESTONES is Dilshan's limit: moving a robot-queued v0.1.0 ticket to Office wiring would
    # let the robot start it without him
    gitea = Gitea([ticket(1, "feature", "office-queue", milestone="v0.1.0"),
                   ticket(2, "office-queue", milestone="Earning"),
                   ticket(3, "office-queue", milestone="Office wiring")])
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [] and queue_lines(logs) == []


def test_parked_tickets_notes_and_pull_requests_are_left_alone(tmp_path):
    gitea = Gitea([ticket(1, "office-queue", "waiting-on-dilshan"), ticket(2, "office-queue", "office-paused"),
                   ticket(3, "office-queue", pr=True), ticket(4, "office-queue", "note")])
    logs = run_check(gitea, tmp_path)
    assert queue_lines(logs) == []


@pytest.mark.parametrize("bot, why", [
    (None, "OFFICE_BOT_QUEUE_MILESTONES isn't set"),
    (PermissionError(), "OFFICE_BOT_QUEUE_MILESTONES can't be read (PermissionError)")])
def test_an_unreadable_list_still_places_and_says_so(bot, why, tmp_path):
    gitea = Gitea([ticket(5, "bug", "office-queue"), ticket(6, "office-queue")], bot=bot)
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [(5, 2), (6, 1)]
    assert queue_lines(logs) == [f"queue milestones: can't tell where the robot's label counts: {why}",
                                 "queue milestones: set #5 to v0.1.0", "queue milestones: set #6 to Office wiring"]


def test_a_milestone_missing_on_gitea_skips_that_ticket_only(tmp_path):
    gitea = Gitea([ticket(5, "bug", "office-queue"), ticket(6, "earning", "office-queue")], milestones={"Earning": 3})
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [(6, 3)]
    assert "queue milestones: can't place #5: milestone 'v0.1.0' is missing on Gitea" in logs


def test_tickets_whose_milestone_is_missing_dont_use_up_the_rounds_moves(tmp_path):
    # v0.1.0 closed or renamed while many queued bugs wait: the Office wiring ticket after them still gets placed
    qm = sys.modules["queue_milestones"]
    bugs = [ticket(n, "bug", "office-queue") for n in range(1, qm.MAX_MOVES + 3)]
    gitea = Gitea([*bugs, ticket(100, "office-queue")], milestones={"Office wiring": 1})
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [(100, 1)] and "queue milestones: set #100 to Office wiring" in logs
    assert not any("more wait for the next round" in line for line in logs)
    # one line for the missing milestone, not one per ticket
    assert [line for line in queue_lines(logs) if "is missing on Gitea" in line] == [
        f"queue milestones: can't place #1, #2, #3, #4, #5 and {qm.MAX_MOVES - 3} more: "
        "milestone 'v0.1.0' is missing on Gitea"]


def test_a_failed_move_is_logged_and_the_others_still_move(tmp_path):
    gitea = Gitea([ticket(5, "office-queue"), ticket(6, "office-queue")], fail={5})
    logs = run_check(gitea, tmp_path)
    assert gitea.patches == [(6, 1)] and "queue milestones: can't place #5: OSError" in logs


def test_an_unreadable_queue_is_logged_and_the_daily_check_still_runs(tmp_path):
    def down(method, path, body=None, timeout=60):
        raise TimeoutError

    logs = run_check(down, tmp_path)
    assert "queue milestones skipped: TimeoutError" in logs and "milestone guard skipped: TimeoutError" in logs


def test_one_round_places_at_most_max_moves(tmp_path):
    qm = sys.modules["queue_milestones"]
    gitea = Gitea([ticket(n, "office-queue") for n in range(1, qm.MAX_MOVES + 4)])
    logs = run_check(gitea, tmp_path)
    assert len(gitea.patches) == qm.MAX_MOVES and "queue milestones: 3 more wait for the next round" in logs
    run_check(gitea, tmp_path)
    assert len(gitea.patches) == qm.MAX_MOVES + 3


# ---------------------------------------------------------------- one note when the robot's label doesn't count


def note_lines(logs):
    return [line for line in logs if line.startswith("queue milestone notes")]


def test_a_ticket_placed_off_the_list_gets_one_note_and_never_a_second(tmp_path):
    gitea = Gitea([ticket(2263, "office-queue"), ticket(2265, "bug", "office-queue")])
    logs = run_check(gitea, tmp_path)
    qn = sys.modules["queue_milestone_note"]
    assert list(gitea.comments) == [2265] and len(gitea.comments[2265]) == 1
    text = gitea.comments[2265][0]
    assert text.startswith("### office\n") and "**v0.1.0**" in text and "`OFFICE_MILESTONES`" in text
    assert "Moving it to **Office wiring**" in text and text.endswith(qn.MARKER)
    assert "OFFICE_BOT_QUEUE_MILESTONES" not in text and "robot's" not in text  # the manager reads only the one list
    assert note_lines(logs) == ["queue milestone notes: told #2265 that v0.1.0 isn't on OFFICE_MILESTONES"]
    assert all("Ticket" not in line for line in logs)  # numbers only, never titles
    reads = len(gitea.comment_reads)
    run_check(gitea, tmp_path, NOW + 600)  # the next round: the state file knows, no read, no post
    assert len(gitea.comments[2265]) == 1 and len(gitea.comment_reads) == reads
    (tmp_path / "queue_milestone_note_state.json").unlink()  # a restart that lost the state: the marker still holds
    logs = run_check(gitea, tmp_path, NOW + 1200)
    assert len(gitea.comments[2265]) == 1 and note_lines(logs) == []
    assert gitea.patches == [(2263, 1), (2265, 2)]  # a note never moves a ticket


def test_a_ticket_already_off_the_list_gets_one_note_and_keeps_its_milestone(tmp_path):
    gitea = Gitea([ticket(1, "feature", "office-queue", milestone="v0.1.0"),
                   ticket(2, "office-queue", milestone="Earning"),
                   ticket(3, "office-queue", milestone="Office wiring")])
    run_check(gitea, tmp_path)
    run_check(gitea, tmp_path, NOW + 600)
    assert {n: len(c) for n, c in gitea.comments.items()} == {1: 1}
    assert gitea.patches == [] and gitea.tickets[1]["milestone"] == {"title": "v0.1.0"}


def test_parked_tickets_and_pull_requests_get_no_note(tmp_path):
    gitea = Gitea([ticket(1, "office-queue", "waiting-on-dilshan", milestone="v0.1.0"),
                   ticket(2, "office-queue", "office-paused", milestone="v0.1.0"),
                   ticket(3, "office-queue", milestone="v0.1.0", pr=True)])
    logs = run_check(gitea, tmp_path)
    assert gitea.comments == {} and gitea.comment_reads == [] and note_lines(logs) == []


@pytest.mark.parametrize("office, why", [
    (None, "OFFICE_MILESTONES isn't set"),
    (PermissionError(), "OFFICE_MILESTONES can't be read (PermissionError)"),
    ("", "OFFICE_MILESTONES is empty")])
def test_an_unset_or_unreadable_list_posts_nothing_and_logs_one_line(office, why, tmp_path):
    gitea = Gitea([ticket(1, "feature", "office-queue", milestone="v0.1.0")], office=office)
    logs = run_check(gitea, tmp_path)
    assert gitea.comments == {} and gitea.comment_reads == []
    assert note_lines(logs) == [f"queue milestone notes: none posted, {why}"]


def test_the_note_reads_office_milestones_not_the_old_mirror(tmp_path):
    # #1593: the manager reads only OFFICE_MILESTONES. When the mirror drifts, the note follows the real list.
    gitea = Gitea([ticket(1, "bug", "office-queue", milestone="v0.1.0"),
                   ticket(2, "bug", "office-queue", milestone="Earning")],
                  bot="Office wiring", office="Office wiring, v0.1.0")
    run_check(gitea, tmp_path)
    assert list(gitea.comments) == [2]  # v0.1.0 will be built: no wrong "won't start" note on #1


def test_office_wiring_is_only_suggested_when_it_is_on_the_list(tmp_path):
    gitea = Gitea([ticket(1, "bug", "office-queue", milestone="v0.1.0")], office="Earning")
    run_check(gitea, tmp_path)
    text = gitea.comments[1][0]
    assert "Office wiring" not in text and "Adding **v0.1.0** to `OFFICE_MILESTONES` lets it start." in text


def test_one_round_posts_at_most_max_notes(tmp_path):
    qn = sys.modules["queue_milestone_note"]
    gitea = Gitea([ticket(n, "bug", "office-queue", milestone="v0.1.0") for n in range(1, qn.MAX_NOTES + 4)])
    logs = run_check(gitea, tmp_path)
    assert sorted(gitea.comments) == list(range(1, qn.MAX_NOTES + 1))
    assert "queue milestone notes: more wait for the next round" in logs
    logs = run_check(gitea, tmp_path, NOW + 600)
    assert sorted(gitea.comments) == list(range(1, qn.MAX_NOTES + 4))
    assert all(len(c) == 1 for c in gitea.comments.values()) and not any("more wait" in line for line in logs)


def test_a_failed_note_is_logged_the_others_still_go_and_it_is_tried_again(tmp_path):
    gitea = Gitea([ticket(1, "bug", "office-queue", milestone="v0.1.0"),
                   ticket(2, "bug", "office-queue", milestone="v0.1.0")])
    gitea.comment_fail = {1}
    logs = run_check(gitea, tmp_path)
    assert list(gitea.comments) == [2] and "queue milestone notes: can't tell #1: OSError" in logs
    gitea.comment_fail = set()
    run_check(gitea, tmp_path, NOW + 600)
    assert {n: len(c) for n, c in gitea.comments.items()} == {1: 1, 2: 1}


def test_unreadable_milestones_still_let_the_notes_go_out(tmp_path):
    gitea = Gitea([ticket(1, "office-queue"), ticket(2, "bug", "office-queue", milestone="v0.1.0")],
                  milestones=TimeoutError())
    logs = run_check(gitea, tmp_path)
    assert "queue milestones skipped: TimeoutError" in logs and list(gitea.comments) == [2]


def test_an_unreadable_queue_posts_no_note(tmp_path):
    def down(method, path, body=None, timeout=60):
        raise TimeoutError

    logs = run_check(down, tmp_path)
    assert note_lines(logs) == []
