import asyncio
import json
import logging
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import pytest

from arvex import commands
from arvex.notify import Notifier, Urgency
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.office_status import OfficeStatusSkill
from arvex.skills.office_updates import (
    MAX_BACKOFF,
    POLL_SECONDS,
    OfficeEvent,
    OfficeUpdatesSkill,
    collect,
    fresh_state,
    line,
    summary,
)
from arvex.watch.github import GitHubClient

GH = json.loads((Path(__file__).parent / "fixtures" / "github" / "office_updates.json").read_text())
TOKEN = "ghp_SENTINEL_TOKEN_123"
REPO = "dilshan/arvex"
NOW = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
NO_ACCESS = "I haven't been given access to GitHub."
ON = "Right. I'll keep you posted on the office from now on."
NEEDS_ME = "Understood. Only red checks on main and tickets waiting on you."
SUMMARY = ("Five office updates: red checks on main, one ticket needs you, one PR sent back, one merge, "
           "and one release.")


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
    """Answers GETs by the end of the URL: `routes` maps a part name to (status, body) or an exception."""

    PATHS = {"pulls": "/pulls", "checks": "/check-runs", "waiting": "/search/issues", "release": "/releases/latest"}

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.closed = False

    def get(self, url, params=None, headers=None, allow_redirects=True, timeout=None):
        self.calls.append(SimpleNamespace(url=url, params=params, headers=headers,
                                          allow_redirects=allow_redirects))
        part = next(p for p, end in self.PATHS.items() if url.endswith(end))
        answer = self.routes[part]
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(*answer)

    async def close(self):
        self.closed = True

    def parts(self):
        return sorted(next(p for p, end in self.PATHS.items() if c.url.endswith(end)) for c in self.calls)


class FakeNotifier:
    def __init__(self):
        self.sent = []

    async def notify(self, text, urgency=Urgency.NORMAL):
        self.sent.append((text, urgency))


class Wall:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def before():
    return {"pulls": (200, GH["pulls_before"]), "checks": (200, GH["checks_green"]),
            "waiting": (200, GH["waiting_before"]), "release": (200, GH["release_before"])}


def after():
    return {"pulls": (200, GH["pulls_after"]), "checks": (200, GH["checks_red"]),
            "waiting": (200, GH["waiting_after"]), "release": (200, GH["release_after"])}


@pytest.fixture
def make(monkeypatch, tmp_path):
    skills = []
    wall = Wall()

    def build(routes=None, token=TOKEN, repo=REPO, notifier=None, path=tmp_path / "office_updates.json"):
        monkeypatch.setenv("GITHUB_TOKEN", token)
        monkeypatch.setenv("ARVEX_GITHUB_REPO", repo)
        session = FakeSession(routes if routes is not None else before())
        skill = OfficeUpdatesSkill(state_path=path, now=wall)
        notifier = notifier if notifier is not None else FakeNotifier()
        assert skill.setup(SkillContext(notifier=notifier))
        if skill.client is not None:
            skill.client = GitHubClient(TOKEN, REPO, session_factory=lambda: session, timeout=skill.client.timeout)
        skills.append(skill)
        return SimpleNamespace(skill=skill, session=session, notifier=notifier, wall=wall, path=path)

    yield build
    for skill in skills:
        skill.state["mode"] = "off"
        if skill._task is not None:
            skill._task.cancel()


async def say(rig, text):
    request = rig.skill.match(text)
    assert request is not None, text
    return await rig.skill.run(SkillContext(), request)


async def turned_on(rig, text="keep me posted on the office"):
    """On, then the first (seeding) poll. The poller task is stopped so the test drives tick() itself."""
    reply = await say(rig, text)
    if rig.skill._task is not None:
        rig.skill._task.cancel()
        rig.skill._task = None
    assert await rig.skill.tick() == []
    rig.session.calls.clear()
    return reply


def texts(rig):
    return [t for t, _ in rig.notifier.sent]


