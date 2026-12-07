"""PeoplePerHour offers by voice (#1077): routing, which is next, marking, and every reason not to fill."""

from __future__ import annotations

import json

import pytest

from arvex.skills.browser_sitelist import browser_sites, find_site
from arvex.tools import Tier

from .browser_fakes import FakePage
from .pph_fakes import STEP_ONE, TODAY, build
from .pph_fakes import ask as say


def save(skill, next_day, last=None):
    skill.progress_file.parent.mkdir(parents=True, exist_ok=True)
    skill.progress_file.write_text(json.dumps({"next_day": next_day, "last_filled": last}), encoding="utf-8")


@pytest.mark.parametrize("text, kind", [
    ("Post today's PeoplePerHour offer.", "post"), ("ARVEX, post today's People Per Hour offer", "post"),
    ("fill in today's People Per Hour offer", "post"), ("do today's PPH offer", "post"),
    ("post today's P.P.H. offer", "post"),
    ("Which PeoplePerHour offer is next?", "next"), ("what's the next PPH offer", "next"),
    ("Mark the PeoplePerHour offer as published.", "mark"), ("I've published the People Per Hour offer", "mark"),
    ("publish the People Per Hour offer", "publish"), ("press publish on People Per Hour", "publish"),
    ("read me today's offer", "read"), ("read me the People Per Hour offer", "read"),
])
def test_phrases(tmp_path, text, kind):
    assert build(tmp_path)[0].match(text) == kind


@pytest.mark.parametrize("text", [
    "how are the new shops doing?", "what is PeoplePerHour?", "read me the People Per Hour message",
    "any new PeoplePerHour messages?", "what fee does People Per Hour take?", "open People Per Hour",
    "post a message on People Per Hour", "People Per Hour", "which Legiit service is next?",
    "open People Per Hour in your browser",
])
def test_must_not_trigger(tmp_path, text):
    assert build(tmp_path)[0].match(text) is None


def test_tiers(tmp_path):
    skill = build(tmp_path)[0]
    assert skill.tier_for("post") is Tier.CONFIRM and skill.tier_for("mark") is Tier.CONFIRM
    assert all(skill.tier_for(k) is Tier.SAFE for k in ("next", "publish", "read"))


def test_the_site_is_opt_in_and_known_by_its_spoken_names():
    assert "pph" not in browser_sites("")
    sites = browser_sites("pph")
    assert sites["pph"].name == "People Per Hour" and sites["pph"].owns("https://www.peopleperhour.com/offer")
    for spoken in ("PeoplePerHour", "people per hour", "PPH", "P.P.H."):
        assert find_site(spoken, sites).key == "pph", spoken


# Next and mark (no browser)


async def test_next_names_day_price_and_delivery(tmp_path):
    skill, ctx, *_ = build(tmp_path)
    assert await say(skill, ctx, "which PPH offer is next") == (
        "Next is Day 1, the GitHub Actions offer, at 150 dollars with 4 days' delivery.")
    save(skill, 3)
    assert await say(skill, ctx, "which PPH offer is next") == (
        "Next is Day 3, the Kubernetes offer, at 200 dollars with 5 days' delivery.")


async def test_mark_moves_on_only_after_a_fill(tmp_path):
    skill, ctx, *_ = build(tmp_path)
    assert await say(skill, ctx, "mark the PPH offer as published") == (
        "I haven't filled in Day 1 yet, so there's nothing to mark. Say post today's People Per Hour offer first.")
    assert not skill.progress_file.exists()
    save(skill, 3, "2026-12-02")
    assert await say(skill, ctx, "mark the PPH offer as published") == (
        "Marked Day 3 as published. Tomorrow's is Day 4, the AI deploy offer.")
    assert json.loads(skill.progress_file.read_text(encoding="utf-8")) == {"next_day": 4, "last_filled": "2026-12-02"}


async def test_a_second_mark_without_a_fill_skips_no_day(tmp_path):
    skill, ctx, *_ = build(tmp_path)
    save(skill, 3, "2026-12-02")
    await say(skill, ctx, "mark the PPH offer as published")
    assert await say(skill, ctx, "mark the PPH offer as published") == (
        "I've already marked the last one I filled in, and I haven't filled in Day 4 yet. "
        "Say post today's People Per Hour offer first.")
    assert json.loads(skill.progress_file.read_text(encoding="utf-8"))["next_day"] == 4
    save(skill, 4, TODAY.isoformat())  # Day 4 filled since: marking it is fine again
    assert await say(skill, ctx, "mark the PPH offer as published") == (
        "Marked Day 4 as published. Tomorrow's is Day 5, the Azure migration offer.")


