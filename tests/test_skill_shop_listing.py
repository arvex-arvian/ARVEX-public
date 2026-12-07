"""The listing voice commands (#864), with a fake job manager, notifier, screens and Claude: no network, no Pillow."""

import json
import sys
from types import SimpleNamespace

import pytest

from arvex.hub import UIHub
from arvex.jobs import TooManyJobs
from arvex.pause import ToolsPaused
from arvex.shop import ShopStore, listing, load_ideas
from arvex.shop.ideas import BUDGET_ID
from arvex.skills import SkillContext
from arvex.skills.shop import ShopSkill


class FakeJobs:
    def __init__(self, error=None):
        self.error = error
        self.started = []

    def running(self):
        return [SimpleNamespace(label=label) for label, _ in self.started]

    def start_task(self, label, func):
        if self.error:
            raise self.error
        self.started.append((label, func))
        return "job1"


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, urgency=None):
        self.said.append(text)


def fake_covers(monkeypatch, fail=False):
    def make_covers(item, facts, folder):
        if fail:
            raise OSError("disk full")
        for name in listing.IMAGES.values():
            (folder / name).write_bytes(b"png")

    monkeypatch.setitem(sys.modules, "arvex.shop.covers", SimpleNamespace(make_covers=make_covers))


@pytest.fixture
def store(tmp_path):
    s = ShopStore(tmp_path / "shop")
    s.write_state(BUDGET_ID, status="checked", made_at="2026-03-01T10:00:00")
    return s


def make_ctx(screens=True, jobs=None, notifier=None, hub=None):
    black = [SimpleNamespace(number=3)] if screens else []
    assistant = SimpleNamespace(jobs=jobs, screens=SimpleNamespace(on=screens, plan=SimpleNamespace(black=black)))
    return SkillContext(assistant=assistant, notifier=notifier, hub=hub if hub is not None else UIHub())


def make_skill(store, ctx, generate=None):
    skill = ShopSkill(store=store, ideas=load_ideas(), generate=generate)
    skill.setup(ctx)
    return skill


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


async def write(skill, ctx, jobs, notifier, text="write the listing"):
    first = await say(skill, ctx, text)
    assert jobs.started
    await jobs.started[-1][1]()
    return first, notifier.said[-1]


async def claude_ok(system, user):
    return json.dumps({"title": "Monthly Budget Planner - Excel Template",
                       "intro": "Plan your month in one place. See where the money goes.",
                       "tags": ["budget", "excel", "planner", "template", "money", "finance", "home", "monthly"]})


# --- matching ---

@pytest.mark.parametrize("text, expected", [
    ("ARVEX, write the listing", ("write", None)),
    ("write the listing for the budget planner", ("write", "budget planner")),
    ("make the listing for the budget planner", ("write", "budget planner")),
    ("please draft a listing", ("write", None)),
    ("show me the cover", ("show", None)),
    ("show the covers", ("show", None)),
    ("show me the listing images", ("show", None)),
    ("toggle the cover", ("toggle", None)),
    ("hide the cover", ("hide", None)),
    ("hide the covers", ("hide", None)),
    ("read me the listing", ("read", None)),
])
def test_phrases(store, text, expected):
    assert make_skill(store, make_ctx()).match(text) == expected


@pytest.mark.parametrize("text", [
    "what is a listing", "write a poem", "show me the weather", "cover me", "read me the news", "close that",
    "make the budget planner", "hide the sun",
])
def test_other_phrases_are_not_taken(store, text):
    skill = make_skill(store, make_ctx())
    request = skill.match(text)
    assert request is None or request[0] in ("make", "savings") and text.startswith("make")


def test_close_that_belongs_to_the_covers_only_while_they_are_shown(store):
    hub = UIHub()
    skill = make_skill(store, make_ctx(hub=hub))
    assert skill.match("close that") is None
    hub.shop_view = {"screen": 3}
    assert skill.match("close that") == ("hide", None)


# --- writing ---

async def test_writing_the_listing(store, monkeypatch):
    fake_covers(monkeypatch)
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(jobs=jobs, notifier=notifier)
    first, said = await write(make_skill(store, ctx, claude_ok), ctx, jobs, notifier)
    assert first == "Writing the listing for the budget planner."
    assert said == "Listing's ready: Budget planner, eight tags. Covers are on the side screen."
    folder = store.product_dir(BUDGET_ID) / "listing"
    assert json.loads((folder / "listing.json").read_text("utf-8"))["source"] == "claude"
    assert (folder / "listing.md").is_file() and (folder / "cover.png").is_file()
    view = ctx.hub.shop_view
    assert view["screen"] == 3 and view["images"] == ["cover", "thumbnail", "preview"] and view["v"]
    assert ctx.hub.shop_dir == folder and ctx.hub.shop_root == store.root


