"""The listing text, its limits and its files (#864). No network, no Claude, no Pillow needed."""

import asyncio
import json

import pytest

from arvex.shop import ShopStore, listing, load_ideas
from arvex.shop.ideas import BUDGET_ID, GUIDE_ID

IDEAS = {i.id: i for i in load_ideas()}


@pytest.fixture
def store(tmp_path):
    return ShopStore(tmp_path / "shop")


@pytest.fixture
def facts():
    return listing.Facts("excel-budget-planner", "Monthly Budget Planner (Excel)", "A one-workbook monthly budget.",
                         ["Budget sheet", "Savings sheet"], 9.0, "EXCEL TEMPLATE")


def good(**over):
    raw = {"title": "Monthly Budget Planner - Excel Template", "intro": "Plan your month in one sheet. " * 6,
           "tags": ["budget", "excel", "planner", "template", "money", "finance"], "source": "claude"}
    return {**raw, **over}


def check_limits(item: listing.Listing) -> None:
    assert 1 <= len(item.title) <= 80
    assert 300 <= len(item.description) <= 2000
    assert 3 <= len(item.tags) <= 10
    assert len(set(item.tags)) == len(item.tags)
    assert all(t == t.lower() and 0 < len(t) <= 20 for t in item.tags)


def drafted(facts, **over):
    return listing.enforce(good(**over), facts)


# --- facts ---

def test_facts_come_from_the_built_file(store):
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    from arvex.shop import make_product

    make_product(IDEAS[BUDGET_ID], store)
    f = listing.product_facts(BUDGET_ID, store)
    assert f.features == ["Budget sheet"]
    assert f.price_usd == 9 and f.kind == "EXCEL TEMPLATE"


def test_facts_of_the_guide_are_its_section_titles(store):
    pytest.importorskip("docx")
    f = listing.product_facts(GUIDE_ID, store)
    assert "Install Python" in f.features and f.kind == "PDF GUIDE"


# --- limits, with hostile input ---

def test_good_draft_passes_through(facts):
    item = drafted(facts)
    check_limits(item)
    assert item.title == "Monthly Budget Planner - Excel Template" and item.source == "claude"
    assert item.tags[:2] == ["budget", "excel"]


def test_title_of_84_characters_is_cut_at_a_word(facts):
    item = drafted(facts, title="word " * 17)
    check_limits(item)
    assert len(item.title) <= 80 and not item.title.endswith(" ") and item.title.split()[-1] == "word"


def test_one_unbroken_title_word_is_cut_hard(facts):
    assert len(drafted(facts, title="x" * 200).title) <= 80


@pytest.mark.parametrize("title", ["", "   ", None, 7, ["a"]])
def test_empty_or_wrong_title_uses_the_products_own(facts, title):
    assert drafted(facts, title=title).title == "Monthly Budget Planner (Excel)"


def test_tags_are_cleaned_deduplicated_and_capped(facts):
    tags = ["Excel", "excel", " EXCEL ", "x" * 25, "Budget!", "a/b", 5, None, "", *[f"tag{i}" for i in range(20)]]
    item = drafted(facts, tags=tags)
    check_limits(item)
    assert item.tags.count("excel") == 1 and "budget" in item.tags and "a b" in item.tags
    assert len(item.tags) == 10


@pytest.mark.parametrize("tags", [None, [], "excel", ["x" * 30], {"a": 1}])
def test_too_few_tags_are_topped_up(facts, tags):
    check_limits(drafted(facts, tags=tags))


def test_long_intro_is_shortened_at_a_sentence(facts):
    item = drafted(facts, intro="A fine sentence here. " * 200)
    check_limits(item)
    assert item.description.startswith("A fine sentence here.")
    assert "What's inside:\n- Budget sheet\n- Savings sheet" in item.description
    assert item.description.endswith(listing.AI_NOTE)


def test_long_single_sentence_is_still_cut(facts):
    check_limits(drafted(facts, intro="word " * 1000))


def test_short_intro_is_topped_up_from_the_template(facts):
    item = drafted(facts, intro="Short.")
    check_limits(item)
    assert item.description.startswith("Short.")


@pytest.mark.parametrize("raw", [{}, None, "text", {"intro": ""}, {"title": 3, "intro": 4, "tags": 5}])
def test_garbage_gives_a_valid_listing(facts, raw):
    item = listing.enforce(raw, facts)
    check_limits(item)
    assert item.source == "template"


def test_product_without_any_facts_still_meets_the_limits():
    item = listing.enforce({}, listing.Facts("x", "", "", [], None, ""))
    check_limits(item)
    assert item.price_usd is None


def test_every_bullet_is_a_real_feature(facts):
    item = drafted(facts, intro="It has a Tax sheet and a Crypto tab. " * 10)
    bullets = [x[2:] for x in item.description.splitlines() if x.startswith("- ")]
    assert bullets == facts.features


def test_many_features_are_capped_and_still_fit():
    big = listing.Facts("g", "Guide", "One line.", [f"Section number {i} with a long name here" for i in range(40)],
                        None, "PDF GUIDE")
    item = listing.enforce(good(intro="Intro. " * 50), big)
    check_limits(item)
    assert item.description.count("\n- ") == listing.MAX_BULLETS


