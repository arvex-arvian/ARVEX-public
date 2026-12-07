"""The office by voice on our own Gitea (#277): pause, resume, status and steer, owner voice only."""

import json

import pytest

from arvex import commands
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.office_control import NOT_SET_UP, OfficeControlSkill
from arvex.tools import Tier
from arvex.watch.gitea import GiteaClient, GiteaError, safe_url


class FakeGitea:
    """Just enough of the Gitea issues API, kept in memory."""

    def __init__(self, fail=None):
        self.labels = {"office-ops": 1, "in-progress": 2}
        self.issues = {
            5: {"number": 5, "state": "open", "labels": [{"name": "office-ops"}]},
            70: {"number": 70, "state": "open", "labels": [{"name": "in-progress"}]},
            71: {"number": 71, "state": "closed", "labels": []},
        }
        self.pulls = [{"number": 900}, {"number": 901}]
        self.fail = fail
        self.fail_labels_after = None  # adding labels starts failing after this many
        self.fail_delete = None  # taking a label off fails with this
        self.fail_labels_on = {}  # adding labels to these tickets fails with the error given
        self.calls = []

    def add(self, number, *labels, milestone=None, state="open", title=None, pr=False):
        self.issues[number] = {"number": number, "state": state, "labels": [{"name": n} for n in labels],
                               "milestone": {"title": milestone} if milestone else None, "title": title}
        if pr:
            self.issues[number]["pull_request"] = {"merged": False}

    def names(self, number):
        return {lb["name"] for lb in self.issues[number]["labels"]}

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path))
        if self.fail:
            raise self.fail
        if path == "/labels" and method == "GET":
            return [{"id": i, "name": n} for n, i in self.labels.items()]
        if path == "/labels" and method == "POST":
            self.labels[body["name"]] = len(self.labels) + 10
            return {"id": self.labels[body["name"]]}
        if path == "/issues" and method == "GET":
            found = [i for i in self.issues.values() if i["state"] == "open"]
            if "labels" in params:
                found = [i for i in found if params["labels"] in {lb["name"] for lb in i["labels"]}]
            if "milestones" in params:
                found = [i for i in found if (i.get("milestone") or {}).get("title") == params["milestones"]]
            start = (params.get("page", 1) - 1) * params["limit"]
            return found[start:start + params["limit"]]
        if path == "/pulls":
            return self.pulls
        number = int(path.split("/")[2])
        if number not in self.issues:
            raise GiteaError(404)
        issue = self.issues[number]
        if method == "GET":
            return issue
        names = {i: n for n, i in self.labels.items()}
        if method == "POST":
            if number in self.fail_labels_on:
                raise self.fail_labels_on[number]
            if self.fail_labels_after is not None:
                if self.fail_labels_after <= 0:
                    raise GiteaError(None)
                self.fail_labels_after -= 1
            issue["labels"] += [{"name": names[i]} for i in body["labels"]]
        if method == "DELETE":
            if self.fail_delete:
                raise self.fail_delete
            gone = names[int(path.split("/")[-1])]
            issue["labels"] = [lb for lb in issue["labels"] if lb["name"] != gone]
        return None

    async def close(self):
        pass


def make(fail=None):
    gitea = FakeGitea(fail)
    return OfficeControlSkill(gitea), gitea, SkillContext()


def test_discovered():
    assert OfficeControlSkill in discover()


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, pause the office.", "pause"), ("put the office on hold", "pause"),
    ("resume the office", "resume"), ("let the office carry on", "resume"), ("unpause the office", "resume"),
    ("Is the office paused?", "status"), ("is the office running", "status"),
    ("build ticket 123 next", ("steer", 123)), ("work on #64 first", ("steer", 64)),
    ("move issue 7 to the front", ("steer", 7)),
    # "start working" (#1012)
    ("start working", "start"), ("ARVEX, start working.", "start"), ("Please start working", "start"),
    ("Office, get to work.", "start"), ("get to work", "start"), ("can you get the office working", "start"),
    ("start the earning work", "start"), ("start on the earning tickets", "start"),
    ("queue the earning tickets", "start"), ("queue up the earning work", "start"),
    # one ticket (#1012); "next" still steers
    ("queue ticket 932", ("queue", 932)), ("queue 932", ("queue", 932)), ("work on ticket 932", ("queue", 932)),
    ("work on issue #932", ("queue", 932)), ("add ticket 932 to the queue", ("queue", 932)),
    ("put 932 in the queue", ("queue", 932)), ("work on ticket 932 next", ("steer", 932)),
    ("start the office again", "resume"), ("is the office working", "status"),
])
def test_matches(text, wanted):
    assert OfficeControlSkill().match(text) == wanted


