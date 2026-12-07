"""The office queue top-up (#1300): fake Gitea, fake ntfy, fake clock. No network."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.gitea import GiteaError
from scripts import office_queue_topup as topup
from scripts import office_queue_topup_read
from scripts.office_alarm import SELF_EVERY, queue_topup
from scripts.office_manager import HOLD_LABELS, Ticket, allowed_milestones, make_plan, queue_counts
from scripts.office_queue_status import write_queue_status
from scripts.office_queue_topup import (
    MAX_PER_RUN,
    TOPUP_HOLD_LABELS,
    Office,
    Settings,
    free_slots,
    hold_reason,
    pick,
    ready_count,
    safe,
    top_up,
    write_log,
)

NOW = datetime(2026, 11, 5, 7, 0, tzinfo=timezone.utc)
BOT, OWNER = "arvex-bot", "dilshan"
QUEUE_ID = 9
SETTINGS = Settings(OWNER, BOT, frozenset({"Earning", "v0.1.0"}), None, True)


def issue(number, *labels, title=None, body="Add a thing.", milestone="v0.1.0", author=BOT, **extra):
    return {"number": number, "title": title or f"Ticket {number}", "body": body, "user": {"login": author},
            "labels": [{"id": 100 + i, "name": n} for i, n in enumerate(labels)], "state": "open",
            "milestone": {"title": milestone} if milestone else None, **extra}


class FakeGitea:
    """Tickets and PRs as Gitea's API shows them. Records every call, and holds the labels the top-up adds."""

    def __init__(self):
        self.issues = []
        self.open_prs = []
        self.closed_prs = []
        self.variables = {"OFFICE_OWNER": OWNER, "OFFICE_QUEUE_BOT": BOT, "OFFICE_AUTOPILOT": "true",
                          "OFFICE_MILESTONES": "Earning,v0.1.0"}
        self.queued_by = {}  # number -> who added office-queue; the bot unless named
        self.broken = {}  # path -> GiteaError
        self.calls = []
        self.posts = []
        self.after_read = {}  # number -> what the ticket turns into between the list and the check before its label
        self.post_error = None
        self.comments = {}  # number -> its comments
        self.comment_posts = []
        self.comment_error = None

    def queued(self):
        return [i["number"] for i in self.issues if "office-queue" in names(i)]

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, params))
        if path in self.broken:
            raise self.broken[path]
        if method == "POST":
            return self._post(path, body)
        page = (params or {}).get("page", 1)
        if path == "/issues":
            return self.issues[(page - 1) * 50:page * 50] if isinstance(self.issues, list) else self.issues
        if path == "/pulls":
            prs = self.open_prs if params["state"] == "open" else self.closed_prs
            return prs[(page - 1) * 50:page * 50]
        if path == "/labels":
            return [{"id": 3, "name": "blocked"}, {"id": QUEUE_ID, "name": "office-queue"}][(page - 1) * 50:]
        if path.startswith("/actions/variables/"):
            name = path.rsplit("/", 1)[1]
            if name not in self.variables:
                raise GiteaError(404)
            return {"name": name, "data": self.variables[name]}
        if path.endswith("/timeline"):
            number = int(path.split("/")[2])
            who = self.queued_by.get(number, BOT)
            return [{"type": "comment", "body": "hello", "user": {"login": "stranger"}},
                    {"type": "label", "body": "1", "label": {"name": "office-queue"}, "user": {"login": who}},
                    {"type": "label", "body": "", "label": {"name": "office-queue"}, "user": {"login": "stranger"}}]
        if path.endswith("/comments"):
            return self.comments.get(int(path.split("/")[2]), [])
        if path.startswith("/issues/"):
            number = int(path.split("/")[2])
            return self.after_read.get(number) or next(i for i in self.issues if i["number"] == number)
        raise AssertionError(path)

    def _post(self, path, body):
        if self.post_error is not None:
            raise self.post_error
        number = int(path.split("/")[2])
        if path.endswith("/comments"):
            if self.comment_error is not None:
                raise self.comment_error
            self.comment_posts.append((number, body["body"]))
            self.comments.setdefault(number, []).append({"body": body["body"], "user": {"login": BOT}})
            return {}
        assert path == f"/issues/{number}/labels" and body == {"labels": [QUEUE_ID]}
        self.posts.append(number)
        found = next(i for i in self.issues if i["number"] == number)
        found["labels"] = [*found["labels"], {"id": QUEUE_ID, "name": "office-queue"}]
        return found["labels"]


