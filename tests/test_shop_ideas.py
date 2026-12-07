"""The checked-in shop ideas list (#862): shape, unique ids, prices. No network."""

import json
import re
from pathlib import Path

import pytest

IDEAS_PATH = Path(__file__).resolve().parent.parent / "docs" / "product" / "shop-ideas.json"
FIELDS = {"id", "title", "type", "one_line", "price_usd", "effort", "status"}
TYPES = {"excel", "notion", "pdf", "prompt-pack"}
EFFORTS = {"S", "M", "L"}


@pytest.fixture(scope="module")
def ideas():
    return json.loads(IDEAS_PATH.read_text(encoding="utf-8"))


def test_exactly_ten_ideas(ideas):
    assert isinstance(ideas, list)
    assert len(ideas) == 10


def test_every_idea_has_exactly_the_fields(ideas):
    for idea in ideas:
        assert set(idea) == FIELDS, idea.get("id")


def test_ids_are_unique_kebab_case(ideas):
    ids = [i["id"] for i in ideas]
    assert len(set(ids)) == len(ids)
    for one in ids:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", one), one


def test_prices_are_above_zero(ideas):
    for idea in ideas:
        price = idea["price_usd"]
        assert isinstance(price, (int, float)) and not isinstance(price, bool), idea["id"]
        assert price > 0, idea["id"]


def test_type_effort_and_status_are_allowed_values(ideas):
    for idea in ideas:
        assert idea["type"] in TYPES, idea["id"]
        assert idea["effort"] in EFFORTS, idea["id"]
        assert idea["status"] == "idea", idea["id"]


def test_text_fields_are_not_empty(ideas):
    for idea in ideas:
        assert idea["title"].strip() and idea["one_line"].strip(), idea["id"]


def test_required_starter_products_are_listed(ideas):
    ids = {i["id"] for i in ideas}
    assert {"excel-budget-planner", "job-hunt-tracker", "build-your-own-ai-assistant-guide"} <= ids
    assert any(i["type"] == "prompt-pack" for i in ideas)
