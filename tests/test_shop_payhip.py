"""Payhip as a second shop (#1084): the CSV importer, the ledger's source field and the voice answers.

Fake data only: every name, email and address below is made up. No network, no real export, no token.
"""

import datetime as dt
import json
import logging
import os
from types import SimpleNamespace

import pytest

from arvex.shop import ShopStore
from arvex.shop import payhip as ph
from arvex.shop import sales as sl
from arvex.skills import SkillContext
from arvex.skills.shop import ShopSkill

NOW = dt.datetime(2026, 10, 27, 14, 30)
TODAY = NOW.date().isoformat()
EMAIL, NAME, STREET = "zed.fakebuyer@example.invalid", "Zed Fakebuyer", "42 Nowhere Lane"
HEADER = "Transaction ID,Date,Product Name,Amount,Currency,Status,Buyer Email,Buyer Name,Billing Address"


def row(id="t1", date=f"{TODAY} 10:00:00", product="Budget Planner", amount="9.00", currency="USD",
        status="Completed"):
    return f'{id},{date},{product},{amount},{currency},{status},{EMAIL},{NAME},"{STREET}, Springfield"'


def write_csv(store, rows, name="payhip-sales.csv", header=HEADER):
    folder = ph.imports_dir(store)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8-sig")  # Excel's BOM
    return path


@pytest.fixture
def store(tmp_path):
    return ShopStore(tmp_path / "shop")


@pytest.fixture(autouse=True)
def no_env_token(monkeypatch):
    monkeypatch.delenv("GUMROAD_ACCESS_TOKEN", raising=False)


# --- ledger and fees ---

def test_payhip_fee_sits_in_the_one_table_and_net_is_price_minus_fee():
    assert sl.FEES["payhip"] == (0.05, 0)
    assert sl.fee_cents(900, kind=sl.PAYHIP) == 45
    sale = sl.make_sale("payhip:a", TODAY, "payhip:p", "P", 900, source=sl.PAYHIP)
    assert (sale.fee_cents, sale.net_cents, sale.source) == (45, 855, "payhip")
    assert sl.fee_cents(900) == 140 and sl.make_sale("a", TODAY, "p", "P", 900).source == "gumroad"


def test_old_ledger_lines_load_as_gumroad_and_unknown_keys_are_dropped(store):
    ledger = sl.SalesLedger(store)
    store.root.mkdir(parents=True)
    old = {"id": "a", "date": TODAY, "product_id": "p", "product": "P", "price_cents": 900, "fee_cents": 140,
           "net_cents": 760, "discover": False}
    newer = {**old, "id": "b", "source": "payhip", "added_later": 1}
    ledger.path.write_text(json.dumps(old) + "\n" + json.dumps(newer) + "\n[1]\n", encoding="utf-8")
    assert [(s.id, s.source) for s in ledger.read()] == [("a", "gumroad"), ("b", "payhip")]


def test_only_filters_by_source():
    g = sl.make_sale("a", TODAY, "p", "P", 900)
    p = sl.make_sale("payhip:a", TODAY, "p", "P", 900, source=sl.PAYHIP)
    assert sl.only([g, p], sl.PAYHIP) == [p] and sl.only([g, p], sl.GUMROAD) == [g]
    assert sl.only([g, p], None) == [g, p]


# --- the importer ---

def test_parse_export_reads_sales_with_prefixed_ids_and_skips_bad_rows(store):
    path = write_csv(store, [
        row("t1"), row("t2", amount="$4.50", product="AI Guide"),
        row("t3", status="Refunded"), row("t4", currency="EUR"), row("t5", amount="-9.00"),
        row("", amount="1.00"), row("t7", date="nonsense"), row("t8", amount="nine"),
    ])
    sales, skipped = ph.parse_export(path)
    assert skipped == 6
    assert [(s.id, s.price_cents, s.fee_cents, s.net_cents) for s in sales] == [
        ("payhip:t1", 900, 45, 855), ("payhip:t2", 450, 22, 428)]
    assert all(s.source == "payhip" and s.date == TODAY for s in sales)
    assert sales[0].product == "Budget Planner" and sales[0].product_id == "payhip:budget-planner"


