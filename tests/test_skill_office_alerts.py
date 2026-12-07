"""Office alerts (#1022): the skill, with a fake Gitea and a fake clock. No network."""

import asyncio
import json
import logging
from datetime import datetime, time, timedelta, timezone

import pytest

from arvex import commands
from arvex.notify import Notifier, Urgency
from arvex.skills import SkillContext, discover, find_skill, load_skills, office_alerts
from arvex.skills.office_alerts import (
    MAX_BACKOFF,
    POLL_SECONDS,
    OfficeAlertsSkill,
    fresh_state,
)
from arvex.skills.office_status import OfficeStatusSkill
from arvex.skills.office_updates import OfficeUpdatesSkill
from arvex.watch.gitea import GiteaError
from arvex.watch.office_requests import remember

NOW = datetime(2026, 10, 29, 10, 0, tzinfo=timezone.utc)
TOKEN = "gitea_SENTINEL_TOKEN_123"
STUCK = "The office is stuck: nothing merged for 50 minutes."
CLASHES = 6  # more than five clashing PRs is a problem
CLASH = "Six PRs clash with main."
OFFLINE = "A test runner is offline."
URGENT_ON = "Understood. Only if the office stops or a runner goes offline."
NOT_SET_UP = "I can't reach the office yet. Put a Gitea token in ARVEX_GITEA_TOKEN in the .env file."


class Wall:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitea:
    """The office as Gitea shows it; flip the fields to make checks trip or clear."""

    def __init__(self, wall):
        self.wall = wall
        self.last_merge = NOW - timedelta(minutes=10)
        self.jobs_queued = True
        self.clashing = 0
        self.offline = 0
        self.down: BaseException | None = None
        self.merged_prs = []  # more merged PRs, newest first, with a title and body (#1060)
        self.calls = []
        self.closed = False

    def merge(self, number, title="", body="", minutes_ago=1):
        when = self.wall.now - timedelta(minutes=minutes_ago)
        self.merged_prs.insert(0, {"number": number, "title": title, "body": body, "merged_at": iso(when)})
        self.last_merge = max(self.last_merge, when)

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path))
        if self.down is not None:
            raise self.down
        now = self.wall.now
        if path == "/pulls" and params["state"] == "closed":
            return [*self.merged_prs,
                    {"number": 1, "title": "Acme pays 500 euro", "merged_at": iso(self.last_merge)},
                    {"number": 2, "merged_at": iso(self.last_merge - timedelta(minutes=30))}]
        if path == "/pulls":
            return [{"number": 10 + i, "title": "client Acme", "mergeable": False, "updated_at": iso(now),
                     "labels": []} for i in range(self.clashing)]
        if path == "/actions/tasks":
            return {"workflow_runs": [{"status": "running", "created_at": iso(now - timedelta(minutes=5))}]}
        if path == "/actions/jobs":
            queued = [{"status": "queued", "created_at": iso(now - timedelta(minutes=2))}] if self.jobs_queued else []
            return {"jobs": queued, "total_count": len(queued)}
        if path == "/actions/runners":
            return {"runners": [{"id": 98 + i, "name": name, "status": "offline" if i < self.offline else "idle"}
                                for i, name in enumerate(("DILSHAN-2", "PRIVATE"))]}
        raise AssertionError(path)

    async def close(self):
        self.closed = True


class FakeNotifier:
    def __init__(self, quiet=False):
        self.sent = []
        self.quiet = quiet

    def quiet_now(self):
        return self.quiet

    async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
        self.sent.append((text, urgency, budget))


@pytest.fixture
def make(monkeypatch, tmp_path):
    skills = []
    wall = Wall()

    def build(token=TOKEN, notifier=None, path=tmp_path / "office_alerts.json", url=None,
              requests=tmp_path / "office_requests.json"):
        monkeypatch.setenv("ARVEX_GITEA_TOKEN", token)
        if url is not None:
            monkeypatch.setenv("ARVEX_GITEA_URL", url)
        skill = OfficeAlertsSkill(state_path=path, now=wall, requests_path=requests)
        notifier = notifier if notifier is not None else FakeNotifier()
        assert skill.setup(SkillContext(notifier=notifier))
        gitea = FakeGitea(wall)
        if skill.gitea is not None:
            skill.gitea = gitea
        if skill._task is not None:  # tests drive tick() themselves
            skill._task.cancel()
            skill._task = None
        skills.append(skill)
        return skill, gitea, notifier

    build.wall = wall
    yield build
    for skill in skills:
        skill.state["mode"] = "off"
        if skill._task is not None:
            skill._task.cancel()