async def test_a_new_draft_changes_the_cache_buster(store, monkeypatch):
    fake_covers(monkeypatch)
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(jobs=jobs, notifier=notifier)
    skill = make_skill(store, ctx, claude_ok)
    await write(skill, ctx, jobs, notifier)
    first = ctx.hub.shop_view["v"]
    jobs.started.clear()
    await write(skill, ctx, jobs, notifier)
    assert ctx.hub.shop_view["v"] != first


@pytest.mark.parametrize("generate", [None, "boom"])
async def test_without_claude_the_template_still_works(store, monkeypatch, generate):
    fake_covers(monkeypatch)

    async def boom(system, user):
        raise ConnectionError("offline")

    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(jobs=jobs, notifier=notifier)
    _, said = await write(make_skill(store, ctx, boom if generate else None), ctx, jobs, notifier)
    assert said.startswith("Listing's ready: Budget planner,") and "plain template" in said
    data = json.loads((store.product_dir(BUDGET_ID) / "listing" / "listing.json").read_text("utf-8"))
    assert data["source"] == "template" and 3 <= len(data["tags"]) <= 10


async def test_side_screens_off_names_the_folder(store, monkeypatch):
    fake_covers(monkeypatch)
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(screens=False, jobs=jobs, notifier=notifier)
    _, said = await write(make_skill(store, ctx, claude_ok), ctx, jobs, notifier)
    assert "The covers are in data, shop, excel budget planner, listing." in said
    assert ctx.hub.shop_view is None


async def test_unchecked_product_writes_nothing(store):
    store.write_state(BUDGET_ID, status="failed")
    jobs = FakeJobs()
    ctx = make_ctx(jobs=jobs)
    said = await say(make_skill(store, ctx), ctx, "write the listing")
    assert said == "The budget planner hasn't passed its checks yet."
    assert not jobs.started and not (store.product_dir(BUDGET_ID) / "listing").exists()


async def test_nothing_made_yet(tmp_path):
    empty = ShopStore(tmp_path / "empty")
    ctx = make_ctx(jobs=FakeJobs())
    said = await say(make_skill(empty, ctx), ctx, "write the listing")
    assert said == "There's nothing to list yet. Say 'make the budget planner' first."


async def test_unknown_product_name(store):
    ctx = make_ctx(jobs=FakeJobs())
    said = await say(make_skill(store, ctx), ctx, "write the listing for the wedding florist")
    assert said == "I don't have a product called that."


async def test_a_named_product_is_used(store, monkeypatch):
    store.write_state("newer-thing", status="checked", made_at="2027-01-01T00:00:00")
    jobs = FakeJobs()
    ctx = make_ctx(jobs=jobs)
    said = await say(make_skill(store, ctx), ctx, "write the listing for the budget planner")
    assert said == "Writing the listing for the budget planner."


async def test_without_a_name_the_most_recent_product_is_used(store):
    store.write_state(BUDGET_ID, status="checked", made_at="2026-03-01T10:00:00")
    store.write_state("newer-thing", status="making", made_at="2027-01-01T00:00:00")
    ctx = make_ctx(jobs=FakeJobs())
    said = await say(make_skill(store, ctx), ctx, "write the listing")
    assert said == "The newer thing hasn't passed its checks yet."  # the newest is not checked: nothing is written


@pytest.mark.parametrize("error, line", [(ToolsPaused(), "Tools are paused, so I can't start that."),
                                          (TooManyJobs(), "I'm too busy with other jobs to start that.")])
async def test_job_refusals_are_spoken(store, error, line):
    ctx = make_ctx(jobs=FakeJobs(error))
    assert await say(make_skill(store, ctx), ctx, "write the listing") == line


async def test_no_job_manager(store):
    ctx = make_ctx(jobs=None)
    assert await say(make_skill(store, ctx), ctx, "write the listing") == "I can't run jobs right now."


async def test_already_writing(store):
    jobs = FakeJobs()
    ctx = make_ctx(jobs=jobs)
    skill = make_skill(store, ctx)
    await say(skill, ctx, "write the listing")
    assert await say(skill, ctx, "write the listing") == "Already on it."
    assert len(jobs.started) == 1