def test_parse_row_never_raises_on_odd_rows():
    for bad in ({}, {"id": "x"}, {"id": "x", "price": "1", "date": ""}, {"id": "x", "price": "1e400", "date": TODAY},
                {"id": "x", "price": "99999999999", "date": TODAY}, {"id": None, "price": None, "date": None}):
        assert ph.parse_row(bad) is None


def test_other_date_forms_and_header_names(store):
    header = "Order ID,Order Date,Product,Price,Product ID"
    path = write_csv(store, ["o1,\"Oct 27, 2026\",Planner,12,abc-1", "o2,2026-10-27T03:00:00Z,Planner,1.5,"],
                     header=header)
    sales, skipped = ph.parse_export(path)
    assert skipped == 0 and [s.price_cents for s in sales] == [1200, 150]
    assert sales[0].date == TODAY and sales[0].product_id == "payhip:abc-1"


def test_newest_export_wins_and_missing_folder_or_file_is_no_export(store):
    with pytest.raises(ph.NoExport):
        ph.newest_export(store)
    ph.imports_dir(store).mkdir(parents=True)
    (ph.imports_dir(store) / "gumroad.csv").write_text("x", encoding="utf-8")
    with pytest.raises(ph.NoExport):
        ph.newest_export(store)
    old = write_csv(store, [row("t1")], "payhip-old.csv")
    new = write_csv(store, [row("t2")], "Payhip-new.CSV")
    os.utime(old, (1_000_000, 1_000_000))
    assert ph.newest_export(store) == new


@pytest.mark.parametrize("content", [b"", b"just some words\n", b"Name,Email\nZed,z@x\n", b"\xff\xfe\x00bad bytes"])
def test_empty_unreadable_or_unknown_exports_are_bad(store, content):
    ph.imports_dir(store).mkdir(parents=True)
    path = ph.imports_dir(store) / "payhip.csv"
    path.write_bytes(content)
    with pytest.raises(ph.BadExport):
        ph.parse_export(path)


def test_too_big_export_is_bad(store, monkeypatch):
    path = write_csv(store, [row("t1")])
    monkeypatch.setattr(ph, "MAX_BYTES", 10)
    with pytest.raises(ph.BadExport):
        ph.parse_export(path)


def test_row_cap_counts_the_rows_left_out_as_skipped(store, monkeypatch):
    monkeypatch.setattr(ph, "MAX_ROWS", 2)
    sales, skipped = ph.parse_export(write_csv(store, [row(f"t{i}") for i in range(5)]))
    assert len(sales) == 2 and skipped == 3


def test_a_separate_refunded_column_next_to_status_skips_the_row(store):
    header = "Transaction ID,Date,Amount,Status,Refunded"
    path = write_csv(store, [f"t1,{TODAY},9,Completed,Yes", f"t2,{TODAY},9,Completed,No", f"t3,{TODAY},9,Refunded,"],
                     header=header)
    sales, skipped = ph.parse_export(path)
    assert [s.id for s in sales] == ["payhip:t2"] and skipped == 2


def test_reimport_adds_nothing_and_ids_never_clash_with_gumroad(store):
    ledger = sl.SalesLedger(store)
    ledger.add([sl.make_sale("t1", TODAY, "p", "P", 900)])  # a Gumroad sale with the same raw id
    write_csv(store, [row("t1"), row("t2")])
    assert ph.import_export(store, ledger) == (2, 0)
    assert ph.import_export(store, ledger) == (0, 0)
    assert sorted(s.id for s in ledger.read()) == ["payhip:t1", "payhip:t2", "t1"]
    assert ledger.synced_at() is None  # Gumroad's sync time is not touched