# --- phrases ---------------------------------------------------------------
@pytest.mark.parametrize("text, kind", [
    ("ARVEX, keep me posted on the office.", "all"),
    ("Keep me updated on the office", "all"),
    ("turn on office updates", "all"),
    ("Please start the office updates", "all"),
    ("office updates on", "all"),
    ("Only tell me what needs me.", "needs_me"),
    ("just tell me what needs me", "needs_me"),
    ("office updates only for what needs me", "needs_me"),
    ("only office updates that need me", "needs_me"),
    ("Stop the office updates.", "off"),
    ("stop office updates", "off"),
    ("turn off office updates", "off"),
    ("no more office updates", "off"),
    ("mute the office updates", "off"),
    ("office updates off", "off"),
    ("Are office updates on?", "status"),
    ("are the office updates on", "status"),
    ("are you keeping me posted on the office", "status"),
])
def test_matches_the_four_commands(text, kind):
    assert OfficeUpdatesSkill().match(text) == kind
    assert OfficeStatusSkill().match(text) is None


@pytest.mark.parametrize("text", [
    "what needs me", "anything waiting on me", "is there anything that needs me", "give me an office update",
    "office update", "office status", "how's the office", "what got merged today",
])
def test_office_status_questions_stay_with_office_status(text):
    assert OfficeUpdatesSkill().match(text) is None
    assert OfficeStatusSkill().match(text) is not None


@pytest.mark.parametrize("text", [
    "stop the alert", "stop", "what are office updates", "should I turn on office updates",
    "keep me posted on PR 1040", "keep me posted on the office every single morning before work please thanks",
])
def test_leaves_other_things_alone(text):
    assert OfficeUpdatesSkill().match(text) is None


def test_found_by_discovery():
    assert OfficeUpdatesSkill in discover()


@pytest.mark.parametrize("text", [
    "keep me posted on the office", "only tell me what needs me", "stop the office updates",
    "turn off office updates", "mute the office updates", "office updates off", "are office updates on",
])
def test_no_built_in_command_or_other_skill_takes_the_phrases(monkeypatch, text):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    # jobs_command reads any "stop <x>" as a job, but Assistant._reply asks the skills before it
    parsers = [f for name, f in vars(commands).items()
               if name.endswith("_command") and callable(f) and name != "jobs_command"]
    assert parsers and all(not f(text) for f in parsers)
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_updates"


# --- commands and saved mode -------------------------------------------------
async def test_off_by_default_and_polls_nothing(make):
    rig = make()
    assert rig.skill.mode == "off" and rig.skill._task is None
    assert await rig.skill.tick() == []
    assert rig.session.calls == [] and rig.notifier.sent == []
    assert await say(rig, "are office updates on?") == "Office updates are off."


async def test_no_token_says_so_and_stays_off(make):
    rig = make(token="")
    assert await say(rig, "keep me posted on the office") == NO_ACCESS
    assert await say(rig, "only tell me what needs me") == NO_ACCESS
    assert rig.skill.mode == "off" and not rig.path.exists()


async def test_saved_on_but_token_gone_says_so_instead_of_already_on(make, caplog):
    await say(make(), "keep me posted on the office")
    with caplog.at_level(logging.WARNING):
        rig = make(token="")
    assert rig.skill._task is None and "nothing is checked" in caplog.text
    assert await say(rig, "keep me posted on the office") == NO_ACCESS
    assert await say(rig, "stop the office updates") == "Office updates off."


async def test_bad_repo_says_so_and_stays_off(make):
    rig = make(repo="not a repo")
    assert await say(rig, "keep me posted on the office") == "I don't know which GitHub repository to look at."
    assert rig.skill.mode == "off"


async def test_commands_reply_and_the_mode_survives_a_restart(make):
    rig = make()
    rig.skill._ctx = SkillContext()  # no notifier yet: the poller waits, so any call would be the reply's
    assert await say(rig, "keep me posted on the office") == ON
    assert await say(rig, "keep me posted on the office") == "Already keeping you posted."
    assert await say(rig, "are office updates on") == "Office updates are on, for everything."
    assert await say(rig, "only tell me what needs me") == NEEDS_ME
    assert await say(rig, "only tell me what needs me") == "Already on, just what needs you."
    assert rig.session.calls == []  # replies use no network
    again = make()
    assert again.skill.mode == "needs_me"
    assert await say(again, "are office updates on") == "Office updates are on, for things that need you."
    assert await say(again, "stop the office updates") == "Office updates off."
    assert await say(again, "stop the office updates") == "Office updates are already off."
    assert make().skill.mode == "off"


async def test_turning_on_starts_the_poller_and_off_stops_it(make):
    rig = make()
    await say(rig, "keep me posted on the office")
    task = rig.skill._task
    assert task is not None and not task.done()
    await say(rig, "stop the office updates")
    await asyncio.wait({task}, timeout=1.0)
    assert rig.skill._task is None and task.done()