async def test_after_day_seven_everything_is_done(tmp_path):
    skill, ctx, _, page, _ = build(tmp_path)
    save(skill, 7, "2026-12-02")
    assert await say(skill, ctx, "mark the PPH offer as published") == "Marked Day 7 as published. That's all 7 done."
    done = "All 7 People Per Hour offers are done. There's nothing left to post."
    for text in ("post today's PPH offer", "which PPH offer is next", "mark the PPH offer as published"):
        assert await say(skill, ctx, text) == done, text
    assert page.actions == []


async def test_publish_and_read_are_refused_without_touching_anything(tmp_path):
    skill, ctx, _, page, _ = build(tmp_path)
    assert await say(skill, ctx, "publish the PPH offer") == (
        "Publishing is yours to press. Once you have, say mark the People Per Hour offer as published.")
    assert await say(skill, ctx, "read me today's offer") == (
        "It's in the offers file. I'll type it in for you rather than read it out.")
    assert page.actions == [] and not skill.progress_file.exists()


# Not ready: one line, nothing typed


async def test_not_on_the_browser_list_opens_nothing(tmp_path):
    from .pph_fakes import GITHUB

    skill, ctx, _, page, _ = build(tmp_path, sites=(GITHUB,))
    assert await say(skill, ctx, "post today's PPH offer") == (
        "People Per Hour isn't on my browser list yet. Add it in my settings on the PC, then sign in there in my "
        "Chrome window.")
    assert page.actions == []


async def test_no_browser_or_paused_tools_open_nothing(tmp_path):
    skill, ctx, _, page, _ = build(tmp_path, skills=False)
    assert await say(skill, ctx, "post today's PPH offer") == "My browser isn't running, so I can't fill in the offer."
    skill, ctx, _, page, _ = build(tmp_path, paused=True)
    assert await say(skill, ctx, "post today's PPH offer") == "My tools are paused, so I've left it alone."
    assert page.actions == []


@pytest.mark.parametrize("page", [
    FakePage(fields=[{"label": "Email"}, {"label": "Password", "kind": "password"}], buttons=[{"name": "Log in"}]),
    FakePage(**STEP_ONE),
])
async def test_signed_out_types_nothing(tmp_path, page):
    if not any(f.get("kind") == "password" for f in page.fields):
        page.redirect = "https://www.peopleperhour.com/login?next=/offer/new"
    skill, ctx, *_ = build(tmp_path, page=page)
    assert (await say(skill, ctx, "post today's PPH offer")).endswith(
        "You're not signed in to People Per Hour in my Chrome window. Sign in there, then ask me again.")
    assert [a[0] for a in page.actions] == ["goto"] and not skill.progress_file.exists()


async def test_no_offer_form_on_the_page_types_nothing(tmp_path):
    page = FakePage(fields=[{"label": "Search freelancers"}], buttons=[{"name": "Search"}])
    skill, ctx, *_ = build(tmp_path, page=page)
    assert (await say(skill, ctx, "post today's PPH offer")).endswith(
        "I can't see the new offer form. Open it on People Per Hour in my Chrome window, then ask me again.")
    assert [a[0] for a in page.actions] == ["goto"]


async def test_already_filled_today_names_no_day(tmp_path):
    skill, ctx, _, page, _ = build(tmp_path)
    save(skill, 3, TODAY.isoformat())  # Day 3 filled today and not marked, or Day 2 filled and marked today
    assert await say(skill, ctx, "post today's PPH offer") == (
        "I've already filled in an offer today, so the next one waits until tomorrow. Once you've published it, "
        "say mark the People Per Hour offer as published.")
    assert page.actions == []


async def test_a_broken_offers_file_is_one_line(tmp_path):
    skill, ctx, _, page, _ = build(tmp_path)
    skill.offers_file = tmp_path / "missing.md"
    for text in ("post today's PPH offer", "which PPH offer is next"):
        assert await say(skill, ctx, text) == "I can't read the offers file, so I've left it."
    assert page.actions == []
