"""The PeoplePerHour offers file and the progress file (#1077): the real files, broken links, a broken state."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from arvex.freelance import pph_progress
from arvex.freelance.pph_offers import OFFERS_FILE, OfferFileError, parse_offers, slug

ROW = "| Day 1 | A title | [Service A]({link}) | US$90 | 3 days | [cover-a.png](covers/cover-a.png) |\n"
SECTION = "## Service A: Do a thing\n\n**Title**\n\nA title\n\n**Description**\n\nFirst.\n\nSecond.\n\n" \
          "**Deliverables**\n- One\n- Two\n\n**Packages**\n\n| x |\n"


def write_kit(root, link="texts.md#service-a-do-a-thing", section=SECTION):
    (root / "offers").mkdir(parents=True)
    (root / "texts.md").write_text(section, encoding="utf-8")
    path = root / "offers" / "offers.md"
    path.write_text("| Day | Offer title |\n| --- | --- |\n" + ROW.format(link="../" + link), encoding="utf-8")
    return path


def test_the_real_file_has_seven_offers_in_day_order():
    offers = parse_offers(OFFERS_FILE)
    assert [o.day for o in offers] == [1, 2, 3, 4, 5, 6, 7]
    assert [o.short for o in offers][:3] == ["GitHub Actions", "Docker", "Kubernetes"]
    for o in offers:
        assert o.title and o.description and o.deliverables, o.day
        assert o.price_usd > 0 and o.delivery_days > 0, o.day
        assert o.cover.endswith(".png") and "/" not in o.cover, o.day
        assert "**" not in o.description and "Packages" not in o.description, o.day
    day3 = offers[2]
    assert (day3.title, day3.price_usd, day3.delivery_days) == (
        "Kubernetes on Azure AKS: set up and deploy your app", 200, 5)
    assert offers[0].price_usd == 150 and offers[0].delivery_days == 4  # the table's price, not Contra's
    assert day3.cover == "fiverr-gigC-kubernetes-aks.png"


def test_the_description_comes_from_the_linked_section(tmp_path):
    offers = parse_offers(write_kit(tmp_path), allowed=tmp_path)
    assert offers[0].description == "First.\n\nSecond."
    assert offers[0].deliverables == ("One", "Two")
    assert (offers[0].price_usd, offers[0].delivery_days, offers[0].cover) == (90, 3, "cover-a.png")


def test_a_broken_anchor_says_which_day_and_which_section(tmp_path):
    path = write_kit(tmp_path, link="texts.md#service-z-gone")
    with pytest.raises(OfferFileError, match=r"Day 1: no section #service-z-gone in texts\.md"):
        parse_offers(path, allowed=tmp_path)


def test_a_link_outside_the_requests_folder_is_refused(tmp_path):
    inside = tmp_path / "inside"
    path = write_kit(inside)
    (tmp_path / "secret.md").write_text(SECTION, encoding="utf-8")
    path.write_text(ROW.format(link="../../secret.md#service-a-do-a-thing"), encoding="utf-8")
    with pytest.raises(OfferFileError, match="outside"):
        parse_offers(path, allowed=inside)


def test_a_missing_file_or_empty_description_is_a_clear_error(tmp_path):
    with pytest.raises(OfferFileError, match="can't be read"):
        parse_offers(tmp_path / "nope.md", allowed=tmp_path)
    path = write_kit(tmp_path, section=SECTION.replace("First.\n\nSecond.", ""))
    with pytest.raises(OfferFileError, match="Day 1: the title or the description"):
        parse_offers(path, allowed=tmp_path)


def test_slug_is_github_style():
    assert slug("Service A: GitHub Actions CI/CD pipeline") == "service-a-github-actions-cicd-pipeline"
    assert slug("Service E: Move your app to Azure") == "service-e-move-your-app-to-azure"


# Progress


def test_progress_starts_at_day_one_when_missing_or_broken(tmp_path):
    path = tmp_path / "pph" / "progress.json"
    assert pph_progress.load(path) == pph_progress.Progress(1, None)
    path.parent.mkdir()
    for bad in ("{not json", "[]", '{"next_day": "x", "last_filled": "yesterday"}', '{"next_day": 0}'):
        path.write_text(bad, encoding="utf-8")
        assert pph_progress.load(path) == pph_progress.Progress(1, None), bad


def test_progress_holds_only_the_day_and_the_date(tmp_path):
    path = tmp_path / "pph" / "progress.json"
    today = dt.date(2026, 12, 3)
    pph_progress.save(pph_progress.Progress(3, None).filled(today), path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"next_day": 3, "last_filled": "2026-12-03"}
    loaded = pph_progress.load(path)
    assert loaded.filled_today(today) and not loaded.filled_today(today + dt.timedelta(days=1))
    assert loaded.published() == pph_progress.Progress(4, today)