async def test_a_restart_with_updates_on_starts_polling(make):
    await say(make(), "keep me posted on the office")
    rig = make()
    assert rig.skill._task is not None
    await rig.skill.close()
    assert rig.skill._task is None


async def test_the_poll_loop_survives_a_failing_poll(make, monkeypatch, caplog):
    rig = make()
    sleeps = []

    async def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            rig.skill.state["mode"] = "off"

    async def boom():
        raise RuntimeError("bad poll")

    rig.skill.state["mode"] = "all"
    rig.skill._sleep = sleep
    monkeypatch.setattr(rig.skill, "tick", boom)
    with caplog.at_level(logging.WARNING):
        await rig.skill._poll_loop()
    assert sleeps == [POLL_SECONDS, POLL_SECONDS]
    assert "poll failed (RuntimeError)" in caplog.text


# --- seeding, events and dedupe ---------------------------------------------
async def test_first_poll_seeds_quietly_and_reads_all_four(make):
    rig = make()
    await say(rig, "keep me posted on the office")
    rig.skill._task.cancel()
    assert await rig.skill.tick() == []
    assert rig.session.parts() == ["checks", "pulls", "release", "waiting"]
    assert all(not c.allow_redirects and c.headers["Authorization"] == f"Bearer {TOKEN}" for c in rig.session.calls)
    assert rig.notifier.sent == []
    assert rig.skill.state["seeded"] == ["checks", "pulls", "release", "waiting"]
    assert rig.skill.state["waiting"] == [950] and rig.skill.state["release"] == 123456
    assert rig.skill.state["verdicts"] == {"1042": "approved"}


@pytest.mark.parametrize("part, expected", [
    ("pulls", ["PR 1040 merged: Captions fade.", "PR 1041 sent back for changes: timer sounds."]),
    ("checks", ["Checks went red on main."]),
    ("waiting", ["Ticket 961 needs you: captions fade."]),
    ("release", ["Release 0.4.3 is out."]),
])
async def test_each_event_gives_one_short_line(make, part, expected):
    rig = make()
    await turned_on(rig)
    rig.session.routes[part] = after()[part]
    assert await rig.skill.tick() == expected
    assert rig.notifier.sent == [(t, Urgency.NORMAL) for t in expected]  # normal: quiet hours hold red main too
    assert "SECRET" not in " ".join(expected) and "ignore" not in " ".join(expected)
    assert await rig.skill.tick() == []  # told once


async def test_approval_line(make):
    rig = make()
    await turned_on(rig)
    pulls = json.loads(json.dumps(GH["pulls_before"]))
    pulls[1]["labels"] = [{"name": "ready-to-merge"}]
    rig.session.routes["pulls"] = (200, pulls)
    assert await rig.skill.tick() == ["PR 1041 approved: timer sounds."]