def names(item):
    return {lab["name"] for lab in item["labels"]}


class FakeNtfy:
    configured = True

    def __init__(self):
        self.sent = []

    async def send(self, text, urgency):
        self.sent.append(text)
        return True


class World:
    def __init__(self, tmp_path):
        self.now = NOW
        self.gitea = FakeGitea()
        self.ntfy = FakeNtfy()
        self.state_path = tmp_path / "office_topup.json"
        self.alerts_path = tmp_path / "office_alerts.json"
        self.log_path = tmp_path / "office_topup.log"

    async def run(self, minutes=0, **kw):
        self.now += timedelta(minutes=minutes)
        return await queue_topup(state_path=self.state_path, log_path=self.log_path, now=self.now, gitea=self.gitea,
                                 channel=self.ntfy, alerts_path=self.alerts_path, **kw)

    def log(self):
        return self.log_path.read_text(encoding="utf-8").splitlines() if self.log_path.exists() else []

    def saved(self):
        return json.loads(self.state_path.read_text())


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def ticket(number=500, *labels, title="Ticket", body="Add a thing.", milestone="v0.1.0", author=BOT, queued=False):
    return Ticket(number=number, title=title, body=body, author=author, labels=set(labels), milestone=milestone,
                  queued_by_owner=queued)


def office(*tickets, open_prs=(), pr_linked=()):
    return Office(tuple(tickets), frozenset(open_prs), frozenset(pr_linked))


# -- what must never be queued

# The tickets the hand top-up queued on 5 Nov and took back, as they read on Gitea, and the owner lock's ticket.
REBUILT = "Rebuilt from the GitHub backlog (was GitHub #75, design doc `docs/design/phase-2`).\n\n" \
          "Status is approximate: check the code before building, it may already be done."


@pytest.mark.parametrize("number, title", [
    (5, "Spike: computer use (see the screen and click)"),
    (6, "PC: computer use for tasks with no other tool"),
    (12, "Security review of Phase 2"),
    (13, "Release ARVEX 2.0"),
    (14, "Approval messages through the gate; WebAuthn register and approve UI"),
    (109, "Owner lock (branch owner-lock-1022, not merged)"),
])
def test_the_tickets_of_the_hand_top_up_are_never_queued(number, title):
    assert hold_reason(ticket(number, "feature", "from-github", title=title, body=REBUILT))


def test_the_rebuilt_backlog_is_held_by_its_label_alone():
    assert hold_reason(ticket(5, "from-github", title="Ordinary title")) == "label from-github"


def test_the_rebuilt_backlog_is_held_by_its_text_when_the_label_is_gone():
    assert hold_reason(ticket(5, "feature", title="Ordinary title", body=REBUILT)) == "rebuilt from the GitHub backlog"


@pytest.mark.parametrize("number", [883, 109])
def test_the_owner_lock_numbers_are_never_queued_whatever_they_say(number):
    assert hold_reason(ticket(number, title="Tidy the README")) == "owner lock"


@pytest.mark.parametrize("title, body", [
    ("Owner lock: ARVEX starts only with a signed licence", "x"),
    ("owner-lock follow-ups", "x"),
    ("Tidy the start-up", "Part of the owner_lock work."),
    ("Tidy the start-up", "Needs Dilshan's signed owner licence."),
    ("Tidy the start-up", "Follows #883."),
])
def test_owner_lock_work_is_found_by_its_words(title, body):
    assert hold_reason(ticket(title=title, body=body)) == "owner lock"


@pytest.mark.parametrize("label", sorted(TOPUP_HOLD_LABELS))
def test_every_hold_label_holds(label):
    assert hold_reason(ticket(500, label))


def test_the_managers_hold_labels_are_all_in_the_top_ups():
    assert HOLD_LABELS <= TOPUP_HOLD_LABELS


@pytest.mark.parametrize("title", ["Epic: ARVEX on Android", "Proposal: a new thing", "Release ARVEX 5.0",
                                   "Security review of the TV", "Design note: Sinhala", "Spike: which model?"])
def test_work_that_is_not_a_build_is_never_queued(title):
    assert hold_reason(ticket(title=title)) == "not a build ticket"