def stuck(gitea):
    gitea.last_merge = gitea.wall.now - timedelta(minutes=50)


async def say(skill, text):
    request = skill.match(text)
    assert request is not None, text
    reply = await skill.run(SkillContext(), request)
    if skill._task is not None:
        skill._task.cancel()
        skill._task = None
    return reply


# --- phrases ---------------------------------------------------------------
@pytest.mark.parametrize("text, kind", [
    ("Turn on office alerts.", "all"), ("turn on the office alerts", "all"), ("turn the office alerts back on", "all"),
    ("turn office alerts on", "all"), ("switch on office alerts", "all"), ("start the office alerts", "all"),
    ("office alerts on", "all"),
    ("Only urgent office alerts.", "urgent"), ("just urgent office alerts", "urgent"),
    ("office alerts only urgent", "urgent"), ("office alerts urgent only", "urgent"),
    ("urgent office alerts only", "urgent"),
    ("Stop office alerts", "off"), ("stop the office alerts", "off"), ("turn off the office alerts", "off"),
    ("turn the office alerts off", "off"), ("no more office alerts", "off"), ("mute office alerts", "off"),
    ("office alerts off", "off"),
    ("Are office alerts on?", "status"), ("are the office alerts on", "status"),
    ("are office alerts turned on", "status"),
])
def test_matches_the_commands_and_nothing_else_takes_them(text, kind):
    assert OfficeAlertsSkill().match(text) == kind
    assert OfficeUpdatesSkill().match(text) is None
    assert OfficeStatusSkill().match(text) is None


@pytest.mark.parametrize("text", [
    "what are office alerts", "how do office alerts work", "should I turn off office alerts",
    "office alerts are annoying", "turn on office updates", "stop the alert", "I've seen it",
    "turn on pc health alerts", "what do you need", "stop telling me about the office",
])
def test_leaves_other_things_alone(text):
    assert OfficeAlertsSkill().match(text) is None


@pytest.mark.parametrize("text", [
    "keep me posted on the office", "turn on office updates", "stop the office updates", "are office updates on",
])
def test_office_updates_phrases_stay_with_office_updates(text):
    assert OfficeAlertsSkill().match(text) is None
    assert OfficeUpdatesSkill().match(text) is not None


@pytest.mark.parametrize("text", [
    "What do you need from me?", "what do you need me to do", "Is there anything you need from me?",
])
def test_what_do_you_need_from_me_is_anything_waiting_on_me(text):
    assert OfficeStatusSkill().match(text) == OfficeStatusSkill().match("anything waiting on me?")
    assert OfficeAlertsSkill().match(text) is None


@pytest.mark.parametrize("text", [
    "turn on office alerts", "only urgent office alerts", "stop office alerts", "are office alerts on",
    "what do you need from me", "what do you need me to do",
])
def test_no_built_in_command_or_other_skill_takes_the_phrases(monkeypatch, text):
    monkeypatch.delenv("ARVEX_GITEA_TOKEN", raising=False)
    parsers = [f for name, f in vars(commands).items()
               if name.endswith("_command") and callable(f) and name != "jobs_command"]
    assert parsers and all(not f(text) for f in parsers)
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None
    assert found[0].name == ("office_status" if "need" in text else "office_alerts")


def test_found_by_discovery():
    assert OfficeAlertsSkill in discover()


# --- commands and the saved mode ---------------------------------------------
async def test_on_by_default_and_the_mode_survives_a_restart(make):
    skill, gitea, _ = make()
    assert skill.mode == "all"
    assert await say(skill, "are office alerts on") == "Office alerts are on, for everything."
    assert await say(skill, "turn on office alerts") == "Office alerts are already on."
    assert await say(skill, "only urgent office alerts") == URGENT_ON
    assert await say(skill, "office alerts urgent only") == "Already on, urgent only."
    assert gitea.calls == []  # replies use no network
    again, _, _ = make()
    assert await say(again, "are office alerts on") == "Office alerts are on, urgent only."
    assert await say(again, "stop office alerts") == "Office alerts off."
    assert await say(again, "turn off office alerts") == "Office alerts are already off."
    later, _, _ = make()
    assert await say(later, "are office alerts on") == "Office alerts are off."
    assert await say(later, "turn on office alerts") == "Office alerts on. I'll tell you if the office gets stuck."


