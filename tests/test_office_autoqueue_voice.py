"""The queue top-up switch by voice (#1586): "stop topping up the queue" sets OFFICE_AUTO_QUEUE. Fake Gitea only."""

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.office_control import OfficeControlSkill
from arvex.tools import Tier
from arvex.watch.gitea import GiteaError


class FakeVariables:
    """The repo variables API: PUT changes a variable that exists, POST creates it."""

    def __init__(self, existing=None, fail=None):
        self.variables = dict(existing or {})
        self.fail = fail
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path))
        if self.fail:
            raise self.fail
        assert path.startswith("/actions/variables/")
        name = path.rsplit("/", 1)[1]
        if method == "PUT" and name not in self.variables:
            raise GiteaError(404)
        assert method in ("PUT", "POST")
        self.variables[name] = body["value"]


def make(**kw):
    gitea = FakeVariables(**kw)
    return OfficeControlSkill(client=gitea), gitea, SkillContext()


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, stop topping up the queue", "topup off"), ("stop topping up the office queue", "topup off"),
    ("start topping up the queue", "topup on"), ("resume topping up the queue.", "topup on"),
])
def test_the_phrases(text, wanted):
    assert OfficeControlSkill().match(text) == wanted
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_control"


def test_it_needs_a_yes():
    assert {OfficeControlSkill().tier_for(r) for r in ("topup off", "topup on")} == {Tier.CONFIRM}


async def test_stop_sets_the_variable_to_false_and_start_to_true():
    skill, gitea, ctx = make(existing={"OFFICE_AUTO_QUEUE": "true"})
    assert "won't top up" in await skill.run(ctx, "topup off")
    assert gitea.variables == {"OFFICE_AUTO_QUEUE": "false"}
    assert "top up its queue again" in await skill.run(ctx, "topup on")
    assert gitea.variables == {"OFFICE_AUTO_QUEUE": "true"}


async def test_a_variable_never_set_is_created():
    skill, gitea, ctx = make()
    await skill.run(ctx, "topup off")
    assert gitea.variables == {"OFFICE_AUTO_QUEUE": "false"}
    assert gitea.calls == [("PUT", "/actions/variables/OFFICE_AUTO_QUEUE"),
                           ("POST", "/actions/variables/OFFICE_AUTO_QUEUE")]


async def test_a_refused_token_says_so_and_changes_nothing():
    skill, gitea, ctx = make(existing={"OFFICE_AUTO_QUEUE": "true"}, fail=GiteaError(403))
    assert "token" in await skill.run(ctx, "topup off")
    assert gitea.variables == {"OFFICE_AUTO_QUEUE": "true"}
