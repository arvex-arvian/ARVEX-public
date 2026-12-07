import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from arvex.autopilot.oks import OkItem
from arvex.skills import SkillContext, discover
from arvex.skills.office_status import (
    OfficeStatusSkill,
    building_names,
    clean_title,
    self_check_lines,
    stage_of,
    status_line,
)
from arvex.watch.github import GitHubClient
from scripts.office_board import stage_of as board_stage_of

SEARCH = json.loads((Path(__file__).parent / "fixtures" / "github" / "office_search.json").read_text())
TOKEN = "ghp_SENTINEL_TOKEN_123"
REPO = "dilshan/arvex"
URL = "https://api.github.com/search/issues"
NOW = datetime(2026, 10, 27, 15, 30, tzinfo=timezone(timedelta(hours=11)))
NO_ACCESS = "I haven't been given access to GitHub."
UNREACHABLE = "I can't reach GitHub right now."


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        return self._body


class FakeSession:
    """Answers search GETs by a word in the query: `routes` maps it to (status, body) or an exception."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.closed = False

    def get(self, url, params=None, headers=None, allow_redirects=True, timeout=None):
        self.calls.append(SimpleNamespace(url=url, params=params, headers=headers,
                                          allow_redirects=allow_redirects, timeout=timeout))
        q = (params or {}).get("q", "")
        answer = next((a for key, a in self.routes.items() if key in q), (404, {}))
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(*answer)

    async def close(self):
        self.closed = True


def busy():
    return {"in-progress": (200, SEARCH["busy_issues"]), "status:failure": (200, SEARCH["red_none"]),
            "is:merged": (200, SEARCH["busy_merged"]), "label:needs-info,blocked": (200, SEARCH["busy_waiting"])}


def quiet():
    return {key: (200, SEARCH["empty"]) for key in busy()}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def make(monkeypatch):
    skills = []

    def build(routes, token=TOKEN, repo=REPO):
        monkeypatch.setenv("GITHUB_TOKEN", token)
        monkeypatch.setenv("ARVEX_GITHUB_REPO", repo)
        session, clock = FakeSession(routes), Clock()
        skill = OfficeStatusSkill(clock=clock, now=lambda: NOW)
        assert skill.setup(SkillContext())
        if skill.client is not None:
            skill.client = GitHubClient(TOKEN, REPO, session_factory=lambda: session, timeout=skill.client.timeout)
        skills.append(skill)
        return SimpleNamespace(skill=skill, session=session, clock=clock)

    yield build


async def say(rig, text):
    request = rig.skill.match(text)
    assert request is not None, text
    return await rig.skill.run(SkillContext(), request)


# --- phrases ---------------------------------------------------------------
@pytest.mark.parametrize("text, kind", [
    ("ARVEX, how's the office?", "status"),
    ("How is the office doing?", "status"),
    ("office status", "status"),
    ("What's the office status?", "status"),
    ("give me an office update", "status"),
    ("What got merged today?", "merged"),
    ("Anything merged today?", "merged"),
    ("what's been merged today", "merged"),
    ("Has anything been merged today?", "merged"),
    ("what did we merge today", "merged"),
    ("Anything waiting on me?", "waiting"),
    ("Is there anything waiting for me?", "waiting"),
    ("Does anything need me?", "waiting"),
    ("what's waiting on me", "waiting"),
    ("I'm in the office. How many employees are working now?", "status"),
    ("how many devs are working", "status"),
    ("how many AI employees are busy right now", "status"),
    ("who's working in the office now", "status"),
    ("ARVEX, is the office OK?", "status"),  # #1378
    ("is the office okay", "status"),
    ("is everything in the office alright?", "status"),
])
def test_matches_the_three_questions_and_rewordings(text, kind):
    assert OfficeStatusSkill().match(text) == (kind, False)


@pytest.mark.parametrize("text, request_", [
    ("what got merged today with PR numbers?", ("merged", True)),
    ("which PRs got merged today", ("merged", True)),
    ("anything waiting on me with numbers", ("waiting", True)),
])
def test_numbers_only_when_asked(text, request_):
    assert OfficeStatusSkill().match(text) == request_


@pytest.mark.parametrize("text", [
    "open the office", "how's the weather", "how many people are coming to dinner", "what got merged",
    "the office is cold today",
    "tell me when PR 42 is merged", "any reviews on my PRs", "is anything waiting on me in the office "
    "this afternoon before my meeting starts at three",
])
def test_leaves_other_things_alone(text):
    assert OfficeStatusSkill().match(text) is None


def test_found_by_discovery():
    assert OfficeStatusSkill in discover()


def test_no_other_skill_takes_these_questions():
    phrases = ["how's the office?", "office status", "what got merged today?", "which PRs got merged today",
               "anything waiting on me?", "does anything need me?", "is the office OK?"]
    for cls in discover():
        if cls is OfficeStatusSkill:
            continue
        try:
            other = cls()
        except TypeError:  # needs arguments; such skills are set up with them in their own tests
            continue
        for text in phrases:
            assert other.match(text) is None, (cls.__name__, text)


# --- stage rules -------------------------------------------------------------
@pytest.mark.parametrize("labels", [
    set(), {"in-progress"}, {"in-review"}, {"in-progress", "in-review"}, {"blocked"}, {"needs-info"},
    {"in-review", "blocked"}, {"office-failed"}, {"office-retried"}, {"office-failed", "office-retried"},
    {"in-progress", "needs-info"}, {"feature", "bug"},
])
def test_stage_rules_match_the_office_board(labels):
    board = board_stage_of({"state": "OPEN", "labels": [{"name": n} for n in labels]})
    ours = stage_of(labels)
    assert ours == (board if board in ("In progress", "In review", "Blocked") else "Other")


# --- answers ---------------------------------------------------------------
async def test_busy_office(make):
    rig = make(busy())
    assert await say(rig, "how's the office?") == "Three in progress, two in review, one blocked. Checks are green."
    queries = sorted(c.params["q"] for c in rig.session.calls)
    assert queries == [f"repo:{REPO} is:issue is:open label:in-progress,in-review,blocked,needs-info,office-retried",
                       f"repo:{REPO} is:pr is:open status:failure"]


async def test_red_checks_are_counted(make):
    routes = busy()
    routes["status:failure"] = (200, SEARCH["red_two"])
    assert await say(make(routes), "office status") == (
        "Three in progress, two in review, one blocked. Two PRs have red checks.")


async def test_empty_day(make):
    rig = make(quiet())
    assert await say(rig, "how's the office") == "All quiet. Nothing in progress."
    assert await say(rig, "what got merged today") == "Nothing's been merged yet today."
    assert await say(rig, "anything waiting on me") == "Nothing's waiting on you."


async def test_merged_today_speaks_three_clean_titles_then_more(make):
    rig = make(busy())
    answer = await say(rig, "what got merged today?")
    assert answer == ("Five things: Captions fade, timer sounds, "
                      "One two three four five six seven eight nine ten eleven twelve, and 2 more.")
    assert "ghp_" not in answer and "api" not in answer.lower() and "#" not in answer and "1001" not in answer
    # since local midnight (00:00 at +11:00 is 13:00 UTC the day before)
    assert rig.session.calls[0].params["q"] == f"repo:{REPO} is:pr is:merged merged:>=2026-10-26T13:00:00Z"


async def test_merged_today_with_numbers(make):
    routes = busy()
    routes["is:merged"] = (200, SEARCH["two_merged"])
    rig = make(routes)
    assert await say(rig, "what got merged today?") == "Two things: Captions fade, and Timer sounds."
    rig.skill._cache.clear()
    assert await say(rig, "which PRs got merged today") == (
        "Two things: PR 1001, Captions fade, and PR 1003, Timer sounds.")


async def test_merged_with_no_speakable_title(make):
    routes = busy()
    routes["is:merged"] = (200, {"total_count": 1, "items": [{"number": 5, "title": "rotate the secret"}]})
    assert await say(make(routes), "anything merged today") == "One thing merged today."


async def test_waiting_on_me(make):
    rig = make(busy())
    answer = await say(rig, "anything waiting on me?")
    assert answer == "Yes, two tickets need you: Wake word ticket, and Weather tool."
    assert "BODY" not in answer
    assert rig.session.calls[0].params["q"] == f"repo:{REPO} is:issue is:open label:needs-info,blocked"


async def test_bodies_are_never_spoken(make):
    rig = make(busy())
    for text in ("how's the office", "what got merged today", "anything waiting on me"):
        assert "SHOULD-NOT-BE-SPOKEN" not in await say(rig, text)


# --- failures --------------------------------------------------------------
async def test_no_token_makes_no_request(make):
    rig = make(busy(), token="")
    for text in ("how's the office", "what got merged today", "anything waiting on me"):
        assert await say(rig, text) == NO_ACCESS
    assert rig.session.calls == []


async def test_bad_repo_setting(make, caplog):
    with caplog.at_level(logging.WARNING):
        rig = make(busy(), repo="not a repo")
    assert await say(rig, "how's the office") == "I don't know which GitHub repository to look at."
    assert TOKEN not in caplog.text


@pytest.mark.parametrize("answer", [
    (401, {"message": "Bad credentials"}), (500, {}), TimeoutError(), aiohttp.ServerTimeoutError(),
    aiohttp.ClientConnectionError(), (200, ["not", "a", "dict"]),
])
@pytest.mark.parametrize("text", ["how's the office", "what got merged today", "anything waiting on me"])
async def test_errors_say_github_is_unreachable(make, answer, text):
    routes = {key: answer for key in busy()}
    assert await say(make(routes), text) == UNREACHABLE


async def test_one_failing_call_spoils_the_status_without_crashing(make):
    routes = busy()
    routes["status:failure"] = (500, {})
    assert await say(make(routes), "how's the office") == UNREACHABLE


async def test_get_only_with_a_short_timeout_and_no_redirects(make):
    rig = make(busy())
    for text in ("how's the office", "what got merged today", "anything waiting on me"):
        await say(rig, text)
    assert len(rig.session.calls) == 4
    for call in rig.session.calls:
        assert call.url == URL
        assert call.allow_redirects is False
        assert call.timeout.total <= 1.5
        assert call.headers["Authorization"] == f"Bearer {TOKEN}"


async def test_answers_are_cached_for_a_minute(make):
    rig = make(busy())
    await say(rig, "what got merged today")
    await say(rig, "what got merged today")
    assert len(rig.session.calls) == 1
    rig.clock.now += 61
    await say(rig, "what got merged today")
    assert len(rig.session.calls) == 2


async def test_errors_are_not_cached(make):
    routes = busy()
    routes["is:merged"] = (500, {})
    rig = make(routes)
    assert await say(rig, "what got merged today") == UNREACHABLE
    rig.session.routes["is:merged"] = (200, SEARCH["two_merged"])
    assert await say(rig, "what got merged today") == "Two things: Captions fade, and Timer sounds."


async def test_close_closes_the_session(make):
    rig = make(busy())
    await say(rig, "how's the office")
    await rig.skill.close()
    assert rig.session.closed


# --- titles ----------------------------------------------------------------
@pytest.mark.parametrize("title, spoken", [
    ("Bug: captions flicker (#12)", "captions flicker"),
    ("Dev: \"how's the office?\" spoken status", "\"how's the office?\" spoken status"),
    ("**Bold** `code` [link]", "Bold code link"),
    ("my password is hunter2", ""),
    ("   ", ""),
    (None, ""),
    (" ".join(["word"] * 20), " ".join(["word"] * 12)),
    # #1264: `_` turns into spaces when cleaned, so the token is checked on the raw title
    ("Bug: login fails with ab12_cd34_ef56_gh78_ij90_kl", ""),
    ("Bug: login fails with", "login fails with"),
    (" ".join(["word"] * 12) + " ab12cd34ef56gh78ij90kl12mn", ""),  # a token past the 12-word cut
])
def test_clean_title(title, spoken):
    assert clean_title(title) == spoken


# ---------------------------------------------------------------- the office on our own Gitea (#908)


ISSUES = [{"number": 1, "title": "Feature: captions fade", "labels": [{"name": "in-progress"}]},
          {"number": 2, "title": "Bug: timer sound", "labels": [{"name": "in-review"}]},
          {"number": 3, "title": "Needs a decision on voices", "labels": [{"name": "needs-info"}]},
          {"number": 4, "title": "Just an idea", "labels": []}]


CI, GATE = "CI / test (ubuntu-latest, 3.12) (pull_request)", "Approval gate / approve (pull_request)"
STATUSES = {  # Gitea's combined state is "failure" for both: only aaa has a red real CI check (#1264)
    "aaa": {"state": "failure", "statuses": [{"id": 1, "context": CI, "status": "failure"}]},
    "bbb": {"state": "failure", "statuses": [{"id": 1, "context": CI, "status": "failure"},
                                             {"id": 2, "context": CI, "status": "success"},
                                             {"id": 3, "context": GATE, "status": "failure"}]},
}


class FakeGitea:
    def __init__(self, fail=None, runs=(), runs_fail=False, issues=None):
        self.fail, self.calls, self.runs, self.runs_fail = fail, [], list(runs), runs_fail
        self.issues = ISSUES if issues is None else issues

    async def call(self, method, path, params=None, body=None):
        from arvex.watch.gitea import GiteaError

        self.calls.append(path)
        if self.fail:
            raise GiteaError(self.fail)
        if path == "/actions/runs":
            if self.runs_fail:
                raise GiteaError(500)
            assert params["status"] == "queued"
            return {"workflow_runs": self.runs}  # every run, like a Gitea that ignores the status filter
        if path == "/issues":
            return self.issues
        if path == "/pulls" and params["state"] == "open":
            return [{"head": {"sha": "aaa"}}, {"head": {"sha": "bbb"}}]
        if path == "/pulls":
            return [{"number": 9, "title": "Faster wake word", "merged_at": NOW.astimezone(timezone.utc).isoformat()},
                    {"number": 8, "title": "Old one", "merged_at": "2026-01-01T00:00:00Z"},
                    {"number": 7, "title": "Closed, not merged", "merged_at": None}]
        if path.startswith("/commits/"):
            return STATUSES["aaa" if "aaa" in path else "bbb"]
        raise AssertionError(path)

    async def close(self):
        pass


def gitea_skill(fail=None, oks=(), **fake):
    skill = OfficeStatusSkill(clock=lambda: 0.0, now=lambda: NOW, oks=lambda: None if oks is None else list(oks))
    skill.gitea = FakeGitea(fail, **fake)
    return skill


def office_run(status, path="office.yml@refs/heads/main"):
    return {"status": status, "path": path}


async def test_gitea_status_says_how_many_wait_for_a_runner():  # #1153
    # Only queued office runs count: not CI, not a run held by concurrency (`waiting`), and not a finished
    # run an older Gitea returns because it ignores the status filter.
    runs = [office_run("queued"), office_run("waiting"), office_run("completed"),
            office_run("queued", "ci.yml@refs/heads/main")]
    said = await gitea_skill(runs=runs).run(None, ("status", False))
    assert said == "One waiting for a runner, one in review, one blocked. One PR has red checks."


async def test_a_queued_run_for_an_in_review_ticket_is_not_said_to_wait():  # #1153
    # A review-role run queues too, but nothing being built waits, so the answer stays as before.
    said = await gitea_skill(runs=[office_run("queued")], issues=ISSUES[1:]).run(None, ("status", False))
    assert said == "One in review, one blocked. One PR has red checks."


def test_status_line_splits_building_from_waiting_for_a_runner():
    issues = [{"title": f"T{n}", "labels": [{"name": "in-progress"}]} for n in range(5)]
    assert status_line(issues, 0, titles=True, waiting=3) == (
        "Two building, three waiting for a runner. Checks are green.")
    assert status_line(issues[:2], 0, titles=True, waiting=7) == "Two waiting for a runner. Checks are green."
    assert status_line(issues, 0, titles=True).startswith("Building ")  # nothing waits: as before


def test_more_runs_wait_than_tickets_build_with_review_and_blocked_counts():
    # Review-role runs queue as well, so the count is clamped to the tickets in progress and the other stages
    # are still spoken, in their usual order.
    issues = [{"title": f"T{n}", "labels": [{"name": "in-progress"}]} for n in range(2)]
    issues += [{"title": "R", "labels": [{"name": "in-review"}]}, {"title": "B", "labels": [{"name": "blocked"}]}]
    assert status_line(issues, 1, titles=True, waiting=5) == (
        "Two waiting for a runner, one in review, one blocked. One PR has red checks.")
    assert status_line(issues[2:], 0, titles=True, waiting=5) == "One in review, one blocked. Checks are green."


async def test_a_runs_list_that_cant_be_read_keeps_the_rest_of_the_answer():
    said = await gitea_skill(runs_fail=True).run(None, ("status", False))
    assert said == "Building captions fade. One in review, one blocked. One PR has red checks."


async def test_gitea_status_counts_stages_and_red_checks():
    skill = gitea_skill()
    said = await skill.run(None, ("status", False))
    assert said == "Building captions fade. One in review, one blocked. One PR has red checks."


@pytest.mark.parametrize("statuses, red", [
    ([{"id": 1, "context": GATE, "status": "failure"}], False),  # only the approval gate fails
    ([{"id": 1, "context": "lint", "status": "error"}, {"id": 2, "context": CI, "status": "success"}], False),
    ([{"id": 1, "context": CI, "status": "success"}, {"id": 2, "context": CI, "status": "failure"}], True),
    ([{"id": 1, "context": CI, "status": "error"}], True),
    ([{"id": 2, "context": CI, "status": "success"}, {"id": 1, "context": CI, "status": "failure"}], False),
])
async def test_gitea_red_checks_count_only_the_newest_real_ci(monkeypatch, statuses, red):  # #1264
    monkeypatch.setitem(STATUSES, "aaa", {"state": "failure", "statuses": statuses})
    said = await gitea_skill().run(None, ("status", False))
    assert said.endswith("One PR has red checks." if red else "Checks are green.")


async def test_gitea_stage_counts_read_every_page_of_open_issues():  # #1264: the office keeps about 180 open
    issues = [{"number": n, "title": f"Ticket {n}", "labels": [{"name": "in-review"}]} for n in range(180)]

    class Paged(FakeGitea):
        async def call(self, method, path, params=None, body=None):
            if path == "/issues":
                self.calls.append(path)
                start = (params["page"] - 1) * params["limit"]
                return issues[start:start + params["limit"]]
            return await super().call(method, path, params, body)

    skill = gitea_skill()
    skill.gitea = Paged()
    said = await skill.run(None, ("status", False))
    assert said == "180 in review. One PR has red checks."
    assert skill.gitea.calls.count("/issues") == 4  # the short fourth page ends the loop


@pytest.mark.parametrize("titles, spoken", [
    (["Feature: AI character channel", "Owner lock"], "AI character channel and owner lock"),
    (["One", "Two", "Three", "Four"], "one, two and 2 more"),
    (["my password is hunter2", "Owner lock"], "owner lock and 1 more"),  # a secret is never spoken
    ([" ".join(f"w{n}" for n in range(15))], " ".join(f"w{n}" for n in range(8))),  # 8 words at most
    (["`**`", None], ""),
])
def test_building_names(titles, spoken):
    assert building_names([{"title": t} for t in titles]) == spoken


def test_status_line_names_what_is_being_built():
    building = [{"title": t, "labels": [{"name": "in-progress"}]} for t in ("Captions fade", "Owner lock", "Timer")]
    review = [{"title": "Done", "labels": [{"name": "in-review"}]}] * 2
    assert status_line(building + review, 0, titles=True) == ("Building captions fade, owner lock and 1 more. "
                                                             "Two in review. Checks are green.")
    assert status_line(building[:1], 0, titles=True) == "Building captions fade. Checks are green."
    assert status_line(review, 0, titles=True) == "Two in review. Checks are green."  # nothing in progress
    assert status_line([], 0, titles=True) == "All quiet. Nothing in progress."
    untitled = [{"labels": [{"name": "in-progress"}]}]
    assert status_line(untitled, 0, titles=True) == "One in progress. Checks are green."  # no title fit to speak
    assert status_line(building, 0) == "Three in progress. Checks are green."  # GitHub path: counts as before


async def test_gitea_merged_today_and_waiting():
    skill = gitea_skill()
    assert await skill.run(None, ("merged", True)) == "One thing: PR 9, Faster wake word."
    assert await skill.run(None, ("waiting", False)) == (
        "One thing needs you. Ticket 3 needs your answer: Needs a decision on voices.")  # the asks (#1060)


async def test_gitea_answers_are_cached_for_a_minute():
    skill = gitea_skill()
    await skill.run(None, ("status", False))
    first = len(skill.gitea.calls)
    await skill.run(None, ("waiting", False))  # the open issues come from the cache
    assert len(skill.gitea.calls) == first


async def test_gitea_unreachable():
    assert await gitea_skill(fail=500).run(None, ("status", False)) == "I can't reach the office's server right now."


def test_a_gitea_token_switches_the_skill_to_gitea(monkeypatch):
    monkeypatch.setenv("ARVEX_GITEA_TOKEN", "t0k3n")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    skill = OfficeStatusSkill()
    skill.setup(SkillContext())
    assert skill.gitea is not None and skill.client is None


# ---------------------------------------------------------------- "what do you need from me?" (#1060)


def ok(n, kind, summary):
    return OkItem(n, kind, summary, f"{kind}:{n}", f"2026-10-29T0{n}:00:00")


SEND = ok(1, "send", "2 buyer reply drafts")
PAYOUT = ok(2, "money", "Payout sign-up")
UPLOAD = ok(3, "upload", "the Nova Short")


class TicketsGitea(FakeGitea):
    def __init__(self, tickets, fail=None):
        super().__init__(fail)
        self.tickets = tickets

    async def call(self, method, path, params=None, body=None):
        if path == "/issues" and not self.fail:
            self.calls.append(path)
            return self.tickets
        return await super().call(method, path, params, body)


def ticket(n, title, label="needs-info"):
    return {"number": n, "title": title, "labels": [{"name": label}]}


def asks_skill(tickets=(), oks=(), fail=None):
    skill = gitea_skill(oks=oks)
    skill.gitea = TicketsGitea(list(tickets), fail)
    return skill


@pytest.mark.parametrize("text", ["What do you need from me?", "what do you need me to do", "anything waiting on me?"])
async def test_asks_mixed_in_the_designed_order(text):
    skill = asks_skill([ticket(1058, "Bug: owner lock wording"), ticket(1059, "Done", "in-review")],
                       oks=[PAYOUT, SEND])
    assert await skill.run(None, skill.match(text)) == (
        "Three things need you. Send 2 buyer reply drafts, waiting for your OK. Payout sign-up, which you do by "
        "hand. Ticket 1058 needs your answer: owner lock wording. Say what's waiting for my OK to go through them.")


async def test_asks_are_capped_at_five_then_the_rest_counted():
    tickets = [ticket(1000 + n, f"Question {n}", "blocked") for n in range(5)]
    said = await asks_skill(tickets, oks=[SEND, UPLOAD]).run(None, ("waiting", False))
    assert said == ("Seven things need you. Send 2 buyer reply drafts, waiting for your OK. Upload the Nova Short, "
                    "waiting for your OK. Ticket 1000 needs your answer: Question 0. Ticket 1001 needs your answer: "
                    "Question 1. Ticket 1002 needs your answer: Question 2. And two more. "
                    "Say what's waiting for my OK to go through them.")


async def test_a_ticket_with_no_title_fit_to_speak():
    said = await asks_skill([ticket(1058, "my password is hunter2"), ticket(1060, None)]).run(None, ("waiting", False))
    assert said == "Two things need you. Ticket 1058 needs your answer. Ticket 1060 needs your answer."


async def test_nothing_waiting():
    assert await asks_skill().run(None, ("waiting", False)) == "Nothing needs you right now."


async def test_gitea_down_never_says_nothing_needs_you():
    assert await asks_skill(fail=500).run(None, ("waiting", False)) == (
        "Nothing is waiting for your OK, but I couldn't check the office.")
    assert await asks_skill(fail=500, oks=[SEND]).run(None, ("waiting", False)) == (
        "One thing needs you. Send 2 buyer reply drafts, waiting for your OK. "
        "Say what's waiting for my OK to go through them. I couldn't check the office.")


async def test_an_unreadable_ok_queue_is_said():
    assert await asks_skill(oks=None).run(None, ("waiting", False)) == (
        "No tickets need your answer, but I couldn't check the OK list.")
    assert await asks_skill([ticket(1058, "Owner lock")], oks=None).run(None, ("waiting", False)) == (
        "One thing needs you. Ticket 1058 needs your answer: Owner lock. I couldn't check the OK list.")
    assert await asks_skill(fail=500, oks=None).run(None, ("waiting", False)) == (
        "I couldn't check the office right now.")


def test_the_ok_queue_is_read_from_the_autopilot(monkeypatch):
    from arvex.autopilot import jobs as autopilot_jobs
    from arvex.skills.office_status import _waiting_oks

    monkeypatch.setattr(autopilot_jobs, "QUEUE", None)
    assert _waiting_oks() is None

    class Queue:
        def waiting(self):
            return [SEND]

    monkeypatch.setattr(autopilot_jobs, "QUEUE", Queue())
    assert _waiting_oks() == [SEND]

    class Broken:
        def waiting(self):
            raise ValueError("bad item")

    monkeypatch.setattr(autopilot_jobs, "QUEUE", Broken())
    assert _waiting_oks() is None


@pytest.mark.parametrize("text", ["What's waiting for my OK?", "is anything waiting for my ok",
                                  "what needs my okay"])
def test_waiting_for_my_ok_stays_with_the_autopilot(text):
    from arvex.skills.autopilot import AutopilotSkill

    assert OfficeStatusSkill().match(text) is None
    assert AutopilotSkill().match(text) == ("ok", "list")


@pytest.mark.parametrize("text", ["What do you need?", "what do you need"])
def test_what_do_you_need_alone_goes_to_claude(text):
    assert OfficeStatusSkill().match(text) is None


# --- the office alarm's self-check problems (#1378) ---------------------------

def alarm_state(path, *ids):
    entry = {"since": "2026-11-06T00:00:00Z", "told": "2026-11-06T00:00:00Z"}
    path.write_text(json.dumps({"v": 1, "last_run": None, "cooldown": {}, "problems": {cid: entry for cid in ids}}))


def test_self_check_lines_use_fixed_words():
    assert self_check_lines([]) == ""
    assert self_check_lines(["settings_invalid"]) == "Self-check: the office settings file is broken."
    assert self_check_lines(["hq_stale"]) == "Self-check: the HQ data is out of date."  # #1441
    assert self_check_lines(["runner_unseen:DILSHAN-3", "restart_failed:DILSHAN-3", "feed_stale"]) == (
        "Self-check: the bug watch feed has stopped, and runner DILSHAN-3 is down and couldn't be restarted.")
    assert self_check_lines(["workflow_disabled:a.yml", "workflow_disabled:b.yml", "pr_no_ci:12"]) == (
        "Self-check: two office workflows are switched off, and one PR has had no CI for hours.")


async def test_status_adds_the_open_self_check_problems(tmp_path):
    alarm_state(tmp_path / "office_localcheck.json", "settings_keys", "runner_unseen:DILSHAN-2")
    alarm_state(tmp_path / "office_selfcheck.json", "helper_down")
    skill = gitea_skill()
    skill.data_dir = tmp_path
    said = await skill.run(None, ("status", False))
    assert said == ("Building captions fade. One in review, one blocked. One PR has red checks. Self-check: the "
                    "merge helper has stopped, runner DILSHAN-2 is down, and the office settings file is missing a "
                    "section.")
    assert "Self-check" not in await skill.run(None, ("merged", False))  # only the status answer


async def test_status_says_the_self_check_problems_even_when_gitea_cant_be_reached(tmp_path):
    alarm_state(tmp_path / "office_localcheck.json", "settings_invalid")
    skill = gitea_skill(fail=500)
    skill.data_dir = tmp_path
    said = await skill.run(None, ("status", False))
    assert said == "I can't reach the office's server right now. Self-check: the office settings file is broken."


@pytest.mark.parametrize("content", [None, "not json", '{"v": 1}', json.dumps(
    {"v": 1, "last_run": None, "cooldown": {}, "problems": {"rm -rf /": {"since": "x", "told": None}}})])
async def test_missing_or_broken_alarm_files_add_nothing(tmp_path, content):
    if content is not None:
        (tmp_path / "office_localcheck.json").write_text(content)
    skill = gitea_skill()
    skill.data_dir = tmp_path
    said = await skill.run(None, ("status", False))
    assert said == "Building captions fade. One in review, one blocked. One PR has red checks."


def test_the_alarm_files_are_found_next_to_the_database(tmp_path):
    skill = OfficeStatusSkill()
    skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.data_dir == tmp_path
