import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.github import GitHubSkill
from arvex.skills.watch import WatchSkill
from arvex.watch import WatchList
from arvex.watch.github import GitHubClient, GitHubError, review_summary

FIX = Path(__file__).parent / "fixtures" / "github"
PULLS = json.loads((FIX / "pulls.json").read_text())
RUNS = json.loads((FIX / "check_runs.json").read_text())
REVIEWS = json.loads((FIX / "reviews.json").read_text())
TOKEN = "ghp_SENTINEL_TOKEN_123"
REPO = "dilshan/arvex"
BASE = f"https://api.github.com/repos/{REPO}"


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    """Answers GETs from `routes` (url -> (status, body) or an exception) and records every call."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []
        self.closed = False

    def get(self, url, params=None, headers=None, allow_redirects=True, timeout=None):
        self.calls.append(SimpleNamespace(method="GET", url=url, params=params, headers=headers,
                                          allow_redirects=allow_redirects, timeout=timeout))
        answer = self.routes.get(url, (404, {}))
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(*answer)

    async def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Notifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=None):
        self.sent.append(text)


def routes(pr="open", runs="passed"):
    return {f"{BASE}/pulls/42": (200, PULLS[pr]), f"{BASE}/commits/aaa111/check-runs": (200, RUNS[runs]),
            f"{BASE}/commits/bbb222/check-runs": (200, RUNS["passed"])}


@pytest.fixture
async def rig(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setenv("ARVEX_GITHUB_REPO", REPO)
    session, clock, notifier = FakeSession(routes()), Clock(), Notifier()
    watch = WatchSkill()
    ctx = SkillContext(assistant=SimpleNamespace(skills=[watch]), notifier=notifier)
    assert watch.setup(ctx)

    async def idle(_):  # ticks are driven by the test
        await asyncio.sleep(3600)

    watch.watchlist = WatchList(notifier.notify, clock=clock, sleep=idle)
    skill = GitHubSkill()
    assert skill.setup(ctx)
    skill.client = GitHubClient(TOKEN, REPO, session_factory=lambda: session)
    yield SimpleNamespace(skill=skill, ctx=ctx, session=session, clock=clock, notifier=notifier, wl=watch.watchlist)
    await skill.close()
    await watch.watchlist.close()


async def say(rig, text):
    request = rig.skill.match(text)
    assert request is not None, text
    return await rig.skill.run(rig.ctx, request)


async def poll(rig, minutes=1):
    rig.clock.now += 60 * minutes
    await rig.wl.tick()


# --- phrases ---------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Tell me when PR 42's checks finish", ("checks", 42)),
    ("tell me when PR 42's checks are done", ("checks", 42)),
    ("Hey ARVEX, let me know when pull request 42 CI finishes.", ("checks", 42)),
    ("tell me when PR 42 is merged", ("merged", 42)),
    ("tell me when PR 7 gets merged", ("merged", 7)),
    ("Any reviews on my PRs?", ("reviews", 0)),
    ("have I got any new reviews on my pull requests", ("reviews", 0)),
    ("stop watching PR 42", ("stop", 42)),
])
def test_match(text, expected):
    assert GitHubSkill().match(text) == expected


@pytest.mark.parametrize("text", [
    "tell me when the download finishes", "tell me when CI finishes", "merge PR 42", "approve PR 42",
    "any reviews", "stop watching the download", "tell me about PR 42", "stop watching pr",
])
def test_match_leaves_other_requests_alone(text):
    assert GitHubSkill().match(text) is None


def test_the_skill_is_found_automatically():
    assert GitHubSkill in discover()


# --- watching checks -------------------------------------------------------
async def test_checks_watcher_is_labelled_and_polls_every_minute(rig):
    assert await say(rig, "tell me when PR 42's checks finish") == "Okay, I'll tell you when PR 42's checks finish."
    (watcher,) = rig.wl.list()
    assert (watcher.label, watcher.interval) == ("PR 42 checks", 60.0)


@pytest.mark.parametrize("runs, text", [
    ("passed", "PR 42's checks passed."),
    ("failed", "PR 42's checks failed: two of three failed."),
])
async def test_finished_checks_are_announced(rig, runs, text):
    rig.session.routes.update(routes(runs=runs))
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    assert rig.notifier.sent == [text]
    assert rig.wl.list() == []


@pytest.mark.parametrize("runs", ["running", "empty"])
async def test_unfinished_or_missing_checks_stay_quiet(rig, runs):
    rig.session.routes.update(routes(runs=runs))
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    assert rig.notifier.sent == []
    assert len(rig.wl.list()) == 1


async def test_a_new_push_is_followed(rig):
    rig.session.routes.update(routes(runs="running"))
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    assert rig.notifier.sent == []
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["pushed"])  # head moves to bbb222, whose checks are done
    await poll(rig)
    assert rig.notifier.sent == ["PR 42's checks passed."]
    assert any(c.url.endswith("/commits/bbb222/check-runs") for c in rig.session.calls)


async def test_more_than_one_page_of_runs_counts_as_not_yet(rig):
    many = {"total_count": 101, "check_runs": RUNS["passed"]["check_runs"]}
    rig.session.routes[f"{BASE}/commits/aaa111/check-runs"] = (200, many)
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    assert rig.notifier.sent == []


async def test_pr_closed_before_checks_finish_ends_the_watch(rig):
    rig.session.routes.update(routes(runs="running"))
    await say(rig, "tell me when PR 42's checks finish")
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["closed"])
    await poll(rig)
    assert rig.notifier.sent == ["PR 42 was closed before its checks finished."]


@pytest.mark.parametrize("answer", [(500, {}), (502, {}), (403, {}), aiohttp.ClientConnectionError("down"),
                                    TimeoutError(), (200, ValueError("not json"))])
async def test_poll_errors_do_not_crash_or_alert_and_polling_continues(rig, answer):
    await say(rig, "tell me when PR 42's checks finish")
    rig.session.routes[f"{BASE}/pulls/42"] = answer
    for _ in range(3):
        await poll(rig)
    assert rig.notifier.sent == []
    assert len(rig.wl.list()) == 1
    rig.session.routes.update(routes())  # GitHub is back
    await poll(rig)
    assert rig.notifier.sent == ["PR 42's checks passed."]


async def test_watch_gives_up_at_the_normal_timeout(rig):
    rig.session.routes.update(routes(runs="empty"))
    await say(rig, "tell me when PR 42's checks finish")
    rig.clock.now += rig.wl.timeout
    await rig.wl.tick()
    assert rig.notifier.sent == ["I stopped watching the PR 42 checks after 6 hours."]


# --- watching merges -------------------------------------------------------
async def test_merge_watcher_alerts_on_merged(rig):
    assert await say(rig, "tell me when PR 42 is merged") == "Okay, I'll tell you when PR 42 is merged."
    await poll(rig)
    assert rig.notifier.sent == []
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["merged"])
    await poll(rig)
    assert rig.notifier.sent == ["PR 42 has been merged."]
    assert rig.wl.list() == []


async def test_merge_watcher_closed_without_merging(rig):
    await say(rig, "tell me when PR 42 is merged")
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["closed"])
    await poll(rig)
    assert rig.notifier.sent == ["PR 42 was closed without merging."]


async def test_already_finished_prs_get_an_answer_and_no_watcher(rig):
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["merged"])
    assert await say(rig, "tell me when PR 42 is merged") == "PR 42 has already been merged."
    assert await say(rig, "tell me when PR 42's checks finish") == "PR 42 is already closed."
    rig.session.routes[f"{BASE}/pulls/42"] = (200, PULLS["closed"])
    assert await say(rig, "tell me when PR 42 is merged") == "PR 42 was closed without merging."
    assert rig.wl.list() == []


# --- unknown PR, no token, errors ------------------------------------------
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_unknown_or_inaccessible_pr_makes_no_watcher(rig, status):
    rig.session.routes[f"{BASE}/pulls/42"] = (status, {})
    assert await say(rig, "tell me when PR 42's checks finish") == "I can't see PR 42."
    assert rig.wl.list() == []


@pytest.mark.parametrize("answer", [(500, {}), aiohttp.ClientConnectionError("down")])
async def test_github_down_at_the_first_lookup(rig, answer):
    rig.session.routes[f"{BASE}/pulls/42"] = answer
    assert await say(rig, "tell me when PR 42 is merged") == "I can't reach GitHub right now."
    assert rig.wl.list() == []


async def test_no_token_says_so_and_makes_no_request(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("ARVEX_GITHUB_REPO", REPO)
    def no_session(*args, **kwargs):
        raise AssertionError("an HTTP session was made without a token")

    monkeypatch.setattr(aiohttp, "ClientSession", no_session)
    skill = GitHubSkill()
    assert skill.setup(SkillContext())
    assert skill.client is None
    for text in ("tell me when PR 42's checks finish", "tell me when PR 42 is merged", "any reviews on my PRs"):
        assert await skill.run(SkillContext(), skill.match(text)) == "I haven't been given access to GitHub."


async def test_token_without_a_valid_repo_makes_no_request(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    monkeypatch.setenv("ARVEX_GITHUB_REPO", "not a repo")
    skill = GitHubSkill()
    assert skill.setup(SkillContext())
    assert skill.client is None
    assert "repository" in await skill.run(SkillContext(), ("checks", 42))


async def test_no_alert_channel_means_no_watching(rig):
    session = FakeSession(routes())
    skill = GitHubSkill()
    skill.setup(SkillContext())
    skill.client = GitHubClient(TOKEN, REPO, session_factory=lambda: session)
    ctx = SkillContext(assistant=SimpleNamespace(skills=[WatchSkill()]), notifier=None)
    assert "can't watch" in await skill.run(ctx, ("merged", 42))
    assert session.calls == []


async def test_watcher_cap(rig):
    rig.wl.max_watchers = 1
    await say(rig, "tell me when PR 42 is merged")
    assert await say(rig, "tell me when PR 42's checks finish") == "I'm already watching one things. Stop one first."


# --- listing and stopping --------------------------------------------------
async def test_pr_watchers_are_listed_and_stopped_through_the_watch_skill(rig):
    watch = rig.ctx.assistant.skills[0]
    await say(rig, "tell me when PR 42's checks finish")
    assert "PR 42 checks" in await watch.run(rig.ctx, watch.match("what are you watching"))
    assert await watch.run(rig.ctx, watch.match("stop watching PR 42 checks")) == "Stopped watching the PR 42 checks."
    assert rig.wl.list() == []


async def test_stop_watching_a_pr_cancels_only_that_prs_watchers(rig):
    rig.session.routes.update({f"{BASE}/pulls/45": (200, {**PULLS["open"], "number": 45})})
    await say(rig, "tell me when PR 42's checks finish")
    await say(rig, "tell me when PR 42 is merged")
    await say(rig, "tell me when PR 45 is merged")
    assert await say(rig, "stop watching PR 42") == "Stopped watching PR 42."
    assert [w.label for w in rig.wl.list()] == ["PR 45 merge"]
    assert await say(rig, "stop watching PR 42") == "I'm not watching PR 42."


# --- reviews ---------------------------------------------------------------
def review_routes(numbers=(42, 45, 46)):
    out = {"https://api.github.com/search/issues":(200, {"items": [{"number": n} for n in numbers]})}
    for n in numbers:
        out[f"{BASE}/pulls/{n}/reviews"] = (200, REVIEWS.get(str(n), []))
    return out


async def test_review_summary_uses_each_reviewers_latest_state(rig):
    rig.session.routes.update(review_routes())
    assert await say(rig, "any reviews on my PRs") == (
        "PR 42 was approved. PR 45 has changes requested. PR 46 has new comments.")
    search = rig.session.calls[0]
    assert search.params["q"] == f"is:pr is:open author:@me repo:{REPO}"


async def test_review_summary_speaks_five_then_the_rest(rig):
    numbers = list(range(100, 107))
    out = review_routes(numbers)
    for n in numbers:
        out[f"{BASE}/pulls/{n}/reviews"] = (200, REVIEWS["42"])
    rig.session.routes.update(out)
    text = await say(rig, "any reviews on my PRs")
    assert text.count("was approved") == 5
    assert text.endswith("And two more.".replace("two", "2"))


async def test_review_summary_with_nothing_new(rig):
    rig.session.routes.update(review_routes((50,)))
    rig.session.routes[f"{BASE}/pulls/50/reviews"] = (200, [])
    assert await say(rig, "any reviews on my PRs") == "No new reviews on your open pull requests."


async def test_review_summary_skips_a_pr_it_cannot_read(rig):
    rig.session.routes.update(review_routes())
    rig.session.routes[f"{BASE}/pulls/45/reviews"] = (500, {})
    assert await say(rig, "any reviews on my PRs") == "PR 42 was approved. PR 46 has new comments."


async def test_review_search_failure_is_spoken(rig):
    rig.session.routes["https://api.github.com/search/issues"] = (403, {})
    assert await say(rig, "any reviews on my PRs") == "I can't reach GitHub right now."


async def test_review_summary_function_raises_on_a_failed_search():
    client = GitHubClient(TOKEN, REPO, session_factory=lambda: FakeSession())
    with pytest.raises(GitHubError) as err:
        await review_summary(client)
    assert err.value.status == 404


# --- the client: GET only, one host, no secrets ----------------------------
async def test_only_get_requests_to_api_github_com(rig):
    rig.session.routes.update(review_routes())
    rig.session.routes.update(routes())
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    await say(rig, "any reviews on my PRs")
    assert rig.session.calls
    assert not [a for a in dir(rig.session) if a in ("post", "put", "patch", "delete")]
    for call in rig.session.calls:
        assert call.method == "GET"
        assert call.url.startswith("https://api.github.com/")
        assert call.allow_redirects is False
        assert call.timeout.total <= 4.0
        assert call.headers["Authorization"] == f"Bearer {TOKEN}"


async def test_a_redirect_is_an_error_and_never_followed():
    session = FakeSession({"https://api.github.com/x": (302, {})})
    client = GitHubClient(TOKEN, REPO, session_factory=lambda: session)
    with pytest.raises(GitHubError) as err:
        await client.get("/x")
    assert err.value.status == 302
    assert len(session.calls) == 1


async def test_a_path_must_stay_on_the_api_host():
    client = GitHubClient(TOKEN, REPO, session_factory=lambda: FakeSession())
    with pytest.raises(ValueError):
        await client.get("https://evil.example/x")
    with pytest.raises(ValueError):
        await client.get("@evil.example/x")


async def test_the_session_is_made_only_when_needed_and_closed():
    made = []

    def factory():
        made.append(1)
        return FakeSession({"https://api.github.com/x": (200, {"ok": True})})

    client = GitHubClient(TOKEN, REPO, session_factory=factory)
    await client.close()
    assert made == []
    assert await client.get("/x") == {"ok": True}
    assert await client.get("/x") == {"ok": True}
    assert made == [1]
    session = client._session
    await client.close()
    assert session.closed


def test_repr_hides_the_token():
    assert TOKEN not in repr(GitHubClient(TOKEN, REPO))


async def test_the_token_never_appears_in_logs_or_spoken_text(rig, caplog):
    caplog.set_level(logging.DEBUG)
    spoken = []
    for answer in (routes(), {f"{BASE}/pulls/42": (500, {"message": TOKEN})},
                   {f"{BASE}/pulls/42": aiohttp.ClientConnectionError(TOKEN)}):
        rig.session.routes.update(answer)
        spoken.append(await say(rig, "tell me when PR 42's checks finish"))
        await poll(rig)
    rig.session.routes.update(review_routes())
    spoken.append(await say(rig, "any reviews on my PRs"))
    rig.session.routes.update({f"{BASE}/pulls/42": (404, {})})
    spoken.append(await say(rig, "tell me when PR 42 is merged"))
    await poll(rig)
    texts = spoken + rig.notifier.sent + [r.getMessage() for r in caplog.records]
    assert caplog.records
    assert not [t for t in texts if TOKEN in t]
    assert not [r for r in caplog.records if r.exc_info and TOKEN in str(r.exc_info[1])]


async def test_pr_titles_are_never_spoken(rig):
    await say(rig, "tell me when PR 42's checks finish")
    await poll(rig)
    assert not [t for t in rig.notifier.sent if "SHOULD-NOT-BE-SPOKEN" in t]