@pytest.mark.parametrize("body", [
    "The thread fills it in up to Submit, then **Dilshan presses Submit himself**.",  # #1237, which has no hold label
    "Dilshan's idea (29 Oct), for later, not now.",  # #1027
    "ETA: when PRIVATE is online Melbourne",  # #125
    "Waits for his click.",
    "This is human-only.",
])
def test_a_ticket_that_needs_a_person_or_isnt_due_is_never_queued(body):
    assert hold_reason(ticket(body=body)) == "needs a person"


@pytest.mark.parametrize("body", ["Change the release workflow.", "Add a secret to .env.", "Open a port on the LAN.",
                                  "Save the mic recording."])
def test_what_the_office_may_not_change_alone_is_never_queued(body):
    assert hold_reason(ticket(body=body)) == "touches what the office may not change on its own"


# The real text of the tickets the first version would have queued.
T1299 = ("[P1] Security check always red: audit the two lock files apart, and move dev Pillow off 12.3.0",
         "Cause: security.yml passes requirements.lock and requirements-dev.lock to one pip-audit run. "
         "requirements.lock has pillow 13.0.0 for Python 3.11+, requirements-dev.lock has 12.3.0, so pip-audit stops "
         "with 'duplicate requirements' and no audit runs at all. Run alone, requirements-dev.lock shows real CVEs on "
         "pillow 12.3.0 (fixed in 13.0.0, for example CVE-2026-96638).\n\nFix: one pip-audit run per lock file, and "
         "refresh requirements-dev.lock so Pillow is 13.0.0 where the Python version allows it.\nGuard: a test that "
         "fails if security.yml passes two lock files to one pip-audit run.\nETA: 1 hour.")
T1302 = ("[P1] Merge helper holds a PR silently: start a re-review and push",
         "Cause: when catching up with main changes a PR's patch, the helper writes 'needs a diff-only re-review' or "
         "'real conflict' to its log and stops there. Nobody is told, so the PR waits until someone reads the log. "
         "Three PRs did this on 5 Nov at 18:18.\n\nFix: on a hold, start office-review-pr.yml for that PR; on a real "
         "conflict, start the revise flow; push in both cases.\nGuard: the self-check flags any PR held over 2 hours."
         "\nETA: 2 hours.")
T1100 = ("Office: simple jobs run on the free local brain, Claude only for hard work",
         "Dilshan (30 Oct): keep plan usage for real building. Ties to GitHub #161 and the local brain (Ollama + "
         "qwen2.5:3b, #959/#960 merged).\n\nRoute simple office jobs to the free local model on the laptop:\n- status "
         "checks and summaries (the office health and dashboard text, daily reports),\n- small and docs-only reviews "
         "(docs PRs, report PRs, changelog fragments, link checks),\n- filing and tidying tickets (labels, milestones, "
         "\"Part of\" vs \"Closes\" checks),\n- CI triage (reading a failed log and naming the failing test and the "
         "likely fix).")
T124 = ("Office on Gitea: import the cloud builders' out/ bundles every 15 minutes",
        "Fetch new out/*.bundle files from the project files, push each as a branch and open a PR linked to its "
        "ticket, so the laptop office can review and merge them.\n\nETA: 28 Oct 12:00pm Melbourne")


@pytest.mark.parametrize("number, text", [(1299, T1299), (1302, T1302), (1100, T1100), (124, T124)])
def test_the_real_office_tickets_are_held_though_risky_misses_them(number, text):
    t = ticket(number, title=text[0], body=text[1])
    assert hold_reason(t) == "the office's own work"
    assert not safe(t, office(t), SETTINGS)


@pytest.mark.parametrize("title, body", [
    ("Office follows the plan", "x"),
    ("[P1] Office models: Opus for main features", "x"),
    ("office: tidy", "x"),
    ("Tidy it", "Change ci.yml."),
    ("Tidy it", "Change security.yaml."),
    ("Tidy it", "See office-review-pr for how."),
    ("Tidy it", "The merge helper stops."),
    ("Tidy it", "merge_watch stopped."),
    ("Tidy it", "Fix merge-watch."),
    ("Tidy it", "Fix auto-merge."),
    ("Tidy it", "Fix auto_merge2."),
    ("Tidy it", "Add a runner."),
    ("Tidy it", "Both runners."),
    ("Tidy it", "The self-check flags it."),
    ("Tidy it", "Add a self check."),
    ("Tidy it", "The approval gate."),
    ("Tidy it", "Reading a CI log."),
])
def test_each_kind_of_office_work_is_held(title, body):
    assert hold_reason(ticket(title=title, body=body)) == "the office's own work"


