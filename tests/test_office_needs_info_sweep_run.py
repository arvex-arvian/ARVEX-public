"""The needs-info sweep inside the hourly top-up (#2373): fake Gitea, fake clock. No network."""

from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.gitea import GiteaError
from scripts.office_queue_topup import top_up

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
BOT, OWNER = "arvex-bot", "dilshan"
IDS = {"office-queue": 9, "needs-info": 7, "waiting-on-dilshan": 8, "blocked": 3, "office-paused": 5}
NAMES = {v: k for k, v in IDS.items()}


def issue(number, *labels, days=0, milestone="v0.1.0"):
    return {"number": number, "title": f"Ticket {number}", "body": "Add a thing.", "user": {"login": BOT},
            "labels": [{"id": IDS.get(n, 100), "name": n} for n in labels], "state": "open",
            "milestone": {"title": milestone} if milestone else None,
            "created_at": (NOW - timedelta(days=30 - days)).strftime("%Y-%m-%dT%H:%M:%SZ")}


class FakeGitea:
    """Open tickets, no PRs. Applies the label POSTs and DELETEs, and records every write in order."""

    def __init__(self, *issues):
        self.issues = list(issues)
        self.variables = {"OFFICE_OWNER": OWNER, "OFFICE_QUEUE_BOT": BOT, "OFFICE_AUTOPILOT": "true",
                          "OFFICE_MILESTONES": "v0.1.0"}
        self.comments = {}
        self.writes = []
        self.fail = {}  # (method, path) -> GiteaError
        self.after_read = {}  # number -> what the one-ticket read shows, when it differs from the list

    def find(self, number):
        return next(i for i in self.issues if i["number"] == number)

    def labels(self, number):
        return {lb["name"] for lb in self.find(number)["labels"]}

    async def call(self, method, path, params=None, body=None):
        if (method, path) in self.fail:
            raise self.fail[(method, path)]
        page = (params or {}).get("page", 1)
        if method != "GET":
            return self._write(method, path, body)
        if path == "/issues":
            return self.issues[(page - 1) * 50:page * 50]
        if path == "/pulls":
            return []
        if path == "/labels":
            return [{"id": i, "name": n} for n, i in IDS.items()] if page == 1 else []
        if path.startswith("/actions/variables/"):
            name = path.rsplit("/", 1)[1]
            if name not in self.variables:
                raise GiteaError(404)
            return {"name": name, "data": self.variables[name]}
        if path.endswith("/timeline"):
            return [{"type": "label", "body": "1", "label": {"name": "office-queue"}, "user": {"login": BOT}}]
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/")[2]), [])
        number = int(path.split("/")[2])
        return self.after_read.get(number) or self.find(number)

    def _write(self, method, path, body):
        number = int(path.split("/")[2])
        self.writes.append((method, number, path.rsplit("/", 1)[1] if method == "DELETE" else path.split("/")[3]))
        if path.endswith("/comments"):
            self.comments.setdefault(number, []).append({"body": body["body"], "user": {"login": BOT}})
            return {}
        item = self.find(number)
        if method == "POST":
            item["labels"] += [{"id": i, "name": NAMES[i]} for i in body["labels"]]
        else:
            item["labels"] = [lb for lb in item["labels"] if lb["id"] != int(path.rsplit("/", 1)[1])]
        return item["labels"]


async def run(gitea, tmp_path, dry_run=False):
    return await top_up(gitea, NOW, tmp_path / "office_topup.log", dry_run)


def sweep_log(tmp_path):
    path = tmp_path / "office_needs_info_sweep.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


async def test_a_parked_ticket_goes_back_to_the_queue_with_one_comment_and_a_log_line(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"office-queue"}
    assert gitea.writes[:3] == [("POST", 1, "labels"), ("DELETE", 1, "7"), ("POST", 1, "comments")]
    assert sweep_log(tmp_path) == ["2026-12-04T10:00:00Z requeuing #1 Ticket 1", "2026-12-04T10:00:00Z ready 0 of 40"]
    assert "needs-info sweep moved: #1" in done.note