async def test_no_token_says_so_but_can_still_be_turned_off(make):
    skill, gitea, notifier = make(token="")
    assert skill.gitea is None
    assert await say(skill, "are office alerts on") == NOT_SET_UP  # on, but nothing is checked
    assert await say(skill, "only urgent office alerts") == NOT_SET_UP
    assert await skill.tick() is None
    assert await say(skill, "stop office alerts") == "Office alerts off."
    assert await say(skill, "are office alerts on") == "Office alerts are off."
    assert notifier.sent == []


async def test_an_unsafe_gitea_url_leaves_it_unset(make, caplog):
    with caplog.at_level(logging.WARNING):
        skill, _, _ = make(url="http://example.com")
    assert skill.gitea is None and "can't use Gitea" in caplog.text


async def test_off_polls_nothing(make):
    skill, gitea, notifier = make()
    stuck(gitea)
    await say(skill, "stop office alerts")
    assert await skill.tick() is None
    assert gitea.calls == [] and notifier.sent == []


async def test_turning_on_starts_the_poller_and_off_stops_it(make):
    skill, gitea, _ = make()
    await say(skill, "stop office alerts")
    await skill.run(SkillContext(), "all")
    task = skill._task
    assert task is not None and not task.done()
    await skill.run(SkillContext(), "off")
    await asyncio.sleep(0)
    assert task.cancelled() or task.done()


async def test_close_stops_the_poller_and_the_client(make):
    skill, gitea, _ = make()
    skill._ensure_poller()
    task = skill._task
    await skill.close()
    assert task.done() and gitea.closed