def test_buyer_email_name_and_address_never_reach_disk_or_logs(store, caplog):
    caplog.set_level(logging.DEBUG)
    write_csv(store, [row("t1"), row("t2", status="Refunded"), 'broken,"row'])
    ledger = sl.SalesLedger(store)
    ph.import_export(store, ledger)
    text = ledger.path.read_text(encoding="utf-8")
    for private in (EMAIL, "example.invalid", NAME, "Fakebuyer", STREET, "Springfield"):
        assert private not in text and private not in caplog.text, private
    written = [p for p in store.root.rglob("*") if p.is_file() and p.parent != ph.imports_dir(store)]
    assert written == [ledger.path]


# --- voice ---

def make(store, gumroad=None, now=NOW, paused=False):
    brain = SimpleNamespace(pause=SimpleNamespace(paused=paused))
    ctx = SkillContext(assistant=SimpleNamespace(jobs=None, brain=brain), notifier=None)
    skill = ShopSkill(store=store, ideas=[], gumroad=gumroad, clock=lambda: now)
    skill.setup(ctx)
    return skill, ctx


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


@pytest.mark.parametrize("text, kind", [
    ("ARVEX, import my Payhip sales", "payhip-import"), ("import the Payhip export", "payhip-import"),
    ("check Payhip", "payhip-import"), ("update pay hip", "payhip-import"), ("sync my Payhip sales", "payhip-import"),
    ("Payhip sales today?", "sales-today-payhip"), ("any Payhip sales today", "sales-today-payhip"),
    ("how many Payhip sales today", "sales-today-payhip"), ("any sales on Payhip today", "sales-today-payhip"),
    ("how are Payhip sales", "sales-month-payhip"), ("how's Payhip doing", "sales-month-payhip"),
    ("any sales today", "sales-today"),
])
def test_payhip_phrases(store, text, kind):
    skill, _ = make(store)
    assert skill.match(text) == (kind, None)


@pytest.mark.parametrize("text", [
    "what is Payhip", "how does Payhip work", "is Payhip better than Gumroad", "what fees does Payhip charge",
    "should I sell on Payhip", "tell me about Payhip", "import my sales", "check Gumroad", "check my email",
    "Payhip sales yesterday",
])
def test_payhip_questions_go_to_the_brain(store, text):
    skill, _ = make(store)
    assert skill.match(text) is None


async def test_import_lines(store):
    skill, ctx = make(store)
    assert await say(skill, ctx, "check Payhip") == "I don't see a Payhip export. Put the CSV in data, shop, imports."
    write_csv(store, [row("t1"), row("t2"), row("t3"), row("t4", currency="EUR"), row("t5", status="Refunded")])
    assert await say(skill, ctx, "import my Payhip sales") == (
        "Added three Payhip sales. I skipped two rows I couldn't use.")
    write_csv(store, [row("t1"), row("t9")])
    assert await say(skill, ctx, "import my Payhip sales") == "Added one Payhip sale."
    assert await say(skill, ctx, "import my Payhip sales") == "Nothing new in the Payhip export."
    write_csv(store, [], header="Name,Email")
    assert await say(skill, ctx, "import my Payhip sales") == (
        "I couldn't read that Payhip export. Download it again from Payhip and try once more.")


async def test_import_failure_paused_and_already(store, monkeypatch):
    skill, ctx = make(store, paused=True)
    assert await say(skill, ctx, "import my Payhip sales") == "Tools are paused, so I can't start that."
    skill, ctx = make(store)
    skill._importing = True
    assert await say(skill, ctx, "import my Payhip sales") == "Already on it."
    skill._importing = False

    def broken(*a):
        raise PermissionError(EMAIL)

    monkeypatch.setattr(ph, "import_export", broken)
    assert await say(skill, ctx, "import my Payhip sales") == "I couldn't import the Payhip sales."
    assert not skill._importing


