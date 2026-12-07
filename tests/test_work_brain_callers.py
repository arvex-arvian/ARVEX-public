"""Background drafts on the work brain, spoken drafts in the ledger (#965). Fakes only: no key, no Claude Code."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from arvex import summaries as sm
from arvex import usage, workbrain
from arvex.shop import ShopStore, buyers, listing, load_ideas
from arvex.skills import SkillContext, run_skill
from arvex.skills.shop import ShopSkill
from arvex.skills.shorts import ShortsSkill
from arvex.skills.youtube_ideas import YoutubeIdeasSkill


class FakeWork:
    def __init__(self, text=None, on=True):
        self.text, self.on, self.calls = text, on, []

    def max_on(self):
        return self.on

    async def try_max(self, prompt, *, system=""):
        self.calls.append((system, prompt))
        return self.text


def fake_brain(text="API TEXT", delay=0.0):
    calls = []

    async def create(**kw):
        calls.append(kw)
        await asyncio.sleep(delay)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))

    brain = SimpleNamespace(model="claude-sonnet-5-5",
                            client=SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
    return brain, calls


async def ledger_lines():
    await usage.ledger.flush()
    path = usage.ledger.path
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def shop(tmp_path):
    return ShopSkill(store=ShopStore(tmp_path / "shop"), ideas=load_ideas())


@pytest.mark.parametrize("what,tokens,api_timeout", [("Listing", 600, listing.DRAFT_TIMEOUT),
                                                     ("Buyer reply", buyers.MAX_TOKENS, buyers.DRAFT_TIMEOUT)])
async def test_the_max_route_returns_the_draft_and_skips_the_api(shop, what, tokens, api_timeout):
    work = FakeWork("MAX TEXT")
    workbrain.set_work_brain(work)
    brain, calls = fake_brain()
    generate = shop._brain_generate(SkillContext(assistant=SimpleNamespace(brain=brain)), tokens, what, api_timeout)
    assert await generate("SYS", "facts") == "MAX TEXT"
    assert work.calls == [("SYS", "facts")] and calls == []
    assert shop._draft_timeout(api_timeout) == workbrain.LOCK_WAIT + workbrain.TIMEOUT + api_timeout
    assert await ledger_lines() == []  # the work brain records its own max line


@pytest.mark.parametrize("what,tokens,api_timeout", [("Listing", 600, listing.DRAFT_TIMEOUT),
                                                     ("Buyer reply", buyers.MAX_TOKENS, buyers.DRAFT_TIMEOUT)])
async def test_a_max_fallback_uses_todays_api_call_and_counts_it_as_work(shop, what, tokens, api_timeout):
    workbrain.set_work_brain(FakeWork(None))
    brain, calls = fake_brain()
    generate = shop._brain_generate(SkillContext(assistant=SimpleNamespace(brain=brain)), tokens, what, api_timeout)
    assert await generate("SYS", "facts") == "API TEXT"
    assert calls[0]["max_tokens"] == tokens and calls[0]["model"] == "claude-sonnet-5-5"
    [line] = await ledger_lines()
    assert (line["source"], line["kind"]) == ("api", "work")


async def test_max_off_keeps_todays_timeouts_and_the_api_leg_keeps_its_own(shop):
    workbrain.set_work_brain(FakeWork(None, on=False))
    assert shop._draft_timeout(listing.DRAFT_TIMEOUT) == listing.DRAFT_TIMEOUT
    workbrain.set_work_brain(None)
    assert shop._draft_timeout(buyers.DRAFT_TIMEOUT) == buyers.DRAFT_TIMEOUT
    workbrain.set_work_brain(FakeWork(None))
    brain, _ = fake_brain(delay=5)
    generate = shop._brain_generate(SkillContext(assistant=SimpleNamespace(brain=brain)), api_timeout=0.05)
    with pytest.raises(asyncio.TimeoutError):
        await generate("SYS", "facts")
    workbrain.set_work_brain(None)
    assert shop._brain_generate(SkillContext(assistant=SimpleNamespace(brain=None))) is None


async def test_a_buyer_reply_falls_back_to_the_template_when_both_fail(shop):
    workbrain.set_work_brain(FakeWork(None))
    generate = shop._brain_generate(SkillContext(assistant=SimpleNamespace(brain=None)))
    facts = listing.Facts("budget", "Budget Planner", "Plan your month.", ["Tabs"], 9.0)
    assert await buyers.write_body(facts, "How do I open it?", generate) == buyers.template_body(facts)


async def test_shorts_scripts_are_counted_as_api_work():
    brain, _ = fake_brain()
    ctx = SkillContext(settings=SimpleNamespace(user_name="Dilshan"), assistant=SimpleNamespace(brain=brain))
    draft = ShortsSkill()._client_draft(ctx)
    assert await draft("a prompt") == "API TEXT"
    [line] = await ledger_lines()
    assert (line["source"], line["kind"], line["model"]) == ("api", "work", "claude-sonnet-5-5")


async def test_youtube_ideas_are_counted_as_api_work(tmp_path):
    five = json.dumps([{"title": f"Idea {n}", "angle": "a", "why": "b"} for n in range(5)])
    brain, _ = fake_brain(five)
    skill = YoutubeIdeasSkill(sources=[], path=tmp_path / "ideas.json")
    [p async for p in run_skill(skill, SkillContext(assistant=SimpleNamespace(brain=brain)), ("suggest", None))]
    lines = await ledger_lines()
    assert lines and all((x["source"], x["kind"]) == ("api", "work") for x in lines)


async def test_chat_notes_are_counted_and_a_ledger_failure_is_ignored(monkeypatch):
    brain, _ = fake_brain("a note")
    summariser = sm.Summariser(brain.client, store=None, model="claude-haiku-5-5")
    assert await summariser._call("some chat") == "a note"
    [line] = await ledger_lines()
    assert (line["source"], line["kind"], line["model"]) == ("api", "work", "claude-haiku-5-5")

    def broken(entry):
        raise OSError("disk full")

    monkeypatch.setattr(usage.ledger, "_write", broken)
    assert await summariser._call("more chat") == "a note"
    await usage.ledger.flush()