@pytest.mark.parametrize("saved", [
    "not json", json.dumps([1]), json.dumps({"v": 2}),
    json.dumps({**fresh_state("off"), "problems": {"merges_stopped": {"since": "x", "told": None}}}),
    json.dumps({**fresh_state("off"), "problems": {"made_up": {"since": "2026-10-29T10:00:00Z", "told": None}}}),
    json.dumps({**fresh_state("off"), "problems": {"merges_stopped": {"since": "2026-10-29T10:00:00Z",
                                                                       "told": None, "title": "Acme"}}}),
    json.dumps({**fresh_state("off"), "mode": "loud"}),
])
async def test_a_broken_saved_file_starts_afresh_and_on(make, tmp_path, saved, caplog):
    path = tmp_path / "office_alerts.json"
    path.write_text(saved, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        skill, _, _ = make(path=path)
    assert skill.state == fresh_state() and "can't be read" in caplog.text


# --- alerts ------------------------------------------------------------------
async def test_a_stuck_office_is_told_once_an_hour_even_across_a_restart(make, tmp_path):
    skill, gitea, notifier = make()
    stuck(gitea)
    assert await skill.tick() == STUCK
    assert notifier.sent == [(STUCK, Urgency.URGENT, "office")]
    make.wall.now += timedelta(minutes=30)
    gitea.last_merge = make.wall.now - timedelta(minutes=80)
    assert await skill.tick() is None
    again, gitea2, notifier2 = make()  # a restart: the saved state remembers it was told
    gitea2.last_merge = make.wall.now - timedelta(minutes=80)
    assert await again.tick() is None and notifier2.sent == []
    make.wall.now += timedelta(minutes=31)
    gitea2.last_merge = make.wall.now - timedelta(minutes=111)
    assert await again.tick() == "The office is stuck: nothing merged for 111 minutes."


async def test_the_saved_state_holds_ids_and_times_only(make, tmp_path):
    skill, gitea, _ = make()
    stuck(gitea)
    gitea.clashing = CLASHES
    await skill.tick()
    saved = json.loads((tmp_path / "office_alerts.json").read_text(encoding="utf-8"))
    assert set(saved) == {"v", "mode", "problems", "last_ok"}
    assert set(saved["problems"]) == {"merges_stopped", "pr_conflicts"}
    text = json.dumps(saved)
    assert "Acme" not in text and "PRIVATE" not in text and TOKEN not in text


async def test_a_cleared_problem_is_forgotten_quietly_and_is_news_next_time(make):
    skill, gitea, notifier = make()
    gitea.jobs_queued = False  # nothing waits, so the hour without a merge below is not a stopped office
    gitea.clashing = CLASHES
    assert await skill.tick() == CLASH
    make.wall.now += timedelta(minutes=2)
    gitea.clashing = 0
    assert await skill.tick() is None  # nothing said about it clearing
    make.wall.now += timedelta(minutes=2)
    gitea.clashing = CLASHES
    assert await skill.tick() is None  # back within the hour: still told once an hour at most
    make.wall.now += timedelta(minutes=58)
    gitea.clashing = 0
    assert await skill.tick() is None
    assert "pr_conflicts" not in skill.state["problems"]  # its hour is up: forgotten
    make.wall.now += timedelta(minutes=2)
    gitea.last_merge = make.wall.now - timedelta(minutes=10)  # still merging: not slowed (#1060)
    gitea.clashing = CLASHES
    assert await skill.tick() == CLASH
    assert [t for t, _, _ in notifier.sent] == [CLASH, CLASH]


async def test_a_stuck_office_whose_queue_empties_between_runs_is_told_once_an_hour(make):
    skill, gitea, notifier = make()
    stuck(gitea)
    for minutes in range(0, 60, 2):  # the queue fills and empties every few minutes, nothing merges
        make.wall.now = NOW + timedelta(minutes=minutes)
        gitea.jobs_queued = minutes % 6 == 0
        await skill.tick()
    assert len(notifier.sent) == 1
    make.wall.now = NOW + timedelta(minutes=60)
    gitea.jobs_queued = True
    assert (await skill.tick()).startswith("The office is stuck")
    assert len(notifier.sent) == 2


async def test_turning_alerts_off_while_a_poll_saves_sends_nothing(make):
    skill, gitea, notifier = make()
    stuck(gitea)
    real_save = skill._save

    async def save_then_stop():
        await real_save()
        if skill.mode != "off":
            await skill.run(SkillContext(), "off")

    skill._save = save_then_stop
    assert await skill.tick() is None
    assert notifier.sent == []


async def test_several_problems_go_out_as_one_alert_with_the_top_urgency(make):
    skill, gitea, notifier = make()
    gitea.offline = 1
    assert await skill.tick() is None  # the runner has to stay offline for five minutes first
    make.wall.now += timedelta(minutes=5)
    stuck(gitea)
    gitea.clashing = 7
    text = await skill.tick()
    assert text == f"{STUCK} {OFFLINE} Seven PRs clash with main."
    assert notifier.sent == [(text, Urgency.URGENT, "office")]


async def test_a_runner_is_told_only_after_five_minutes_offline(make):
    skill, gitea, notifier = make()
    gitea.offline = 1
    for minutes in (0, 2, 4):
        make.wall.now = NOW + timedelta(minutes=minutes)
        assert await skill.tick() is None
    make.wall.now = NOW + timedelta(minutes=6)
    gitea.offline = 0  # back before five minutes: forgotten, never told
    assert await skill.tick() is None
    assert "runner_offline" not in skill.state["problems"]
    make.wall.now = NOW + timedelta(minutes=8)
    gitea.offline = 2  # offline again: the five minutes start afresh
    assert await skill.tick() is None
    make.wall.now = NOW + timedelta(minutes=12)
    assert await skill.tick() is None
    make.wall.now = NOW + timedelta(minutes=13)
    assert await skill.tick() == "Two test runners are offline."
    assert notifier.sent == [("Two test runners are offline.", Urgency.URGENT, "office")]


async def test_an_offline_runner_that_isnt_a_test_runner_is_not_told(make):
    skill, gitea, notifier = make()
    real = gitea.call

    async def with_spare(method, path, params=None, body=None):
        answer = await real(method, path, params, body)
        if path == "/actions/runners":
            answer["runners"].append({"id": 5, "name": "spare-laptop", "status": "offline"})
        return answer

    gitea.call = with_spare
    for minutes in (0, 10):
        make.wall.now = NOW + timedelta(minutes=minutes)
        assert await skill.tick() is None
    assert notifier.sent == [] and "runner_offline" not in skill.state["problems"]


async def test_five_clashing_prs_and_883_are_not_told(make):
    skill, gitea, notifier = make()
    gitea.clashing = 5
    real = gitea.call

    async def with_883(method, path, params=None, body=None):
        answer = await real(method, path, params, body)
        if path == "/pulls" and params["state"] == "open":
            answer.append({"number": 883, "mergeable": False, "updated_at": iso(make.wall.now), "labels": []})
        return answer

    gitea.call = with_883
    assert await skill.tick() is None and notifier.sent == []


async def test_urgent_mode_skips_normal_problems(make):
    skill, gitea, notifier = make()
    await say(skill, "only urgent office alerts")
    gitea.clashing = 8
    assert await skill.tick() is None
    gitea.offline = 1
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() is None
    make.wall.now += timedelta(minutes=5)
    assert await skill.tick() == OFFLINE
    assert notifier.sent == [(OFFLINE, Urgency.URGENT, "office")]


async def test_a_normal_alert_is_normal_urgency_with_the_office_budget(make):
    skill, gitea, notifier = make()
    gitea.clashing = CLASHES
    await skill.tick()
    assert notifier.sent == [(CLASH, Urgency.NORMAL, "office")]


async def test_in_quiet_hours_a_still_active_normal_problem_isnt_repeated_but_urgent_is(make):
    notifier = FakeNotifier()
    skill, gitea, _ = make(notifier=notifier)
    gitea.clashing = CLASHES
    stuck(gitea)
    await skill.tick()
    notifier.quiet = True
    make.wall.now += timedelta(minutes=61)
    gitea.last_merge = make.wall.now - timedelta(minutes=50)
    assert await skill.tick() == STUCK  # urgent repeats hourly; the clash isn't piled up for the morning
    assert len(notifier.sent) == 2


async def test_gitea_down_says_nothing_changes_nothing_and_backs_off(make, caplog):
    skill, gitea, notifier = make()
    gitea.clashing = CLASHES
    await skill.tick()
    before = json.loads(json.dumps(skill.state["problems"]))
    gitea.down = GiteaError(None)
    with caplog.at_level(logging.WARNING):
        for minutes in (61, 62, 63):
            make.wall.now = NOW + timedelta(minutes=minutes)
            assert await skill.tick() is None
    assert len(notifier.sent) == 1  # never "the office is stuck" because it couldn't read the office
    assert skill.state["problems"] == before
    assert skill.interval == POLL_SECONDS * 8
    assert caplog.text.count("can't reach Gitea;") == 1  # one line per outage (#2132)
    assert "can't read Gitea runners" not in caplog.text and TOKEN not in caplog.text
    gitea.down = GiteaError(403)
    await skill.tick()
    assert skill.interval == MAX_BACKOFF
    gitea.down = None
    await skill.tick()
    assert skill.interval == POLL_SECONDS


async def test_one_unreadable_part_leaves_its_check_alone(make, monkeypatch):
    skill, gitea, notifier = make()
    gitea.offline = 1
    await skill.tick()
    real = gitea.call

    async def no_runners(method, path, params=None, body=None):
        if path == "/actions/runners":
            raise GiteaError(403)
        return await real(method, path, params, body)

    gitea.call = no_runners
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() is None
    assert "runner_offline" in skill.state["problems"]  # unknown: neither cleared nor told again


async def test_waits_for_the_notifier_rather_than_losing_an_alert(make):
    skill, gitea, _ = make()
    skill._ctx = SkillContext()
    stuck(gitea)
    assert await skill.tick() is None
    assert gitea.calls == [] and skill.state["problems"] == {}


async def test_a_mode_change_during_a_poll_throws_the_poll_away(make):
    skill, gitea, notifier = make()
    stuck(gitea)
    real = gitea.call

    async def slow(method, path, params=None, body=None):
        skill._generation += 1  # as if "stop office alerts" was said while Gitea answered
        return await real(method, path, params, body)

    gitea.call = slow
    assert await skill.tick() is None and notifier.sent == []


async def test_a_failing_notifier_doesnt_stop_the_poll(make, caplog):
    class Broken(FakeNotifier):
        async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
            raise RuntimeError("boom")

    skill, gitea, _ = make(notifier=Broken())
    stuck(gitea)
    with caplog.at_level(logging.WARNING):
        assert await skill.tick() == STUCK
    assert "could not be sent" in caplog.text
    assert skill.state["problems"]["merges_stopped"]["told"] is not None  # saved as told: never twice


# --- with the real Notifier: presence, quiet hours, ntfy ---------------------
class FakeChannel:
    def __init__(self, name):
        self.name, self.configured, self.sent = name, True, []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return True


def real_notifier(at_pc, hour=12):
    chans = {n: FakeChannel(n) for n in ("spoken", "push", "ntfy", "telegram", "desktop", "toast")}
    notifier = Notifier(list(chans.values()), (time(22), time(7)), lambda: 10.0 if at_pc else 9999.0,
                        wall_clock=lambda: datetime(2026, 10, 29, hour, 0))
    return notifier, chans


async def test_spoken_at_the_pc(make):
    notifier, chans = real_notifier(at_pc=True)
    skill, gitea, _ = make(notifier=notifier)
    gitea.clashing = CLASHES
    await skill.tick()
    assert chans["spoken"].sent == [(CLASH, Urgency.NORMAL)] and chans["ntfy"].sent == []


async def test_away_a_normal_alert_reaches_ntfy(make):
    notifier, chans = real_notifier(at_pc=False)
    skill, gitea, _ = make(notifier=notifier)
    gitea.clashing = CLASHES
    await skill.tick()
    assert chans["ntfy"].sent == [(CLASH, Urgency.NORMAL)] and chans["spoken"].sent == []


async def test_quiet_hours_hold_normal_alerts_and_let_urgent_ones_through(make):
    notifier, chans = real_notifier(at_pc=False, hour=3)
    skill, gitea, _ = make(notifier=notifier)
    gitea.clashing = 7
    await skill.tick()
    assert list(notifier.held) == ["Seven PRs clash with main."]
    assert all(c.sent == [] for c in chans.values())
    make.wall.now += timedelta(minutes=2)
    gitea.offline = 1
    await skill.tick()
    make.wall.now += timedelta(minutes=5)
    await skill.tick()
    assert chans["ntfy"].sent == [(OFFLINE, Urgency.URGENT)]


# --- slowed down, the 45-minute sign (#1060) ---------------------------------
async def test_slowed_down_is_told_after_45_minutes_without_a_merge_even_at_a_good_rate(make):
    skill, gitea, notifier = make()
    gitea.jobs_queued = False  # nothing waits for a runner: not stuck
    gitea.clashing = 1  # one PR open (one clash is not a problem)
    gitea.last_merge = make.wall.now - timedelta(minutes=50)
    assert await skill.tick() == "The office has slowed down: nothing merged for 50 minutes."
    assert notifier.sent[-1][1:] == (Urgency.NORMAL, "office")


async def test_slowed_down_is_not_told_with_no_open_prs(make):
    skill, gitea, notifier = make()
    gitea.jobs_queued = False
    gitea.last_merge = make.wall.now - timedelta(minutes=300)
    assert await skill.tick() is None and notifier.sent == []


async def test_a_stuck_office_is_told_as_stuck_not_also_slowed(make):
    skill, gitea, _ = make()
    gitea.clashing = 1
    stuck(gitea)
    assert await skill.tick() == STUCK


# --- your request is ready (#1060) -------------------------------------------
READY = "Your request is ready: ticket 1022 is merged."


def asked(make, tmp_path, *numbers, minutes_ago=60):
    remember(tmp_path / "office_requests.json", numbers, make.wall.now - timedelta(minutes=minutes_ago))


async def test_a_merged_request_is_told_once_and_not_after_a_restart(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022, 1060)
    gitea.merge(30, title="Office alerts (#1022)", body="Secret client Acme pays 500")
    assert await skill.tick() == READY
    assert notifier.sent == [(READY, Urgency.NORMAL, "office")]
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() is None  # told once
    again, gitea2, notifier2 = make()  # a restart
    gitea2.merged_prs = list(gitea.merged_prs)
    assert await again.tick() is None and notifier2.sent == []
    saved = json.loads((tmp_path / "office_requests.json").read_text(encoding="utf-8"))
    assert saved == {"v": 1, "tickets": {"1060": iso(NOW - timedelta(minutes=60))}}  # numbers and times only


async def test_closes_in_the_body_counts_and_several_become_one_line(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022, 1046, 1050)
    gitea.merge(30, title="Faster wake word", body="Closes #1046")
    gitea.merge(31, title="Office alerts (#1022)")
    assert await skill.tick() == "Two of your requests are ready: tickets 1022 and 1046 are merged."
    assert len(notifier.sent) == 1


async def test_four_ready_at_once_say_the_count_only(make, tmp_path):
    skill, gitea, _ = make()
    asked(make, tmp_path, 11, 12, 13, 14)
    for n in (11, 12, 13, 14):
        gitea.merge(100 + n, title=f"Ticket (#{n})")
    assert await skill.tick() == "Four of your requests are ready."


async def test_a_merge_not_linked_to_his_ticket_stays_silent(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Something else (#1023)", body="Part of #1022, see #1022")
    assert await skill.tick() is None and notifier.sent == []


async def test_a_slice_with_part_of_in_its_title_stays_silent_and_the_real_merge_is_told(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="First slice (part of #1022) (#30)")
    assert await skill.tick() is None and notifier.sent == []
    make.wall.now += timedelta(minutes=2)
    gitea.merge(31, title="Last slice (#31)", body="Resolves #1022")
    assert await skill.tick() == READY


async def test_a_ready_line_that_cant_be_sent_is_told_on_the_next_poll(make, tmp_path, caplog):
    class Broken(FakeNotifier):
        async def notify(self, text, urgency=Urgency.NORMAL, budget=None):
            raise RuntimeError("boom")

    skill, gitea, _ = make(notifier=Broken())
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)")
    with caplog.at_level(logging.WARNING):
        assert await skill.tick() == READY
    assert "could not be sent" in caplog.text
    notifier = FakeNotifier()
    skill._ctx = SkillContext(notifier=notifier)
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() == READY and notifier.sent == [(READY, Urgency.NORMAL, "office")]
    assert await skill.tick() is None  # once it is told, never again


async def test_a_mode_change_while_taking_keeps_the_request_for_later(make, tmp_path, monkeypatch):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)")
    real = office_alerts.take_ready

    def taking(*args):
        skill._generation += 1  # as if "only urgent office alerts" was said while the file was read
        return real(*args)

    monkeypatch.setattr(office_alerts, "take_ready", taking)
    assert await skill.tick() is None and notifier.sent == []
    monkeypatch.undo()
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() == READY


async def test_a_merge_from_before_he_asked_stays_silent(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022, minutes_ago=5)
    gitea.merge(30, title="Part one (#1022)", minutes_ago=20)
    assert await skill.tick() is None and notifier.sent == []


async def test_only_urgent_keeps_ready_events_silent_and_off_polls_nothing(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)")
    await say(skill, "only urgent office alerts")
    assert await skill.tick() is None and notifier.sent == []
    await say(skill, "stop office alerts")
    calls = len(gitea.calls)
    assert await skill.tick() is None and len(gitea.calls) == calls and notifier.sent == []
    await say(skill, "turn on office alerts")
    assert await skill.tick() == READY  # still his news once alerts are on for everything


async def test_ready_and_a_problem_in_one_poll_are_one_alert(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)", minutes_ago=50)
    stuck(gitea)
    assert await skill.tick() == f"{STUCK} {READY}"
    assert notifier.sent == [(f"{STUCK} {READY}", Urgency.URGENT, "office")]


async def test_an_unreadable_merged_list_keeps_the_request_for_later(make, tmp_path):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)")
    real = gitea.call

    async def no_merged(method, path, params=None, body=None):
        if path == "/pulls" and params["state"] == "closed":
            raise GiteaError(500)
        return await real(method, path, params, body)

    gitea.call = no_merged
    assert await skill.tick() is None and notifier.sent == []
    gitea.call = real
    make.wall.now += timedelta(minutes=2)
    assert await skill.tick() == READY