async def test_a_second_go_false_moves_it_to_waiting_on_dilshan_not_round_again(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    await run(gitea, tmp_path)
    gitea.find(1)["labels"].append({"id": 7, "name": "needs-info"})  # the PM's re-spec said go=false again
    gitea.writes.clear()
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"waiting-on-dilshan"}  # office-queue off too, or the manager would start it again
    assert gitea.writes == [("POST", 1, "labels"), ("DELETE", 1, "9"), ("DELETE", 1, "7"), ("POST", 1, "comments")]
    assert sweep_log(tmp_path)[-2] == "2026-12-04T10:00:00Z waiting #1 Ticket 1"
    assert "#1 to Dilshan" in done.note
    gitea.writes.clear()
    await run(gitea, tmp_path)
    assert gitea.writes == []  # waiting on Dilshan: never swept again


async def test_the_tickets_own_comment_stops_a_loop_when_the_log_is_gone(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    await run(gitea, tmp_path)
    (tmp_path / "office_needs_info_sweep.log").unlink()
    gitea.find(1)["labels"].append({"id": 7, "name": "needs-info"})
    await run(gitea, tmp_path)
    assert gitea.labels(1) == {"waiting-on-dilshan"}


async def test_the_switch_off_moves_nothing(tmp_path, monkeypatch):
    gitea = FakeGitea(issue(1, "needs-info"))
    gitea.variables["OFFICE_NEEDS_INFO_SWEEP"] = "false"
    await run(gitea, tmp_path)
    monkeypatch.setenv("OFFICE_NEEDS_INFO_SWEEP", "false")
    del gitea.variables["OFFICE_NEEDS_INFO_SWEEP"]
    await run(gitea, tmp_path)
    assert gitea.writes == [] and gitea.labels(1) == {"needs-info"} and sweep_log(tmp_path) == []


@pytest.fixture(autouse=True)
def _no_env_limits(monkeypatch):
    for name in ("OFFICE_NEEDS_INFO_READY_TARGET", "OFFICE_NEEDS_INFO_SWEEP_MAX", "OFFICE_NEEDS_INFO_SWEEP"):
        monkeypatch.delenv(name, raising=False)


async def test_a_paused_office_moves_nothing(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "office-paused"))
    assert (await run(gitea, tmp_path)).note == "office paused"
    assert gitea.writes == []


async def test_a_dry_run_only_lists_them(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", "blocked"))
    done = await run(gitea, tmp_path, dry_run=True)
    assert "needs-info sweep would move: #1" in done.note and gitea.writes == [] and sweep_log(tmp_path) == []


async def test_one_outside_the_allowed_milestones_is_not_queued(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info", milestone="Later"))
    await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"}  # it would sit queued and never start (lesson 40)


async def test_a_failed_label_change_stops_the_sweep_logs_it_and_the_top_up_still_runs(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", days=1), issue(3))
    gitea.fail[("DELETE", "/issues/1/labels/7")] = GiteaError(403)
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info", "office-queue"}  # still held by needs-info: never half free
    assert gitea.labels(2) == {"needs-info"}
    assert sweep_log(tmp_path)[-2] == "2026-12-04T10:00:00Z FAILED #1 (HTTP 403)"
    assert "a label change failed (403)" in done.note and done.added == (3,)


async def test_a_hold_added_since_the_list_was_read_is_respected(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    gitea.after_read[1] = issue(1, "needs-info", "idea")  # someone marked it an idea after the list was read
    await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"} and gitea.writes == []


async def test_an_unreadable_comment_list_skips_only_that_ticket(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", days=1))
    gitea.fail[("GET", "/issues/1/comments")] = GiteaError(500)
    await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"} and gitea.labels(2) == {"office-queue"}


@pytest.mark.parametrize("broken, added", [
    ("/actions/variables/OFFICE_NEEDS_INFO_SWEEP", (3,)),
    ("/labels", ()),  # the top-up needs the label list too, and stops on its own
])
async def test_an_unreadable_sweep_is_named_and_changes_nothing(tmp_path, broken, added):
    gitea = FakeGitea(issue(1, "needs-info"), issue(3))
    gitea.fail[("GET", broken)] = GiteaError(500)
    done = await run(gitea, tmp_path)
    assert "unreadable" in done.note and "failed (500)" in done.note and gitea.labels(1) == {"needs-info"}
    assert done.added == added and sweep_log(tmp_path) == []
