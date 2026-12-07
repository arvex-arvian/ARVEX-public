"""The shop voice commands (#863), with a fake job manager and notifier: no Excel, Word, Edge or network."""

import time
from types import SimpleNamespace

import pytest

from arvex.jobs import TooManyJobs
from arvex.pause import ToolsPaused
from arvex.shop import ShopStore, load_ideas
from arvex.shop.checks import Check, CheckReport
from arvex.shop.ideas import BUDGET_ID
from arvex.skills import SkillContext, discover
from arvex.skills import shop as shop_skill
from arvex.skills.shop import ShopSkill


class FakeJobs:
    def __init__(self, error=None):
        self.error = error
        self.started = []
        self.labels = []

    def running(self):
        return [SimpleNamespace(label=label) for label in self.labels]

    def start_task(self, label, func):
        if self.error:
            raise self.error
        self.started.append((label, func))
        self.labels.append(label)
        return "job1"


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, urgency=None):
        self.said.append(text)


@pytest.fixture
def skill(tmp_path):
    s = ShopSkill(store=ShopStore(tmp_path / "shop"), ideas=load_ideas())
    s.setup(SkillContext())
    return s


def ctx(jobs=None, notifier=None):
    return SkillContext(assistant=SimpleNamespace(jobs=jobs), notifier=notifier)


def test_found_automatically():
    assert ShopSkill in discover("arvex.skills")


@pytest.mark.parametrize("text, idea", [
    ("ARVEX, make the budget planner", "excel-budget-planner"),
    ("make me a monthly budget planner", "excel-budget-planner"),
    ("Build the budget planner, please.", "excel-budget-planner"),
    ("make the AI assistant guide", "build-your-own-ai-assistant-guide"),
    ("make the job hunt tracker", "job-hunt-tracker"),
])
def test_make_matches(skill, text, idea):
    assert skill.match(text) == ("make", idea)


@pytest.mark.parametrize("text", [
    "make a cup of tea", "make me a sandwich", "make the bed", "what is a budget planner",
    "make a calendar", "build a template", "make it louder", "add a tab", "flip a coin",
    "I will make the budget planner tomorrow when I get home",
])
def test_not_matched(skill, text):
    assert skill.match(text) is None


def test_unknown_planner_gets_the_can_make_line(skill):
    assert skill.match("make a wedding planner") == ("make", None)


@pytest.mark.parametrize("text", ["add a savings tab", "ARVEX, add the savings sheet", "add savings tab."])
def test_savings_matches(skill, text):
    assert skill.match(text) == ("savings", None)


async def test_make_answers_at_once_and_starts_a_job(skill):
    jobs = FakeJobs()
    start = time.monotonic()
    said = await skill.run(ctx(jobs), ("make", BUDGET_ID))
    assert time.monotonic() - start < 1
    assert said == "Making the budget planner now."
    assert [label for label, _ in jobs.started] == ["budget planner"]


async def test_make_is_not_started_twice(skill):
    jobs = FakeJobs()
    await skill.run(ctx(jobs), ("make", BUDGET_ID))
    assert await skill.run(ctx(jobs), ("make", BUDGET_ID)) == "Already on it."
    assert len(jobs.started) == 1


async def test_already_made_planner_is_not_rebuilt(skill):
    skill.store.write_state(BUDGET_ID, status="checked")
    jobs = FakeJobs()
    assert "already made" in await skill.run(ctx(jobs), ("make", BUDGET_ID))
    assert not jobs.started


async def test_savings_waits_while_the_planner_is_being_made(skill):
    folder = skill.store.files_dir(BUDGET_ID)
    folder.mkdir(parents=True)
    (folder / "monthly-budget-planner.xlsx").write_bytes(b"x")
    skill.store.write_state(BUDGET_ID, status="making")
    skill._add_savings = lambda: pytest.fail("must not run while making")
    assert await skill.run(ctx(), ("savings", None)) == shop_skill.SAVINGS_WAIT


async def test_unknown_or_unbuilt_idea_lists_what_it_can_make(skill):
    jobs = FakeJobs()
    assert await skill.run(ctx(jobs), ("make", None)) == shop_skill.CAN_MAKE
    assert await skill.run(ctx(jobs), ("make", "job-hunt-tracker")) == shop_skill.CAN_MAKE
    assert not jobs.started


async def test_paused_and_busy(skill):
    assert "paused" in await skill.run(ctx(FakeJobs(ToolsPaused())), ("make", BUDGET_ID))
    assert "busy" in await skill.run(ctx(FakeJobs(TooManyJobs())), ("make", BUDGET_ID))
    assert await skill.run(ctx(None), ("make", BUDGET_ID)) == shop_skill.NO_JOBS


async def run_job(skill, built, notifier):
    skill._build = built
    jobs = FakeJobs()
    await skill.run(ctx(jobs, notifier), ("make", BUDGET_ID))
    await jobs.started[0][1]()


async def test_job_announces_success(skill):
    def built(idea):
        skill.store.write_check(idea.id, CheckReport([Check("a", True)]).to_json())

    notifier = FakeNotifier()
    await run_job(skill, built, notifier)
    assert notifier.said == ["The budget planner is ready. All checks passed."]


async def test_job_announces_a_failed_check(skill):
    def built(idea):
        skill.store.write_check(idea.id, CheckReport([Check("has_chart", False)]).to_json())

    notifier = FakeNotifier()
    await run_job(skill, built, notifier)
    assert notifier.said == ["The budget planner failed its checks: has chart."]


async def test_job_announces_a_crash(skill):
    def built(idea):
        raise OSError("disk full")

    notifier = FakeNotifier()
    await run_job(skill, built, notifier)
    assert notifier.said == ["I couldn't make the budget planner."]


async def test_job_without_a_notifier_does_not_crash(skill):
    await run_job(skill, lambda idea: None, None)


async def test_savings_before_the_planner_exists(skill):
    assert await skill.run(ctx(), ("savings", None)) == shop_skill.NOT_MADE


async def test_savings_runs_and_reports(skill):
    folder = skill.store.files_dir(BUDGET_ID)
    folder.mkdir(parents=True)
    (folder / "monthly-budget-planner.xlsx").write_bytes(b"x")
    skill.store.write_state(BUDGET_ID, status="checked")
    skill._add_savings = lambda: CheckReport([Check("a", True)])
    assert "savings tab now" in await skill.run(ctx(), ("savings", None))
    skill._add_savings = lambda: CheckReport([Check("has_chart", False)])
    assert "failed a check: has chart" in await skill.run(ctx(), ("savings", None))

    def boom():
        raise OSError("locked")

    skill._add_savings = boom
    assert await skill.run(ctx(), ("savings", None)) == shop_skill.SAVINGS_FAILED