async def test_requests_that_cant_be_saved_are_not_told(make, tmp_path, monkeypatch, caplog):
    skill, gitea, notifier = make()
    asked(make, tmp_path, 1022)
    gitea.merge(30, title="Office alerts (#1022)")

    def broken(*args):
        raise PermissionError("locked")

    monkeypatch.setattr(office_alerts, "take_ready", broken)
    with caplog.at_level(logging.WARNING):
        assert await skill.tick() is None
    assert notifier.sent == [] and "Couldn't read the office requests" in caplog.text
    monkeypatch.undo()
    assert await skill.tick() == READY  # told on a later poll, once


ALL_DOWN = {"open": None, "jobs": None, "merged": None, "runners": None}


def _poller():
    from arvex.skills._office_alerts_poll import OfficeAlertsPoller

    poller = OfficeAlertsPoller()
    poller._failing, poller.interval = set(), POLL_SECONDS
    return poller


def test_an_outage_is_one_line_however_long_it_lasts_and_one_when_it_is_back(caplog):
    """#2132: about 95 "can't read Gitea ... (status None)" lines across open, merged, runners and jobs."""
    poller = _poller()
    with caplog.at_level(logging.INFO, logger="arvex.skills.office_alerts"):
        for wait in (2, 4, 8):
            poller._track_failures(ALL_DOWN)
            assert poller.interval == POLL_SECONDS * wait
        poller._track_failures({})
    assert [r.getMessage() for r in caplog.records] == [
        "Office alerts can't reach Gitea; polling less often until it answers",
        "Office alerts reach Gitea again"]
    assert poller.interval == POLL_SECONDS


