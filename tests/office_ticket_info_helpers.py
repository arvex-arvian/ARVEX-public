"""A fake Gitea and builders for the one-ticket voice tests (#1720)."""

from datetime import datetime, timezone

from arvex.skills import SkillContext
from arvex.skills.office_ticket_info import OfficeTicketInfoSkill

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
SHA = "abc1234def"
CI = "CI / test (ubuntu-latest, 3.12) (pull_request)"
GATE = "Approval gate / gate (pull_request_target)"


def ticket(number=1702, *labels, title="Bug: Voice tickets", state="open", **extra):
    return {"number": number, "title": title, "state": state, "body": "BODY TEXT",
            "labels": [{"name": n} for n in labels], **extra}


def pr(number=1745, ref="office/issue-1702", title="Ask about a ticket", sha=SHA):
    return {"number": number, "title": title, "head": {"ref": ref, "sha": sha}}


def check(context, status, id_=1):
    return {"id": id_, "context": context, "status": status}


class FakeGitea:
    def __init__(self, issue=None, prs=(), checks=None):
        self.issue, self.prs = issue, list(prs)
        self.checks = [check(CI, "success")] if checks is None else list(checks)
        self.fail = {}  # a path start -> the error to raise
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, params))
        for start, error in self.fail.items():
            if path.startswith(start):
                raise error
        if path.startswith("/issues/"):
            return self.issue
        if path == "/pulls":
            return self.prs
        assert path.startswith("/commits/")
        return {"state": "failure", "statuses": self.checks}  # the combined state is red for the gate alone

    async def close(self):
        pass


def make(gitea):
    return OfficeTicketInfoSkill(gitea, now=lambda: NOW), SkillContext()


async def ask(gitea, said="what is ticket 1702"):
    skill, ctx = make(gitea)
    request = skill.match(said)
    assert request is not None
    return await skill.run(ctx, request)