@pytest.mark.parametrize("title, body", [
    ("Face: show the last ignored voices (debug panel for the voice gate)", "The officer's panel."),
    ("Channels: read YouTube Studio stats", "A decision about the city."),  # "ci" inside a word is not CI
    ("The back office look", "Runs fast, a yam file."),
])
def test_ordinary_words_are_not_office_work(title, body):
    assert hold_reason(ticket(title=title, body=body)) == ""


def test_an_ordinary_ticket_is_not_held():
    assert hold_reason(ticket(1118, "earning", "feature", title="Channels: read the stats")) == ""


# -- the manager has to agree

def test_a_safe_ticket_is_one_the_manager_really_starts_once_labelled():
    t = ticket(500, "feature")
    assert safe(t, office(t), SETTINGS)
    t.labels.add("office-queue")
    t.queued_by_owner = True
    plan = make_plan([t], owner=OWNER, open_prs=set(), pr_linked=set(), running=set(), slots=1, max_open=0,
                     runs_today=0, daily_cap=0, milestones=None, now=NOW)
    assert [s.number for s in plan.start] == [500]


def test_outside_the_bot_milestones_is_not_safe():
    for milestone in ("", "v9.9.9"):
        t = ticket(500, milestone=milestone)
        assert not safe(t, office(t), SETTINGS)


def test_a_ticket_with_an_open_pr_is_not_safe():
    t = ticket(500)
    assert not safe(t, office(t, pr_linked={500}), SETTINGS)


def test_a_ticket_with_an_open_dependency_is_not_safe():
    t = ticket(500, body="**Depends on:** #400")
    assert not safe(t, office(t, ticket(400)), SETTINGS)
    assert safe(t, office(t), SETTINGS)  # #400 is closed
    assert not safe(t, office(t, open_prs={400}), SETTINGS)  # #400 is a PR still open


def test_a_ticket_already_queued_is_not_added_again():
    t = ticket(500, "office-queue", queued=True)
    assert not safe(t, office(t), SETTINGS)


def test_with_a_milestone_list_the_manager_keeps_the_label_counts_anyway():
    limited = Settings(OWNER, BOT, frozenset({"Earning"}), frozenset({"Earning"}), True)
    t = ticket(500, milestone="v0.1.0")
    assert not safe(t, office(t), limited)


# -- counting and picking

def queued(number, **kw):
    return ticket(number, "office-queue", queued=True, **kw)


def test_ready_counts_only_what_the_manager_could_start():
    tickets = [queued(1), queued(2), ticket(3, "office-queue", "in-review", queued=True),
               ticket(4, "office-queue", "office-failed", "office-retried", queued=True),
               ticket(5, "office-queue"),  # the label doesn't count: someone else added it
               ticket(6), ticket(7, "office-queue", "in-progress", queued=True)]
    assert ready_count(office(*tickets), SETTINGS) == 2


def test_the_oldest_safe_tickets_go_first_up_to_ten_ready():
    tickets = [queued(n) for n in range(100, 107)] + [ticket(n) for n in (900, 300, 700, 500, 800)]
    assert [t.number for t in pick(office(*tickets), SETTINGS)] == [300, 500, 700]


def test_at_most_three_a_run():
    tickets = [ticket(n) for n in range(100, 140)]
    assert len(pick(office(*tickets), SETTINGS)) == MAX_PER_RUN == 3


def test_at_most_what_is_left_of_the_hour():
    tickets = [ticket(n) for n in range(100, 140)]
    assert [t.number for t in pick(office(*tickets), SETTINGS, room_hour=2)] == [100, 101]
    assert pick(office(*tickets), SETTINGS, room_hour=0) == []


def test_nothing_is_picked_with_ten_ready():
    tickets = [queued(n) for n in range(100, 110)] + [ticket(200)]
    assert pick(office(*tickets), SETTINGS) == []


def test_more_than_ten_ready_picks_nothing_and_doesnt_crash():
    assert pick(office(*[queued(n) for n in range(100, 125)], ticket(200)), SETTINGS) == []


# -- a whole run