def gumroad_sale(id, price=900, date=TODAY):
    return sl.make_sale(id, date, "p-bud", "Budget Planner", price)


def payhip_sale(id, price=500, date=TODAY):
    return sl.make_sale("payhip:" + id, date, "payhip:bud", "Budget Planner", price, source=sl.PAYHIP)


async def test_both_shops_counted_with_a_split(store):
    sl.SalesLedger(store).add([payhip_sale("x")])
    skill, ctx = make(store, sl.FakeGumroad([gumroad_sale("a"), gumroad_sale("b", 1500)]))
    assert await say(skill, ctx, "any sales today") == (
        "Three sales today, $25.35 after fees: two on Gumroad, one on Payhip.")
    assert await say(skill, ctx, "how are sales") == (
        "Three sales this month, $25.35 after fees: two on Gumroad, one on Payhip.")
    assert await say(skill, ctx, "best-selling product") == "Your best seller this month is Budget Planner."


async def test_best_seller_counts_payhip_too(store):
    sl.SalesLedger(store).add([payhip_sale("x"), payhip_sale("y")])  # without these, the Guide would win
    skill, ctx = make(store, sl.FakeGumroad([sl.make_sale("g1", TODAY, "g", "Guide", 900)]))
    assert await say(skill, ctx, "best selling product") == (
        "Your best seller this month is Budget Planner, on Payhip.")


async def test_no_token_answers_from_the_ledger(store):
    skill, ctx = make(store)
    assert await say(skill, ctx, "any sales today") == "No shop is connected yet. The setup guide shows how."
    sl.SalesLedger(store).add([payhip_sale("x")])
    assert await say(skill, ctx, "any sales today") == "One sale today, $4.75 after fees, on Payhip."
    assert await say(skill, ctx, "draft replies to buyers") == "Gumroad isn't connected yet. The setup guide shows how."


async def test_gumroad_down_keeps_the_age_after_the_split(store):
    sl.SalesLedger(store).add([gumroad_sale("a"), payhip_sale("x")])
    sl.SalesLedger(store).mark_synced(dt.datetime(2026, 10, 27, 9, 40))
    skill, ctx = make(store, sl.FakeGumroad(error=sl.SalesUnavailable("x")))
    assert await say(skill, ctx, "any sales today") == (
        "Two sales today, $12.35 after fees: one on Gumroad, one on Payhip, as of 9:40 this morning.")


async def test_gumroad_sync_start_ignores_payhip_sales(store):
    sl.SalesLedger(store).add([gumroad_sale("old", date="2026-10-10"), payhip_sale("x")])
    fake = sl.FakeGumroad([])
    skill, ctx = make(store, fake)
    await say(skill, ctx, "any sales today")
    assert fake.calls == [dt.date(2026, 10, 9)]  # a day before the newest Gumroad sale, not the Payhip one


async def test_payhip_only_answers(store):
    skill, ctx = make(store, sl.FakeGumroad([gumroad_sale("a")]))
    assert await say(skill, ctx, "Payhip sales today") == (
        "I have no Payhip sales yet. Drop the export in data, shop, imports and say 'import my Payhip sales'.")
    sl.SalesLedger(store).add([gumroad_sale("a"), payhip_sale("x", 1000), payhip_sale("y", 1000),
                               payhip_sale("z", 1000, "2026-10-02")])
    assert await say(skill, ctx, "Payhip sales today") == (
        "Two Payhip sales today, $19.00 after fees, going by your last export.")
    assert await say(skill, ctx, "how are Payhip sales") == (
        "Three Payhip sales this month, $28.50 after fees, going by your last export.")
    later, _ = make(store, now=dt.datetime(2026, 10, 28, 9, 0))
    assert await say(later, ctx, "any Payhip sales today") == "No Payhip sales today, going by your last export."
    assert skill.gumroad.calls == []  # Payhip-only answers never sync Gumroad