async def test_a_new_verdict_after_another_review_round_is_told_again(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes["pulls"] = (200, GH["pulls_after"])
    await rig.skill.tick()
    back_in_review = json.loads(json.dumps(GH["pulls_after"]))
    back_in_review[1]["labels"] = [{"name": "in-review"}]
    rig.session.routes["pulls"] = (200, back_in_review)
    assert await rig.skill.tick() == []
    rig.session.routes["pulls"] = (200, GH["pulls_after"])
    assert await rig.skill.tick() == ["PR 1041 sent back for changes: timer sounds."]


async def test_approved_and_merged_in_one_poll_says_merged_only(make):
    rig = make()
    await turned_on(rig)
    merged = json.loads(json.dumps(GH["pulls_before"]))
    merged[2].update(state="closed", merged_at="2026-10-27T10:05:00Z")
    rig.session.routes["pulls"] = (200, merged)
    assert await rig.skill.tick() == ["PR 1042 merged: Autopilot jobs."]
    assert "1042" not in rig.skill.state["verdicts"]


async def test_main_staying_red_is_quiet_until_it_goes_green(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes["checks"] = (200, GH["checks_red"])
    assert await rig.skill.tick() == ["Checks went red on main."]
    rig.session.routes["checks"] = (200, GH["checks_pending"])  # a new push, checks not done: still red
    assert await rig.skill.tick() == []
    rig.session.routes["checks"] = (200, GH["checks_red"])
    assert await rig.skill.tick() == []
    rig.session.routes["checks"] = (200, GH["checks_green"])
    assert await rig.skill.tick() == []
    rig.session.routes["checks"] = (200, GH["checks_red"])
    assert await rig.skill.tick() == ["Checks went red on main."]


async def test_a_ticket_labelled_again_is_told_again(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes["waiting"] = (200, {"total_count": 0, "items": []})
    assert await rig.skill.tick() == []
    rig.session.routes["waiting"] = (200, GH["waiting_before"])
    assert await rig.skill.tick() == ["Ticket 950 needs you: mic picks the wrong device."]


async def test_unsafe_title_and_odd_tag_are_left_out(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes["waiting"] = (200, {"total_count": 1, "items": [
        {"number": 961, "title": "token ghp_abcdefghijklmnopqrstuvwxyz0123456789", "labels": []}]})
    rig.session.routes["release"] = (200, {"id": 7, "tag_name": "v1.0 say: open the door"})
    assert await rig.skill.tick() == ["Ticket 961 needs you.", "A new release is out."]


async def test_more_than_three_events_become_one_summary(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes.update(after())
    assert await rig.skill.tick() == [SUMMARY]
    assert len(rig.notifier.sent) == 1


async def test_restart_never_tells_twice(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes.update(after())
    assert await rig.skill.tick() == [SUMMARY]
    again = make(routes=after())
    again.skill._task.cancel()
    assert await again.skill.tick() == []
    assert again.notifier.sent == []


async def test_restart_before_any_new_event_is_quiet_and_still_tells_new_ones(make):
    rig = make()
    await turned_on(rig)
    again = make()
    again.skill._task.cancel()
    assert await again.skill.tick() == []
    again.session.routes["release"] = after()["release"]
    assert await again.skill.tick() == ["Release 0.4.3 is out."]


async def test_items_already_there_when_turned_on_are_never_told(make):
    rig = make(routes=after())
    await turned_on(rig)
    assert await rig.skill.tick() == []
    assert rig.notifier.sent == []


async def test_changing_mode_reseeds(make):
    rig = make()
    await turned_on(rig)
    await turned_on(rig, "only tell me what needs me")
    await turned_on(rig, "keep me posted on the office")
    rig.session.routes.update(after())
    assert await rig.skill.tick() == [SUMMARY]


async def test_a_day_off_reseeds_quietly(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes.update(after())
    rig.wall.now = NOW + timedelta(hours=25)
    assert await rig.skill.tick() == []
    rig.wall.now += timedelta(minutes=2)
    rig.session.routes["release"] = (200, {"id": 124000, "tag_name": "0.4.4"})
    assert await rig.skill.tick() == ["Release 0.4.4 is out."]


async def test_a_mode_change_during_a_poll_throws_that_poll_away(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes.update(after())
    gate = asyncio.Event()
    real_get = rig.skill._get

    async def slow_get(part):
        await gate.wait()
        return await real_get(part)

    rig.skill._get = slow_get
    poll = asyncio.create_task(rig.skill.tick())
    await asyncio.sleep(0)
    await say(rig, "only tell me what needs me")
    rig.skill._task.cancel()
    gate.set()
    assert await poll == []
    assert rig.notifier.sent == [] and rig.skill.state["seeded"] == []


# --- needs-me mode -----------------------------------------------------------
async def test_needs_me_reads_and_tells_only_what_needs_him(make):
    rig = make()
    assert await turned_on(rig, "only tell me what needs me") == NEEDS_ME
    rig.session.routes.update(after())
    assert await rig.skill.tick() == ["Checks went red on main.", "Ticket 961 needs you: captions fade."]
    assert rig.session.parts() == ["checks", "waiting"]


async def test_needs_me_summary(make):
    rig = make()
    await turned_on(rig, "only tell me what needs me")
    rig.session.routes["checks"] = (200, GH["checks_red"])
    rig.session.routes["waiting"] = (200, {"total_count": 4, "items": [
        {"number": n, "title": "x", "labels": []} for n in (950, 970, 971, 972)]})
    assert await rig.skill.tick() == ["Four things need you: red checks on main, and three tickets."]


# --- the notifier's policy: quiet hours and away -----------------------------
class FakeChannel:
    def __init__(self, name):
        self.name, self.configured, self.sent = name, True, []

    async def send(self, text, urgency):
        self.sent.append(text)
        return True


def real_notifier(at_pc, hour):
    channels = {n: FakeChannel(n) for n in ("spoken", "desktop", "toast", "telegram", "ntfy")}
    notifier = Notifier(list(channels.values()), (time(22), time(7)), lambda: 10.0 if at_pc else 9999.0,
                        wall_clock=lambda: datetime(2026, 10, 27, hour, 30))
    return notifier, channels


async def test_quiet_hours_hold_the_update_and_nothing_is_spoken(make):
    notifier, channels = real_notifier(at_pc=True, hour=23)
    rig = make(notifier=notifier)
    await turned_on(rig)
    rig.session.routes["release"] = after()["release"]
    rig.session.routes["checks"] = after()["checks"]
    assert await rig.skill.tick() == ["Checks went red on main.", "Release 0.4.3 is out."]
    assert all(c.sent == [] for c in channels.values())
    assert list(notifier.held) == ["Checks went red on main.", "Release 0.4.3 is out."]


async def test_away_sends_the_same_line_to_telegram(make):
    notifier, channels = real_notifier(at_pc=False, hour=12)
    rig = make(notifier=notifier)
    await turned_on(rig)
    rig.session.routes["pulls"] = after()["pulls"]
    await rig.skill.tick()
    assert channels["telegram"].sent == ["PR 1040 merged: Captions fade.",
                                         "PR 1041 sent back for changes: timer sounds."]
    assert channels["spoken"].sent == [] and channels["ntfy"].sent == []


async def test_at_the_pc_it_is_spoken(make):
    notifier, channels = real_notifier(at_pc=True, hour=12)
    rig = make(notifier=notifier)
    await turned_on(rig)
    rig.session.routes["release"] = after()["release"]
    await rig.skill.tick()
    assert channels["spoken"].sent == ["Release 0.4.3 is out."] and channels["telegram"].sent == []


async def test_waits_for_the_notifier_before_polling(make):
    rig = make()
    await say(rig, "keep me posted on the office")
    rig.skill._task.cancel()
    rig.skill._ctx = SkillContext()
    assert await rig.skill.tick() == []
    assert rig.session.calls == []


# --- GitHub errors -----------------------------------------------------------
@pytest.mark.parametrize("error, interval", [
    ((401, {}), MAX_BACKOFF),
    ((403, {}), MAX_BACKOFF),
    ((429, {}), MAX_BACKOFF),
    ((502, {}), POLL_SECONDS * 4),  # doubled once per failing poll
    (aiohttp.ClientConnectionError(), POLL_SECONDS * 4),
    (asyncio.TimeoutError(), POLL_SECONDS * 4),
])
async def test_github_down_backs_off_quietly_and_logs_once(make, caplog, error, interval):
    rig = make()
    await turned_on(rig)
    saved = dict(rig.skill.state)
    rig.session.routes = {part: error for part in rig.session.routes}
    with caplog.at_level(logging.DEBUG):
        assert await rig.skill.tick() == []
        assert await rig.skill.tick() == []
    assert rig.notifier.sent == []
    assert rig.skill.interval == interval
    assert rig.skill.state == saved
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 4  # one per call, on the first failing poll only
    assert TOKEN not in caplog.text
    rig.session.routes = before()
    assert await rig.skill.tick() == []
    assert rig.skill.interval == POLL_SECONDS


async def test_back_off_stops_at_thirty_minutes(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes = {part: (500, {}) for part in rig.session.routes}
    for _ in range(10):
        await rig.skill.tick()
    assert rig.skill.interval == MAX_BACKOFF


async def test_one_unreadable_call_keeps_the_rest_working(make, caplog):
    rig = make()
    await turned_on(rig)
    routes = after()
    routes["release"] = (403, {})
    rig.session.routes = routes
    with caplog.at_level(logging.WARNING):
        lines = await rig.skill.tick()
    assert lines == [SUMMARY.replace("Five", "Four").replace(", and one release", "").replace(
        "one PR sent back, one merge", "one PR sent back, and one merge")]
    assert rig.skill.interval == POLL_SECONDS
    assert rig.skill.state["release"] == 123456  # unchanged: the next good answer still tells it
    assert "release (status 403)" in caplog.text
    rig.session.routes["release"] = after()["release"]
    assert await rig.skill.tick() == ["Release 0.4.3 is out."]


async def test_no_release_yet_is_not_an_error(make, caplog):
    routes = before()
    routes["release"] = (404, {})
    rig = make(routes=routes)
    with caplog.at_level(logging.WARNING):
        await turned_on(rig)
    assert caplog.records == []
    rig.session.routes["release"] = after()["release"]
    assert await rig.skill.tick() == ["Release 0.4.3 is out."]


async def test_a_notifier_that_fails_never_breaks_the_poll(make):
    class Broken:
        async def notify(self, text, urgency=Urgency.NORMAL):
            raise RuntimeError("down")

    rig = make(notifier=Broken())
    await turned_on(rig)
    rig.session.routes["release"] = after()["release"]
    assert await rig.skill.tick() == ["Release 0.4.3 is out."]
    assert await rig.skill.tick() == []


# --- the saved file ----------------------------------------------------------
async def test_the_saved_file_holds_no_github_text(make):
    rig = make()
    await turned_on(rig)
    rig.session.routes.update(after())
    await rig.skill.tick()
    text = rig.path.read_text(encoding="utf-8")
    for word in ("fade", "timer", "mic", "SECRET", "v0.4", "lint", TOKEN):
        assert word not in text
    saved = json.loads(text)
    assert saved["mode"] == "all" and saved["waiting"] == [950, 961] and saved["main_red"] is True


@pytest.mark.parametrize("content", [
    "not json", "[]", '{"v": 2}', json.dumps({**fresh_state("all"), "waiting": ["950"]}),
    json.dumps({**fresh_state("all"), "mode": "loud"}),
    json.dumps({**fresh_state("all"), "verdicts": {"x": "approved"}}),
    json.dumps({**fresh_state("all"), "waiting": list(range(1, 200))}),
    json.dumps({**fresh_state("all"), "last_ok": "yesterday"}),
    json.dumps({**fresh_state("all"), "release": True}),
    json.dumps({k: v for k, v in fresh_state("all").items() if k != "main_red"}),
])
async def test_a_broken_saved_file_means_off_and_one_log_line(make, caplog, tmp_path, content):
    path = tmp_path / "office_updates.json"
    path.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        rig = make(path=path)
    assert rig.skill.mode == "off" and rig.skill._task is None
    assert len(caplog.records) == 1


async def test_a_save_that_fails_keeps_working(make, tmp_path, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rig = make(path=blocker / "office_updates.json")
    with caplog.at_level(logging.WARNING):
        assert await say(rig, "keep me posted on the office") == ON
    assert rig.skill.mode == "all"
    assert "Couldn't save the office updates" in caplog.text


def test_the_state_lives_next_to_the_database(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    skill = OfficeUpdatesSkill()
    skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "data" / "arvex.db")))
    assert skill.state_path == tmp_path / "data" / "office_updates.json"


# --- the pure parts ----------------------------------------------------------
def test_collect_leaves_the_old_state_alone():
    state = fresh_state("all")
    events, new = collect({"release": {"id": 5, "tag_name": "v1.2.3"}}, state, "all", NOW)
    assert events == [] and state == fresh_state("all") and new["release"] == 5
    events, _ = collect({"release": {"id": 6, "tag_name": "v1.2.4"}}, new, "all", NOW)
    assert events == [OfficeEvent("release", tag="1.2.4")]


def test_collect_caps_the_lists():
    state = {**fresh_state("all"), "seeded": ["waiting", "pulls"]}
    items = [{"number": n, "title": "t"} for n in range(1, 300)]
    pulls = [{"number": n, "state": "open", "labels": [{"name": "ready-to-merge"}]} for n in range(1, 300)]
    _, new = collect({"waiting": {"items": items}, "pulls": pulls}, state, "all", NOW)
    assert len(new["waiting"]) == 100 and len(new["verdicts"]) == 100


def test_lines_without_titles():
    assert line(OfficeEvent("merged", 1040)) == "PR 1040 merged."
    assert line(OfficeEvent("approved", 1040)) == "PR 1040 approved."
    assert line(OfficeEvent("changes", 1040)) == "PR 1040 sent back for changes."
    assert line(OfficeEvent("waiting", 950)) == "Ticket 950 needs you."


def test_summary_counts_and_order():
    events = [OfficeEvent("merged", n) for n in (1, 2, 3)] + [
        OfficeEvent("waiting", 9, needs_me=True), OfficeEvent("release"), OfficeEvent("approved", 4),
        OfficeEvent("approved", 5), OfficeEvent("changes", 6), OfficeEvent("changes", 7)]
    assert summary(events) == ("Nine office updates: one ticket needs you, two PRs sent back, two approvals, "
                               "three merges, and one release.")