async def test_it_adds_the_safe_tickets_and_logs_each_number_and_title(world):
    world.gitea.issues = [issue(5, "feature", "from-github", body=REBUILT), issue(109, "from-github"),
                          issue(500, title="Channels: read the stats"), issue(501, "needs-info"),
                          issue(502, milestone=None), issue(503, title="Voice: a new thing")]
    out = await world.run()
    assert world.gitea.posts == [500, 503]
    assert "ready 0; added: #500, #503" in out and "Channels" not in out  # numbers only on the printed line
    assert world.log() == ["2026-11-05T07:00:00Z queuing #500 Channels: read the stats",
                           "2026-11-05T07:00:00Z queuing #503 Voice: a new thing"]


async def test_the_only_writes_are_the_label_and_one_comment(world):
    world.gitea.issues = [issue(500)]
    await world.run()
    assert {(m, p) for m, p, _ in world.gitea.calls if m != "GET"} == {("POST", "/issues/500/labels"),
                                                                       ("POST", "/issues/500/comments")}


async def test_a_second_run_in_the_hour_does_nothing(world):
    world.gitea.issues = [issue(n) for n in range(500, 530)]
    await world.run()
    calls = len(world.gitea.calls)
    assert await world.run(minutes=5) is None and len(world.gitea.calls) == calls


async def test_the_next_hour_sees_what_it_added_as_ready_so_it_cant_run_away(world):
    world.gitea.issues = [issue(n) for n in range(500, 530)]
    hour = SELF_EVERY.total_seconds() / 60
    for _ in range(4):  # 3, 3, 3, 1: ten are ready after four runs, an hour apart
        await world.run(minutes=hour)
    assert len(world.gitea.posts) == 10
    await world.run(minutes=hour)
    assert len(world.gitea.posts) == 10


async def test_a_label_someone_else_added_doesnt_count_as_ready(world):
    world.gitea.issues = [issue(n, "office-queue") for n in range(100, 110)] + [issue(500)]
    world.gitea.queued_by = {n: "stranger" for n in range(100, 110)}
    await world.run()
    assert world.gitea.posts == [500]


async def test_the_newest_label_add_is_the_one_that_counts(world):
    world.gitea.issues = [issue(n, "office-queue", milestone=None) for n in range(100, 110)] + [issue(500)]
    world.gitea.queued_by = {n: OWNER for n in range(100, 110)}  # Dilshan's label counts with no milestone
    await world.run()
    assert world.gitea.posts == []


async def test_a_ticket_with_an_open_pr_by_any_kind_of_link_is_left_alone(world):
    world.gitea.issues = [issue(n) for n in (500, 501, 502, 503)]
    world.gitea.open_prs = [{"number": 900, "title": "A", "body": "Closes #500"},
                            {"number": 901, "title": "B (#501)", "body": ""},
                            {"number": 902, "title": "C", "body": "Part of #502"}]
    await world.run()
    assert world.gitea.posts == [503]