@pytest.mark.parametrize("text", ["pause", "pause the music", "how's the office", "build a website", "stop",
                                  "start working on my essay", "I need to get to work",
                                  "when does the office start working", "what's the office working on",
                                  "start a timer", "what is ticket 932", "is ticket 932 queued", "work on my essay",
                                  "work on 3 things"])
def test_does_not_match(text):
    assert OfficeControlSkill().match(text) is None


@pytest.mark.parametrize("text", ["pause the office", "resume the office", "is the office paused",
                                  "build ticket 12 next", "start working", "office get to work",
                                  "start the earning work", "queue ticket 932", "work on ticket 932",
                                  "add ticket 932 to the queue"])
def test_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name


@pytest.mark.parametrize("text", ["start working", "office, get to work", "get the office working",
                                  "start the earning work", "queue up the earning work", "queue ticket 932",
                                  "work on ticket 932", "put 932 in the queue", "work on ticket 932 next"])
def test_no_other_skill_takes_the_new_phrases(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_control"


def test_only_the_status_is_safe():
    skill = OfficeControlSkill()
    assert skill.tier_for("status") is Tier.SAFE
    assert {skill.tier_for(r) for r in ("pause", "resume", ("steer", 3), "start", ("queue", 3))} == {Tier.CONFIRM}


async def test_pause_status_resume():
    skill, gitea, ctx = make()
    # ticket 70 has no title, so the status falls back to counts
    assert await skill.run(ctx, "status") == "The office is running: 1 ticket being built and 2 PRs open."
    assert await skill.run(ctx, "pause") == "Office paused. Work already running finishes; nothing new starts."
    assert {"name": "office-paused"} in gitea.issues[5]["labels"]
    assert await skill.run(ctx, "pause") == "The office is already paused."
    assert (await skill.run(ctx, "status")).startswith("The office is paused")
    assert await skill.run(ctx, "resume") == "Office resumed."
    assert {"name": "office-paused"} not in gitea.issues[5]["labels"]
    assert await skill.run(ctx, "resume") == "The office isn't paused."


async def test_resume_mentions_a_speed_alarm_it_leaves_alone():
    skill, gitea, ctx = make()
    gitea.labels.update({"office-paused": 3, "speed-alarm": 4})
    gitea.issues[5]["labels"] += [{"name": "office-paused"}, {"name": "speed-alarm"}]
    assert "speed alarm" in await skill.run(ctx, "resume")
    assert {"name": "speed-alarm"} in gitea.issues[5]["labels"]


async def test_steer():
    skill, gitea, ctx = make()
    assert await skill.run(ctx, ("steer", 70)) == "Ticket 70 goes first."
    assert {"name": "priority: high"} in gitea.issues[70]["labels"]
    assert await skill.run(ctx, ("steer", 71)) == "Ticket 71 isn't an open ticket."
    assert await skill.run(ctx, ("steer", 999)) == "There's no ticket 999."


async def test_no_ops_issue_no_token_and_errors():
    skill, gitea, ctx = make()
    del gitea.issues[5]
    assert await skill.run(ctx, "pause") == "I can't find the Office ops issue to pause the office on."
    assert await OfficeControlSkill().run(ctx, "pause") == NOT_SET_UP
    skill, _, ctx = make(fail=GiteaError(401))
    assert "token" in await skill.run(ctx, "status")
    skill, _, ctx = make(fail=GiteaError(None))
    assert await skill.run(ctx, "status") == "I can't reach the office's server right now."


# ---------------------------------------------------------------- status names what is being built (#1012)


async def test_status_names_what_is_being_built():
    skill, gitea, ctx = make()
    gitea.issues[70]["title"] = "Feature: Owner lock"
    gitea.add(72, "in-progress", title="AI character channel")
    gitea.add(73, "in-review")
    gitea.add(74, "in-review")
    assert await skill.run(ctx, "status") == ("The office is running. Building owner lock and AI character channel; "
                                              "2 in review, 2 PRs open.")
    gitea.add(75, "in-progress", title="api_key=sk-ant-abcdefghijklmnopqrstuvwxyz0123456789")
    assert "and 1 more" in await skill.run(ctx, "status")
    assert "sk-ant" not in await skill.run(ctx, "status")
    await skill.run(ctx, "pause")
    assert await skill.run(ctx, "status") == ("The office is paused, still finishing owner lock, AI character "
                                              "channel and 1 more; 2 in review.")


async def test_status_with_nothing_being_built():
    skill, gitea, ctx = make()
    del gitea.issues[70]
    assert await skill.run(ctx, "status") == "The office is running and nothing is being built; 2 PRs open."
    await skill.run(ctx, "pause")
    assert await skill.run(ctx, "status") == "The office is paused and nothing is being built."


# ---------------------------------------------------------------- "start working" (#1012)


def earning_office():
    """Four new earning tickets (by milestone or label) and three that are already queued, built or held."""
    skill, gitea, ctx = make()
    gitea.add(80, milestone="Earning")
    gitea.add(81, "earning")
    gitea.add(82, "earning", "priority: high", milestone="Earning")
    gitea.add(83, milestone="Earning")
    gitea.add(84, "earning", "office-queue")
    gitea.add(85, "earning", "in-review")
    gitea.add(86, "earning", "blocked")
    gitea.add(87, "earning", state="closed")
    gitea.add(88, "earning", pr=True)  # a PR is never queued
    gitea.add(89, "feature")  # not earning
    return skill, gitea, ctx


async def test_start_working_queues_the_new_earning_tickets():
    skill, gitea, ctx = earning_office()
    assert await skill.run(ctx, "start") == "Queued 4 earning tickets. The office is running."
    assert {n for n in gitea.issues if "office-queue" in gitea.names(n)} == {80, 81, 82, 83, 84}
    assert {n for n in gitea.issues if "priority: high" in gitea.names(n)} == {82}  # untouched
    assert "office-queue" in gitea.labels  # the label was made, it was missing
    assert await skill.run(ctx, "start") == ("Nothing new to queue: 6 earning tickets are already queued or "
                                             "being built.")


async def test_start_working_resumes_a_paused_office():
    skill, gitea, ctx = earning_office()
    await skill.run(ctx, "pause")
    assert await skill.run(ctx, "start") == "Queued 4 earning tickets and resumed the office."
    assert "office-paused" not in gitea.names(5)
    await skill.run(ctx, "pause")
    gitea.labels["speed-alarm"] = 40
    gitea.issues[5]["labels"].append({"name": "speed-alarm"})
    assert await skill.run(ctx, "start") == ("Nothing new to queue, but I've resumed the office. The speed alarm "
                                             "label is still on the ops issue; it's yours to check.")
    assert "speed-alarm" in gitea.names(5)


async def test_start_working_with_no_earning_tickets_or_only_held_ones():
    skill, gitea, ctx = make()
    assert await skill.run(ctx, "start") == "There are no open earning tickets."
    gitea.add(90, "earning", "needs-info")
    assert await skill.run(ctx, "start") == ("Nothing new to queue: the open earning tickets are blocked or "
                                             "waiting on you.")
    assert "office-queue" not in gitea.names(90)


async def test_start_working_queues_at_most_twenty_priority_first():
    skill, gitea, ctx = make()
    for n in range(100, 126):
        gitea.add(n, "earning")
    gitea.add(200, "earning", "priority: high")
    assert await skill.run(ctx, "start") == ("Queued 20 earning tickets, the most I add at once; 7 more are "
                                             "waiting. The office is running.")
    queued = {n for n in gitea.issues if "office-queue" in gitea.names(n)}
    assert len(queued) == 20 and 200 in queued


async def test_start_working_reads_more_than_one_page():
    skill, gitea, ctx = make()
    for n in range(100, 160):
        gitea.add(n, "earning", "office-queue")
    gitea.add(300, "earning")
    assert await skill.run(ctx, "start") == "Queued 1 earning ticket. The office is running."


async def test_start_working_says_the_real_count_when_the_server_stops():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_after = 3
    assert await skill.run(ctx, "start") == ("I queued 3 of 4 earning tickets before the office's server stopped "
                                             "answering.")
    assert sum("office-queue" in gitea.names(n) for n in (80, 81, 82, 83)) == 3


async def test_start_working_names_a_ticket_it_cannot_find():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on[83] = GiteaError(404)  # deleted between the search and the label
    assert await skill.run(ctx, "start") == "I queued 3 of 4 earning tickets; I can't find ticket 83."
    assert {n for n in (80, 81, 82, 83) if "office-queue" in gitea.names(n)} == {80, 81, 82}


async def test_start_working_when_every_ticket_is_missing():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on.update({n: GiteaError(404) for n in (80, 81, 82, 83)})
    assert await skill.run(ctx, "start") == "I can't find tickets 80, 81 and 2 more."
    skill, gitea, ctx = earning_office()
    for n in (80, 81, 82):
        del gitea.issues[n]
    gitea.fail_labels_on[83] = GiteaError(404)
    assert await skill.run(ctx, "start") == "I can't find ticket 83."


async def test_start_working_names_two_missing_tickets_and_a_server_error():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on.update({81: GiteaError(404), 83: GiteaError(404)})
    assert await skill.run(ctx, "start") == "I queued 2 of 4 earning tickets; I can't find tickets 81 and 83."
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on.update({81: GiteaError(404), 83: GiteaError(500)})
    assert await skill.run(ctx, "start") == ("I queued 2 of 4 earning tickets before the office's server stopped "
                                             "answering; I can't find ticket 81.")


async def test_start_working_keeps_the_server_line_for_other_errors():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on[83] = GiteaError(500)
    assert await skill.run(ctx, "start") == ("I queued 3 of 4 earning tickets before the office's server stopped "
                                             "answering.")
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_on.update({80: GiteaError(404), 81: GiteaError(500), 82: GiteaError(404),
                                 83: GiteaError(404)})
    assert await skill.run(ctx, "start") == "I can't reach the office's server right now."  # nothing queued


async def test_start_working_when_nothing_could_be_labelled_or_resumed():
    skill, gitea, ctx = earning_office()
    gitea.fail_labels_after = 0
    assert await skill.run(ctx, "start") == "I can't reach the office's server right now."
    skill, gitea, ctx = earning_office()
    await skill.run(ctx, "pause")
    gitea.fail_delete = GiteaError(None)
    assert await skill.run(ctx, "start") == "Queued 4 earning tickets, but I couldn't resume the office."


async def test_start_working_without_a_token_or_with_a_bad_one():
    ctx = SkillContext()
    assert await OfficeControlSkill().run(ctx, "start") == NOT_SET_UP
    for status in (401, 403):
        skill, _, ctx = make(fail=GiteaError(status))
        assert "token" in await skill.run(ctx, "start")
    skill, _, ctx = make(fail=GiteaError(None))
    assert await skill.run(ctx, "start") == "I can't reach the office's server right now."


# ---------------------------------------------------------------- "queue ticket 932" (#1012)


async def test_queue_one_ticket():
    skill, gitea, ctx = make()
    gitea.add(932, "earning")
    assert await skill.run(ctx, ("queue", 932)) == "Ticket 932 is queued."
    assert "office-queue" in gitea.names(932)
    assert await skill.run(ctx, ("queue", 932)) == "Ticket 932 is already queued."
    assert await skill.run(ctx, ("queue", 70)) == "Ticket 70 is already being built."
    assert await skill.run(ctx, ("queue", 71)) == "Ticket 71 isn't an open ticket."
    gitea.add(933, pr=True)
    assert await skill.run(ctx, ("queue", 933)) == "Ticket 933 isn't an open ticket."
    assert await skill.run(ctx, ("queue", 99999)) == "There's no ticket 99999."
    assert await OfficeControlSkill().run(ctx, ("queue", 932)) == NOT_SET_UP
    skill, _, ctx = make(fail=GiteaError(403))
    assert "token" in await skill.run(ctx, ("queue", 932))


async def test_queue_a_ticket_already_in_review(tmp_path):
    gitea = FakeGitea()
    path = tmp_path / "office_requests.json"
    skill, ctx = OfficeControlSkill(gitea, requests_path=path), SkillContext()
    gitea.add(932, "earning", "in-review")
    assert await skill.run(ctx, ("queue", 932)) == "Ticket 932 is already in review."
    assert "office-queue" not in gitea.names(932)
    assert ("POST", "/issues/932/labels") not in gitea.calls
    assert "932" in json.loads(path.read_text(encoding="utf-8"))["tickets"]  # he still hears when it merges


def test_the_client_only_talks_to_this_pc_or_https():
    assert safe_url("http://127.0.0.1:3000") and safe_url("https://gitea.example.com")
    assert safe_url("http://arvex-pc.tail1234.ts.net:3000")
    assert not safe_url("http://evil.example.com") and not safe_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        GiteaClient("http://evil.example.com", "t", "arvex/ARVEX")
    assert "t0k3n" not in repr(GiteaClient("http://127.0.0.1:3000", "t0k3n", "arvex/ARVEX"))