# --- the draft ---

def test_claude_draft_is_used(facts):
    seen = {}

    async def generate(system, user):
        seen["user"] = user
        return 'Sure! ```json\n{"title": "T", "intro": "Hello there.", "tags": ["a", "b", "c"]}\n```'

    raw = asyncio.run(listing.draft_text(facts, generate))
    assert raw == {"title": "T", "intro": "Hello there.", "tags": ["a", "b", "c"], "source": "claude"}
    assert json.loads(seen["user"])["features"] == facts.features  # only the facts go to Claude


@pytest.mark.parametrize("reply", ["not json at all", "", "[1, 2]", "{broken", None, 5])
def test_unusable_reply_falls_back_to_the_template(facts, reply):
    async def generate(system, user):
        return reply

    raw = asyncio.run(listing.draft_text(facts, generate))
    assert raw["source"] == "template"
    check_limits(listing.enforce(raw, facts))


def test_claude_error_falls_back_to_the_template(facts):
    async def generate(system, user):
        raise ConnectionError("offline")

    assert asyncio.run(listing.draft_text(facts, generate))["source"] == "template"


def test_claude_that_hangs_times_out(facts):
    async def generate(system, user):
        await asyncio.sleep(30)

    assert asyncio.run(listing.draft_text(facts, generate, timeout=0.05))["source"] == "template"


def test_no_client_uses_the_template(facts):
    raw = asyncio.run(listing.draft_text(facts, None))
    item = listing.enforce(raw, facts)
    check_limits(item)
    assert item.source == "template"


# --- files ---

def written(store, facts, **kw):
    item = drafted(facts)
    store.product_dir(facts.id).mkdir(parents=True, exist_ok=True)
    return item, listing.write_listing(facts.id, store, item, **kw)


def fake_images(folder):
    for name in listing.IMAGES.values():
        (folder / name).write_bytes(b"png")


def test_files_are_written_inside_the_product_folder(store, facts):
    item, folder = written(store, facts, make_files=fake_images)
    assert folder == store.product_dir(facts.id) / "listing"
    assert sorted(p.name for p in folder.iterdir()) == ["cover.png", "listing.json", "listing.md", "preview.png",
                                                       "thumbnail.png"]
    data = json.loads((folder / "listing.json").read_text("utf-8"))
    assert data["title"] == item.title and data["tags"] == item.tags and data["price_usd"] == 9
    md = (folder / "listing.md").read_text("utf-8")
    assert md.startswith(f"# {item.title}") and "$9" in md and ", ".join(item.tags) in md
    for step in ("New product", "Upload the file", "Paste the description", "Add the tags", "cover.png", "Publish"):
        assert step in md
    assert md.index("Description") < md.index("Tags") < md.index("Price") < md.index("How to publish")
    assert list(store.root.iterdir()) == [store.product_dir(facts.id)]  # nothing outside the product
    assert sorted(p.name for p in store.product_dir(facts.id).iterdir()) == ["listing", "product.json"]
    assert store.read_state(facts.id)["listed_at"]


def test_rerun_replaces_the_listing_and_leaves_files_alone(store, facts):
    files = store.files_dir(facts.id)
    files.mkdir(parents=True)
    (files / "mine.xlsx").write_bytes(b"x")
    written(store, facts)
    folder = listing.write_listing(facts.id, store, drafted(facts, title="Second"))
    assert json.loads((folder / "listing.json").read_text("utf-8"))["title"] == "Second"
    assert (files / "mine.xlsx").read_bytes() == b"x"
    assert not (store.product_dir(facts.id) / "listing.old").exists()


def test_a_failure_keeps_the_old_listing(store, facts):
    _, folder = written(store, facts)

    def boom(path):
        raise OSError("disk full")

    with pytest.raises(OSError):
        listing.write_listing(facts.id, store, drafted(facts, title="Second"), make_files=boom)
    assert json.loads((folder / "listing.json").read_text("utf-8"))["title"] == good()["title"]
    assert not (store.product_dir(facts.id) / "listing.new").exists()


def test_bad_product_id_is_refused(store, facts):
    with pytest.raises(ValueError):
        listing.write_listing("../evil", store, drafted(facts))


def test_read_listing(store, facts):
    assert listing.read_listing(facts.id, store) is None
    folder = store.product_dir(facts.id) / "listing"
    folder.mkdir(parents=True)
    (folder / "listing.json").write_text("[1]")
    assert listing.read_listing(facts.id, store) is None
    (folder / "listing.json").write_text('{"title": 3}')
    assert listing.read_listing(facts.id, store) is None
    written(store, facts)
    assert listing.read_listing(facts.id, store)["title"] == good()["title"]


def test_latest_product_is_the_newest_made(store):
    assert listing.latest_product(store) is None
    store.write_state("older", made_at="2026-01-01T00:00:00")
    store.write_state("newer", made_at="2026-02-01T00:00:00")
    (store.root / "junk Name").mkdir()
    (store.root / "nostate").mkdir()
    assert listing.latest_product(store) == "newer"
    assert listing.latest_product(store, listed=True) is None  # no listing yet