async def test_a_failing_write_is_announced_and_leaves_no_listing(store, monkeypatch):
    fake_covers(monkeypatch, fail=True)
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(jobs=jobs, notifier=notifier)
    _, said = await write(make_skill(store, ctx, claude_ok), ctx, jobs, notifier)
    assert said == "I couldn't write the listing for the budget planner."
    assert not (store.product_dir(BUDGET_ID) / "listing").exists()
    assert ctx.hub.shop_view is None


# --- show, hide, read ---

async def written(store, monkeypatch, screens=True):
    fake_covers(monkeypatch)
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(screens=screens, jobs=jobs, notifier=notifier)
    skill = make_skill(store, ctx, claude_ok)
    await write(skill, ctx, jobs, notifier)
    return skill, ctx


async def test_show_and_hide_the_cover(store, monkeypatch):
    skill, ctx = await written(store, monkeypatch)
    assert await say(skill, ctx, "hide the cover") == "Done."
    assert ctx.hub.shop_view is None and ctx.hub.shop_dir is None and ctx.hub.shop_root is None
    assert await say(skill, ctx, "show me the cover") == "Here are the covers."
    assert ctx.hub.shop_view["screen"] == 3
    assert ctx.hub.shop_dir == store.product_dir(BUDGET_ID) / "listing"
    assert await say(skill, ctx, "close that") == "Done."
    assert ctx.hub.shop_view is None


async def test_toggle(store, monkeypatch):
    skill, ctx = await written(store, monkeypatch)
    assert await say(skill, ctx, "toggle the cover") == "Done."
    assert await say(skill, ctx, "toggle the cover") == "Here are the covers."
    assert ctx.hub.shop_view is not None


async def test_show_with_side_screens_off_names_the_folder(store, monkeypatch):
    skill, ctx = await written(store, monkeypatch, screens=False)
    assert await say(skill, ctx, "show me the cover") == "They're in data, shop, excel budget planner, listing."
    assert ctx.hub.shop_view is None


async def test_show_before_a_listing_exists(store):
    ctx = make_ctx()
    said = await say(make_skill(store, ctx), ctx, "show me the cover")
    assert said == "There's no listing for the budget planner yet. Say 'write the listing' first."
    assert ctx.hub.shop_view is None


async def test_show_with_nothing_made(tmp_path):
    ctx = make_ctx()
    said = await say(make_skill(ShopStore(tmp_path / "e"), ctx), ctx, "show me the cover")
    assert said == "There's nothing to list yet. Say 'make the budget planner' first."


async def test_hide_when_nothing_is_shown(store):
    ctx = make_ctx()
    assert await say(make_skill(store, ctx), ctx, "hide the cover") == "The covers aren't on the screen."


async def test_a_listing_with_missing_images_is_not_shown(store, monkeypatch):
    skill, ctx = await written(store, monkeypatch)
    await say(skill, ctx, "hide the cover")
    (store.product_dir(BUDGET_ID) / "listing" / "cover.png").unlink()
    said = await say(skill, ctx, "show me the cover")
    assert said.startswith("There's no listing") and ctx.hub.shop_view is None


async def test_reading_the_listing(store, monkeypatch):
    skill, ctx = await written(store, monkeypatch)
    said = await say(skill, ctx, "read me the listing")
    assert said == "Monthly Budget Planner - Excel Template. Plan your month in one place."


async def test_reading_without_a_listing(store):
    ctx = make_ctx()
    said = await say(make_skill(store, ctx), ctx, "read me the listing")
    assert said.startswith("There's no listing for the budget planner")


# --- the brain's client ---

async def test_the_brain_client_gets_only_the_facts(store, monkeypatch):
    fake_covers(monkeypatch)
    calls = []

    class Messages:
        async def create(self, **kwargs):
            calls.append(kwargs)
            text = await claude_ok("", "")
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                                   usage=SimpleNamespace(input_tokens=10, output_tokens=5))

    brain = SimpleNamespace(model="m", client=SimpleNamespace(beta=SimpleNamespace(messages=Messages())))
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = make_ctx(jobs=jobs, notifier=notifier)
    ctx.assistant.brain = brain
    await write(make_skill(store, ctx), ctx, jobs, notifier)
    (call,) = calls
    assert call["model"] == "m" and call["max_tokens"] == 600 and "tools" not in call
    assert call["system"] == listing.SYSTEM
    assert json.loads(call["messages"][0]["content"])["product"] == "Monthly Budget Planner (Excel)"
    assert "Claude" not in notifier.said[-1] and "plain template" not in notifier.said[-1]