async def test_a_ticket_a_merged_pr_closes_is_left_alone(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.closed_prs = [{"number": 900, "body": "Closes #500", "merged_at": "2026-11-05T01:00:00Z"},
                              {"number": 901, "body": "Closes #501", "merged_at": None}]
    await world.run()
    assert world.gitea.posts == [501]  # closed without merging: the ticket still needs building


async def test_a_second_page_of_open_prs_is_read(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.open_prs = [{"number": n, "title": "x", "body": ""} for n in range(900, 950)]
    world.gitea.open_prs.append({"number": 950, "title": "x", "body": "Closes #500"})
    await world.run()
    assert world.gitea.posts == [501]


async def test_a_ticket_held_after_it_was_read_is_not_queued(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.after_read = {500: issue(500, "blocked")}
    await world.run()
    assert world.gitea.posts == [501]


async def test_a_ticket_closed_after_it_was_read_is_not_queued(world):
    world.gitea.issues = [issue(500)]
    world.gitea.after_read = {500: {**issue(500), "state": "closed"}}
    await world.run()
    assert world.gitea.posts == []


async def test_a_ticket_that_cant_be_read_again_is_not_queued(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.broken = {"/issues/500": GiteaError(500)}
    await world.run()
    assert world.gitea.posts == [501]


# -- failing closed

@pytest.mark.parametrize("path", ["/issues", "/pulls", "/labels", "/actions/variables/OFFICE_OWNER",
                                  "/actions/variables/OFFICE_MILESTONES",
                                  "/actions/variables/OFFICE_AUTOPILOT"])
async def test_a_read_that_fails_adds_nothing_and_pushes_nothing(world, path):
    world.gitea.issues = [issue(500)]
    world.gitea.broken = {path: GiteaError(500)}
    out = await world.run()
    assert world.gitea.posts == [] and world.ntfy.sent == [] and "unreadable" in out


async def test_a_timeline_that_fails_skips_only_its_ticket(world):  # it stopped the whole run until #1725
    world.gitea.issues = [issue(100, "office-queue"), issue(500)]
    world.gitea.broken = {"/issues/100/timeline": GiteaError(None)}
    out = await world.run()
    assert world.gitea.posts == [500] and "timeline unreadable, skipped: #100" in out


async def test_a_list_too_long_to_read_whole_adds_nothing(world, monkeypatch):
    monkeypatch.setattr(topup, "MAX_PAGES", 1)
    world.gitea.issues = [issue(500)]
    world.gitea.open_prs = [{"number": n, "title": "x", "body": ""} for n in range(900, 950)]
    out = await world.run()
    assert world.gitea.posts == [] and "unreadable" in out


async def test_an_answer_of_the_wrong_shape_adds_nothing(world):
    world.gitea.issues = {"message": "nope"}
    out = await world.run()
    assert "unreadable" in out and world.ntfy.sent == []


async def test_no_owner_set_adds_nothing(world):
    world.gitea.issues = [issue(500)]
    del world.gitea.variables["OFFICE_OWNER"]
    assert "unreadable" in await world.run() and world.gitea.posts == []


@pytest.mark.parametrize("change", [{"OFFICE_MILESTONES": ""}, {"OFFICE_QUEUE_BOT": ""},
                                    {"OFFICE_AUTOPILOT": "false"}])
async def test_it_is_off_without_a_milestone_a_bot_or_the_autopilot(world, change):
    world.gitea.issues = [issue(500)]
    world.gitea.variables.update(change)
    out = await world.run()
    assert world.gitea.posts == [] and world.ntfy.sent == [] and "off" in out


async def test_it_does_nothing_while_the_office_is_paused(world):
    world.gitea.issues = [issue(500), issue(501, "office-paused")]
    out = await world.run()
    assert world.gitea.posts == [] and world.ntfy.sent == [] and "paused" in out


async def test_a_refused_label_stops_the_run_and_is_logged(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.post_error = GiteaError(403)
    out = await world.run()
    assert "added: none" in out and "adding a label failed (403)" in out
    assert world.log()[-1].endswith("FAILED #500 (HTTP 403)") and len(world.log()) == 2
    assert world.ntfy.sent == []  # under three ready and nothing added: the guard speaks after 2 hours
    await world.run(minutes=60)
    await world.run(minutes=60)
    assert len(world.ntfy.sent) == 1


async def test_no_label_goes_on_when_the_log_cant_be_written(world, tmp_path):
    (tmp_path / "blocker").write_text("a file where the folder should be")
    world.log_path = tmp_path / "blocker" / "office_topup.log"
    world.gitea.issues = [issue(500)]
    out = await world.run()
    assert world.gitea.posts == [] and "the log can't be written" in out


async def test_a_run_that_dies_doesnt_run_again_within_the_hour(world, monkeypatch):
    world.gitea.issues = [issue(500)]

    async def dies(*args, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr("scripts.office_alarm.top_up", dies)
    with pytest.raises(RuntimeError):
        await world.run()
    monkeypatch.undo()
    assert await world.run(minutes=5) is None and world.gitea.posts == []


# -- the push

def dry_tickets():
    return [issue(5, "from-github"), issue(100, "office-queue"), issue(101, "office-queue")]


async def test_dry_for_two_hours_pushes_once_then_not_again_until_fed_and_dry_again(world):
    world.gitea.issues = dry_tickets()
    await world.run()
    assert world.ntfy.sent == [] and "queue_dry" in world.saved()["problems"]  # dry, but not for 2 hours yet
    await world.run(minutes=60)
    assert world.ntfy.sent == []
    await world.run(minutes=60)  # 2 hours
    assert len(world.ntfy.sent) == 1
    assert "dry for 2 hours" in world.ntfy.sent[0] and "2 ready" in world.ntfy.sent[0]
    assert "OFFICE_MILESTONES" in world.ntfy.sent[0]
    await world.run(minutes=60)
    await world.run(minutes=60)
    assert len(world.ntfy.sent) == 1  # still dry: told once, not hourly

    world.gitea.issues.append(issue(500))  # fed
    await world.run(minutes=60)
    assert world.gitea.posts == [500] and len(world.ntfy.sent) == 2 and "Back to normal" in world.ntfy.sent[1]
    assert world.saved()["problems"] == {}

    world.gitea.issues = dry_tickets()  # dry again: a new push after its own 2 hours
    for _ in range(2):
        await world.run(minutes=60)
    assert len(world.ntfy.sent) == 2
    await world.run(minutes=60)
    assert len(world.ntfy.sent) == 3 and "dry for 2 hours" in world.ntfy.sent[2]


async def test_dry_for_under_two_hours_that_clears_says_nothing(world):
    world.gitea.issues = dry_tickets()
    await world.run()
    world.gitea.issues.append(issue(500))
    await world.run(minutes=60)
    assert world.ntfy.sent == [] and world.saved()["problems"] == {}


def busy_small():
    """office-small is on and both of its developer slots are building."""
    return [issue(6, "in-progress", "office-small"), issue(7, "in-progress")]


async def test_no_push_while_every_slot_is_busy(world):
    world.gitea.issues = [issue(5, "from-github"), *busy_small()]
    for _ in range(4):
        await world.run(minutes=60)
    assert world.ntfy.sent == [] and "queue_dry" not in world.saved()["problems"]


async def test_slots_filling_up_after_the_push_is_no_recovery_and_no_second_push(world):
    world.gitea.issues = dry_tickets()
    for minutes in (0, 60, 60):
        await world.run(minutes=minutes)
    assert len(world.ntfy.sent) == 1
    since = world.saved()["problems"]["queue_dry"]["since"]
    world.gitea.issues = dry_tickets() + busy_small()  # every slot busy, nothing fed
    for _ in range(3):
        await world.run(minutes=60)
    assert len(world.ntfy.sent) == 1 and world.saved()["problems"]["queue_dry"]["since"] == since
    world.gitea.issues = dry_tickets()  # a slot free again, still dry
    for _ in range(3):
        await world.run(minutes=60)
    assert len(world.ntfy.sent) == 1  # no "Back to normal", no second dry push
    status = json.loads(world.state_path.with_name("office_queue.json").read_text(encoding="utf-8"))
    assert status["dry_since"] == since


async def test_the_slots_repo_variable_is_not_read_as_the_manager_runs_with_no_fixed_number(world):
    world.gitea.variables["OFFICE_SLOTS"] = "1"
    world.gitea.issues = dry_tickets() + [issue(n, "in-progress") for n in range(10, 20)]
    for minutes in (0, 60, 60):
        await world.run(minutes=minutes)
    assert len(world.ntfy.sent) == 1


def test_free_slots_counts_the_managers_way():
    small, other = ticket(6, "in-progress", "office-small"), ticket(7, "in-progress")
    assert free_slots(office(small), SETTINGS) == 1  # office-small: 2 slots
    assert free_slots(office(small, other), SETTINGS) == 0
    assert free_slots(office(small, other, pr_linked={7}), SETTINGS) == 1  # its PR is open: no slot held
    assert free_slots(office(ticket(7, "in-progress")), SETTINGS) > 0  # no fixed number


def test_a_status_that_cant_be_written_is_only_logged(tmp_path, caplog):
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    write_queue_status(blocked / "office_queue.json", 2, None, NOW)  # its folder is a file
    assert "could not write the queue status" in caplog.text


async def test_the_health_status_says_ready_and_fed_or_dry_since(world):
    status = world.state_path.with_name("office_queue.json")
    world.gitea.issues = dry_tickets()
    await world.run()
    first = json.loads(status.read_text(encoding="utf-8"))
    assert first["ready"] == 2 and first["dry_since"] == "2026-11-05T07:00:00Z"
    await world.run(minutes=60)
    assert json.loads(status.read_text(encoding="utf-8"))["dry_since"] == first["dry_since"]
    world.gitea.issues.append(issue(500))
    await world.run(minutes=60)
    fed = json.loads(status.read_text(encoding="utf-8"))
    assert fed["ready"] == 2 and fed["dry_since"] is None


async def test_adding_a_milestone_to_the_one_list_makes_the_top_up_and_the_manager_act_on_it(world):
    world.gitea.issues = [issue(500, milestone="v0.1.0")]
    world.gitea.variables["OFFICE_MILESTONES"] = "Earning"
    await world.run()
    assert world.gitea.posts == []
    world.gitea.variables["OFFICE_MILESTONES"] = "Earning,v0.1.0"
    await world.run(minutes=60)
    assert world.gitea.posts == [500]
    for raw, starts in (("Earning", []), ("Earning, v0.1.0", [500])):  # the manager, from the same text
        allowed = set(allowed_milestones(raw))
        t = Ticket(number=500, title="T", body="Add a thing.", author=BOT, labels={"office-queue"},
                   milestone="v0.1.0",
                   queued_by_owner=queue_counts(BOT, OWNER, "v0.1.0", bot=BOT, bot_milestones=allowed))
        plan = make_plan([t], owner=OWNER, open_prs=set(), pr_linked=set(), running=set(), slots=1, max_open=0,
                         runs_today=0, daily_cap=0, milestones=allowed, now=NOW)
        assert [s.number for s in plan.start] == starts


async def test_the_old_bot_variable_no_longer_widens_anything(world):
    world.gitea.issues = [issue(500, milestone="v0.2.0")]
    world.gitea.variables["OFFICE_BOT_QUEUE_MILESTONES"] = "Earning,v0.1.0,v0.2.0"
    await world.run()
    assert world.gitea.posts == []


def test_an_empty_list_lets_the_manager_see_every_milestone_but_the_bot_queue_nothing():
    assert allowed_milestones("") == allowed_milestones(None) == frozenset()
    assert not queue_counts(BOT, OWNER, "Earning", bot=BOT, bot_milestones=set(allowed_milestones("")))


async def test_three_ready_is_no_alarm(world):
    world.gitea.issues = [issue(n, "office-queue") for n in (100, 101, 102)]
    await world.run()
    assert world.ntfy.sent == []


async def test_adding_something_is_no_alarm_even_with_few_ready(world):
    world.gitea.issues = [issue(500)]
    await world.run()
    assert world.ntfy.sent == []


async def test_office_alerts_off_silences_the_push_but_not_the_top_up(world):
    world.alerts_path.write_text(json.dumps({"v": 1, "mode": "off", "problems": {}, "last_ok": None}))
    world.gitea.issues = [issue(5, "from-github")]
    await world.run()
    assert world.ntfy.sent == []


# -- a dry run

async def test_a_dry_run_adds_logs_and_saves_nothing(world):
    world.gitea.issues = [issue(500), issue(501)]
    out = await world.run(dry_run=True)
    assert "would add: #500, #501" in out
    assert world.gitea.posts == [] and world.log() == [] and not world.state_path.exists()
    assert {m for m, _, _ in world.gitea.calls} == {"GET"}


async def test_a_dry_run_ignores_the_hour(world):
    world.gitea.issues = [issue(500)]
    await world.run()
    assert await world.run(minutes=1, dry_run=True) is not None


# -- the log

@pytest.mark.parametrize("title, shown", [("Line one\nFAKE #1 added", "Line one FAKE #1 added"),
                                          ("Tab\tand\r\nreturn", "Tab and return"),
                                          ("x" * 500, "x" * topup.TITLE_CHARS)])
async def test_a_title_stays_one_short_line_in_the_log(world, title, shown):
    world.gitea.issues = [issue(500, title=title)]
    await world.run()
    assert world.log() == [f"2026-11-05T07:00:00Z queuing #500 {shown}"]


def test_the_log_cant_grow_for_good(tmp_path, monkeypatch):
    monkeypatch.setattr(office_queue_topup_read, "LOG_CAP", 1000)  # the log writer lives there since #1725
    path = tmp_path / "data" / "office_topup.log"
    for n in range(200):
        write_log(path, f"line {n:03} of the log")
    lines = path.read_text().splitlines()
    assert path.stat().st_size <= 1100 and lines[-1] == "line 199 of the log" and lines[0].startswith("line ")


async def test_a_top_up_on_its_own_returns_what_really_happened(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.after_read = {501: issue(501, "blocked")}
    done = await top_up(world.gitea, NOW, world.log_path)
    assert done.ready == 0 and done.added == (500,)