def test_gitea_back_with_one_part_still_unreadable_ends_the_outage_and_names_that_part(caplog):
    """Review of #2186: the outage held until every part answered, so a later outage got no line."""
    poller = _poller()
    with caplog.at_level(logging.INFO, logger="arvex.skills.office_alerts"):
        poller._track_failures(ALL_DOWN)
        poller._track_failures({"runners": None})  # Gitea answers, runners keeps a wrong shape
        assert poller.interval == POLL_SECONDS
        poller._track_failures({"runners": None})
        poller._track_failures(ALL_DOWN)  # a second real outage
        poller._track_failures({"runners": None})
    assert [r.getMessage() for r in caplog.records] == [
        "Office alerts can't reach Gitea; polling less often until it answers",
        "Office alerts reach Gitea again",
        "Office alerts can't read Gitea runners (status None)",
        "Office alerts can't reach Gitea; polling less often until it answers",
        "Office alerts reach Gitea again"]


def test_one_part_unreadable_while_gitea_answers_is_that_part_once_and_no_back_off(caplog):
    """A wrong-shape runners answer or a jobs call that keeps timing out isn't Gitea down (review of #2186)."""
    poller = _poller()
    with caplog.at_level(logging.INFO, logger="arvex.skills.office_alerts"):
        for _ in range(10):
            poller._track_failures({"runners": None})
            assert poller.interval == POLL_SECONDS
        poller._track_failures({})
    assert [r.getMessage() for r in caplog.records] == ["Office alerts can't read Gitea runners (status None)",
                                                         "Office alerts can read Gitea runners again"]


def test_a_part_failing_before_an_outage_stays_failing_through_it(caplog):
    poller = _poller()
    with caplog.at_level(logging.INFO, logger="arvex.skills.office_alerts"):
        poller._track_failures({"jobs": 500})
        poller._track_failures(ALL_DOWN)
        poller._track_failures({"jobs": 500})  # still 500 after the outage: not a second warning
        poller._track_failures({})
    assert [r.getMessage() for r in caplog.records] == [
        "Office alerts can't read Gitea jobs (status 500)",
        "Office alerts can't reach Gitea; polling less often until it answers",
        "Office alerts reach Gitea again",
        "Office alerts can read Gitea jobs again"]


def test_a_real_error_from_gitea_still_names_its_part_once(caplog):
    poller = _poller()
    with caplog.at_level(logging.INFO, logger="arvex.skills.office_alerts"):
        poller._track_failures({"jobs": 500})
        poller._track_failures({"jobs": 500})
        poller._track_failures({})
    assert [r.getMessage() for r in caplog.records] == ["Office alerts can't read Gitea jobs (status 500)",
                                                         "Office alerts can read Gitea jobs again"]
