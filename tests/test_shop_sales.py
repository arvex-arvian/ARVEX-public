"""Gumroad sales (#865): client, ledger, fees and totals. No network and no real token."""

import asyncio
import datetime as dt
import json
import logging
from pathlib import Path

import pytest

from arvex.shop import ShopStore
from arvex.shop import sales as sl

TOKEN = "tok-SECRET-123"


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status, self._data = status, {} if data is None else data

    async def json(self):
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeSession:
    """Records every call. Anything but GET raises, so a write verb can't pass unnoticed."""

    def __init__(self, pages, status=200, delay=0.0):
        self.pages, self.status, self.delay = list(pages), status, delay
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def get(self, url, params=None, headers=None):
        self.requests.append((url, dict(params or {}), dict(headers or {})))
        if self.delay:
            return SlowResponse(self.delay)
        return FakeResponse(self.status, self.pages.pop(0) if self.pages else {})

    def __getattr__(self, name):
        if name in ("post", "put", "delete", "patch"):
            raise AssertionError(f"write verb used: {name}")
        raise AttributeError(name)


class SlowResponse(FakeResponse):
    def __init__(self, delay):
        super().__init__()
        self.delay = delay

    async def __aenter__(self):
        await asyncio.sleep(self.delay)
        return self


def raw(id="s1", price=900, created="2026-10-27T10:00:00Z", **extra):
    return {"id": id, "price": price, "created_at": created, "product_id": "p1", "product_name": "Budget Planner",
            "email": "Pat.Buyer@example.com", "full_name": "Pat Buyer", **extra}


def test_fees_in_one_constant_match_design_table():
    assert sl.FEES == {"own": (0.10, 50), "discover": (0.30, 0), "leanpub": (0.20, 0), "payhip": (0.05, 0)}
    assert sl.fee_cents(900) == 140 and sl.fee_cents(900, discover=True) == 270
    assert sl.make_sale("a", "2026-10-27", "p", "P", 900).net_cents == 760
    assert sl.fee_cents(30) == 30  # never more than the price


def test_parse_sale_skips_bad_rows_and_keeps_email_out_of_the_sale():
    sale, buyer = sl.parse_sale(raw(was_discover_fee_charged=True))
    assert sale.discover and sale.fee_cents == 270 and buyer.email == "Pat.Buyer@example.com"
    assert "example.com" not in repr(buyer) and "Pat" not in json.dumps(sale.__dict__)
    for bad in (None, "x", {"price": 5}, raw(id=""), raw(price=-1), raw(price="9"), raw(price=True),
                raw(created="nonsense"), {"id": "x", "price": 1}):
        assert sl.parse_sale(bad) is None


async def test_http_client_reads_pages_with_header_token_only_and_get_only():
    session = FakeSession([{"success": True, "sales": [raw("a")], "next_page_key": "k2"},
                           {"success": True, "sales": [raw("b"), {"junk": 1}]}])
    client = sl.HttpGumroad(TOKEN, lambda: session)
    sales, buyers = await client.sales(dt.date(2026, 10, 1))
    assert [s.id for s in sales] == ["a", "b"] and len(buyers) == 2
    assert [r[1].get("page_key") for r in session.requests] == [None, "k2"]
    for url, params, headers in session.requests:
        assert TOKEN not in url and TOKEN not in json.dumps(params)
        assert headers == {"Authorization": f"Bearer {TOKEN}"}


async def test_http_client_stops_at_five_pages():
    page = {"success": True, "sales": [], "next_page_key": "again"}
    session = FakeSession([page] * 10)
    await sl.HttpGumroad(TOKEN, lambda: session).sales(dt.date(2026, 10, 1))
    assert len(session.requests) == sl.MAX_PAGES


async def test_http_error_and_timeout_raise_unavailable_and_never_log_the_token(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(sl.SalesUnavailable):
        await sl.HttpGumroad(TOKEN, lambda: FakeSession([], status=401)).sales(dt.date(2026, 10, 1))
    with pytest.raises(sl.SalesUnavailable):
        await sl.HttpGumroad(TOKEN, lambda: FakeSession([], delay=1), timeout=0.05).sales(dt.date(2026, 10, 1))
    assert caplog.records and TOKEN not in caplog.text


def test_shop_code_never_writes_to_gumroad():
    for path in Path(sl.__file__).parent.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for verb in (".post(", ".put(", ".delete(", ".patch("):
            assert verb not in text, f"{path.name} uses {verb}"


@pytest.fixture
def ledger(tmp_path):
    return sl.SalesLedger(ShopStore(tmp_path / "shop"))


def test_ledger_dedupes_by_id_and_holds_no_personal_data(ledger):
    sales = [sl.parse_sale(raw("a"))[0], sl.parse_sale(raw("b"))[0]]
    assert ledger.add(sales) == 2 and ledger.add(sales) == 0
    assert ledger.add([sales[0], sl.parse_sale(raw("c"))[0]]) == 1
    text = ledger.path.read_text(encoding="utf-8")
    assert len(text.splitlines()) == 3 and ledger.read()[0] == sales[0]
    assert "example.com" not in text and "Pat" not in text.replace("Planner", "")


def test_ledger_survives_a_torn_line_and_missing_files(ledger):
    assert ledger.read() == [] and ledger.synced_at() is None
    ledger.add([sl.make_sale("a", "2026-10-27", "p", "P", 500)])
    with ledger.path.open("a", encoding="utf-8") as f:
        f.write('{"id": "torn\n')
    ledger.add([sl.make_sale("b", "2026-10-27", "p", "P", 500)])
    assert [s.id for s in ledger.read()] == ["a", "b"]
    ledger.mark_synced(dt.datetime(2026, 10, 27, 9, 40))
    assert ledger.synced_at() == dt.datetime(2026, 10, 27, 9, 40)


def test_totals_best_seller_and_sync_start():
    s = [sl.make_sale("1", "2026-10-27", "p", "Planner", 900), sl.make_sale("2", "2026-10-27", "q", "Guide", 1500),
         sl.make_sale("3", "2026-10-02", "p", "Planner", 900), sl.make_sale("4", "2026-09-30", "q", "Guide", 1500)]
    assert sl.today(s, dt.date(2026, 10, 27)) == (2, 760 + 1300)
    assert sl.month(s, "2026-10")[0] == 3
    assert sl.best_seller(s, "2026-10") == "Planner" and sl.best_seller(s, "2026-08") is None
    assert sl.sync_start([], dt.date(2026, 10, 27)) == dt.date(2026, 10, 1)
    assert sl.sync_start(s, dt.date(2026, 10, 27)) == dt.date(2026, 10, 26)


# --- Leanpub (#1074) ---

KEY = "lp-KEY-SECRET-456"
SLUG = "docker-to-kubernetes"
SEEN = dt.datetime(2026, 10, 29, 7, 0)


def purchase(id="p1", royalties="8.0", **extra):
    out = {"id": id, "user_email": "lee.reader@example.com", "payable_at": "2026-12-14T00:00:00Z", **extra}
    if royalties is not None:
        out["author_royalties"] = royalties
    return out


class LeanpubSession:
    """Answers each GET with the next (status, page). Records url, params, headers and the redirect choice."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def get(self, url, params=None, headers=None, allow_redirects=True):
        self.requests.append((url, dict(params or {}), dict(headers or {}), allow_redirects))
        status, page = self.answers.pop(0) if self.answers else (200, [])
        return FakeResponse(status, page)

    def __getattr__(self, name):
        if name in ("post", "put", "delete", "patch"):
            raise AssertionError(f"write verb used: {name}")
        raise AttributeError(name)


def leanpub(session, **kw):
    return sl.HttpLeanpub(KEY, SLUG, lambda: session, clock=lambda: SEEN, **kw)


def test_parse_purchase_uses_the_royalty_and_never_keeps_the_email():
    sale = sl.parse_purchase(purchase(royalties="8.0"), SLUG, "2026-10-29")
    assert (sale.source, sale.net_cents, sale.fee_cents, sale.price_cents) == ("leanpub", 800, 0, 800)
    assert sale.product_id == "leanpub:docker-to-kubernetes" and sale.product == "docker to kubernetes"
    assert sale.date == "2026-10-29"  # first seen: payable_at is the payout date, never the sale date
    assert "@" not in json.dumps(sale.__dict__) and "lee" not in json.dumps(sale.__dict__)
    assert sl.parse_purchase(purchase(royalties=7.5), SLUG, "2026-10-29").net_cents == 750


def test_parse_purchase_without_royalty_takes_the_leanpub_fee_and_skips_free_refunded_and_junk():
    sale = sl.parse_purchase(purchase(royalties=None, price="10.00"), SLUG, "2026-10-29")
    assert (sale.price_cents, sale.fee_cents, sale.net_cents) == (1000, 200, 800)
    dated = sl.parse_purchase(purchase(created_at="2026-10-27T10:00:00"), SLUG, "2026-10-29")
    assert dated.date == "2026-10-27"
    for bad in (None, [], purchase(id=""), purchase(free=True), purchase(state="refunded"),
                purchase(royalties=None), purchase(royalties="lots"), purchase(royalties=True),
                purchase(royalties="nan"), purchase(royalties=-3)):
        assert sl.parse_purchase(bad, SLUG, "2026-10-29") is None, bad


def test_only_a_plain_slug_counts():
    assert sl.valid_slug(SLUG)
    for bad in ("", "../x", "a/b", "evil.com", "Docker", "x?api_key=1", "a" * 81):
        assert not sl.valid_slug(bad)
        with pytest.raises(ValueError):
            sl.HttpLeanpub(KEY, bad)


async def test_leanpub_reads_pages_with_the_key_in_a_header_and_get_only():
    session = LeanpubSession([(200, [purchase(str(i)) for i in range(50)]), (200, [purchase("x")])])
    sales, buyers = await leanpub(session).sales(dt.date(2026, 10, 1))
    assert len(sales) == 51 and buyers == []
    assert [r[1] for r in session.requests] == [{"page": "1"}, {"page": "2"}]
    for url, params, headers, redirects in session.requests:
        assert url == "https://leanpub.com/docker-to-kubernetes/individual_purchases.json"
        assert headers == {"Authorization": f"Bearer {KEY}"} and KEY not in json.dumps(params)
        assert redirects is False


async def test_leanpub_stops_at_a_page_it_already_has_and_at_five_pages():
    full = [purchase(str(i)) for i in range(50)]
    session = LeanpubSession([(200, full), (200, full)])
    sales, _ = await leanpub(session).sales(dt.date(2026, 10, 1), frozenset(str(i) for i in range(50)))
    assert sales == [] and len(session.requests) == 1
    session = LeanpubSession([(200, [purchase(f"{p}-{i}") for i in range(50)]) for p in range(10)])
    await leanpub(session).sales(dt.date(2026, 10, 1))
    assert len(session.requests) == sl.MAX_PAGES


async def test_leanpub_stops_where_the_ledger_starts_even_with_a_refund_on_the_page():
    # Newest first: one new sale, a refund the ledger never keeps, then sales it has.
    page = [purchase("new"), purchase("gone", state="refunded")] + [purchase(str(i)) for i in range(48)]
    session = LeanpubSession([(200, page), (200, [purchase("old")])])
    sales, _ = await leanpub(session).sales(dt.date(2026, 10, 1), frozenset(str(i) for i in range(48)))
    assert [s.id for s in sales] == ["new"] and len(session.requests) == 1


async def test_leanpub_first_sync_never_dates_the_back_catalogue_as_today():
    page = [purchase("a"), purchase("b"), purchase("c", created_at="2026-10-20T10:00:00")]
    sales, _ = await leanpub(LeanpubSession([(200, page)])).sales(dt.date(2026, 10, 1), first=True)
    assert [s.date for s in sales] == [sl.BEFORE_LEDGER, sl.BEFORE_LEDGER, "2026-10-20"]
    assert sl.today(sales, SEEN.date()) == (0, 0) and sl.month(sales, "2026-10") == (1, 800)
    assert sl.best_seller([s for s in sales if s.id != "c"], "2026-10") is None
    assert sl.sync_start(sales[:2], SEEN.date(), "leanpub") == dt.date(2026, 10, 1)  # no day before year 1
    later, _ = await leanpub(LeanpubSession([(200, [purchase("d"), purchase("a")])])).sales(
        dt.date(2026, 10, 1), frozenset("abc"))
    assert [(s.id, s.date) for s in later] == [("d", "2026-10-29")]  # after the first sync: first seen today


async def test_leanpub_falls_back_to_the_key_in_the_url_once_and_remembers():
    session = LeanpubSession([(401, {}), (200, [purchase("a")]), (200, [purchase("b")])])
    client = leanpub(session)
    assert [s.id for s in (await client.sales(dt.date(2026, 10, 1)))[0]] == ["a"]
    assert [s.id for s in (await client.sales(dt.date(2026, 10, 1)))[0]] == ["b"]
    first, retry, later = session.requests
    assert first[2] == {"Authorization": f"Bearer {KEY}"} and "api_key" not in first[1]
    assert retry[1] == {"page": "1", "api_key": KEY} and retry[2] == {}
    assert later[1]["api_key"] == KEY


async def test_leanpub_wrong_key_never_stays_in_the_url_and_a_403_never_goes_there(caplog):
    caplog.set_level(logging.DEBUG)
    session = LeanpubSession([(401, {}), (401, {}), (200, [])])
    client = leanpub(session)
    with pytest.raises(sl.SalesUnavailable):
        await client.sales(dt.date(2026, 10, 1))
    await client.sales(dt.date(2026, 10, 1))
    header, url_once, next_call = session.requests
    assert "api_key" in url_once[1]  # the header, then the URL once; never a third
    assert next_call[2] == {"Authorization": f"Bearer {KEY}"} and "api_key" not in next_call[1]
    session = LeanpubSession([(403, {})])
    with pytest.raises(sl.SalesUnavailable):
        await leanpub(session).sales(dt.date(2026, 10, 1))
    assert len(session.requests) == 1 and "HTTP 403" in caplog.text and KEY not in caplog.text


async def test_leanpub_refusals_and_rate_limit_raise_unavailable_without_retrying(caplog):
    caplog.set_level(logging.DEBUG)
    session = LeanpubSession([(429, {})])
    with pytest.raises(sl.SalesUnavailable):
        await leanpub(session).sales(dt.date(2026, 10, 1))
    assert len(session.requests) == 1 and "HTTP 429" in caplog.text
    with pytest.raises(sl.SalesUnavailable):
        await leanpub(LeanpubSession([(200, {"error": "no"})])).sales(dt.date(2026, 10, 1))


async def test_leanpub_errors_never_log_or_carry_the_key_or_the_url(caplog):
    url = f"https://leanpub.com/{SLUG}/individual_purchases.json?api_key={KEY}"

    class Leaky:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, *a, **kw):
            raise RuntimeError(f"500 Internal Server Error, url={url}")

    caplog.set_level(logging.DEBUG)
    with pytest.raises(sl.SalesUnavailable) as raised:
        await sl.HttpLeanpub(KEY, SLUG, Leaky).sales(dt.date(2026, 10, 1))
    class Slow(LeanpubSession):
        def get(self, *a, **kw):
            return SlowResponse(1)

    with pytest.raises(sl.SalesUnavailable):
        await sl.HttpLeanpub(KEY, SLUG, lambda: Slow([]), timeout=0.05).sales(dt.date(2026, 10, 1))
    shown = caplog.text + str(raised.value) + repr(raised.value)
    assert "RuntimeError" in caplog.text and "TimeoutError" in caplog.text
    assert KEY not in shown and "api_key" not in shown and "individual_purchases" not in shown
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_ledger_keeps_the_same_id_from_two_shops_and_reads_old_lines_as_gumroad(ledger):
    ledger.path.parent.mkdir(parents=True, exist_ok=True)
    old = {"id": "1", "date": "2026-10-27", "product_id": "p", "product": "Planner", "price_cents": 900,
           "fee_cents": 140, "net_cents": 760, "discover": False}
    ledger.path.write_text(json.dumps(old) + "\n", encoding="utf-8")
    assert ledger.read()[0].source == "gumroad"
    lean = sl.parse_purchase(purchase("1"), SLUG, "2026-10-27")
    assert ledger.add([lean, sl.make_sale("1", "2026-10-27", "p", "Planner", 900)]) == 1
    assert ledger.add([lean]) == 0
    assert [s.source for s in ledger.read()] == ["gumroad", "leanpub"]
    assert "@" not in ledger.path.read_text(encoding="utf-8")


def test_sync_file_is_per_shop_and_reads_the_old_format_as_gumroad(ledger):
    ledger.sync_path.parent.mkdir(parents=True, exist_ok=True)
    ledger.sync_path.write_text(json.dumps({"synced_at": "2026-10-27T09:40:00"}), encoding="utf-8")
    assert ledger.synced_at() == ledger.synced_at("gumroad") == dt.datetime(2026, 10, 27, 9, 40)
    assert ledger.synced_at("leanpub") is None
    ledger.mark_synced(dt.datetime(2026, 10, 28, 7, 0), "leanpub")
    assert ledger.synced_at("gumroad") == dt.datetime(2026, 10, 27, 9, 40)
    assert ledger.synced_at("leanpub") == dt.datetime(2026, 10, 28, 7, 0)
    ledger.sync_path.write_text("[1, 2]", encoding="utf-8")
    assert ledger.synced_at() is None


def test_per_shop_totals_and_sync_start():
    lean = sl.Sale("9", "2026-10-20", "leanpub:x", "x", 800, 0, 800, False, "leanpub")
    s = [sl.make_sale("1", "2026-10-27", "p", "Planner", 900), lean]
    assert sl.month(s, "2026-10") == (2, 1560)
    assert sl.month(s, "2026-10", "leanpub") == (1, 800) and sl.month(s, "2026-10", "gumroad") == (1, 760)
    assert sl.today(s, dt.date(2026, 10, 27), "leanpub") == (0, 0)
    assert sl.best_seller(s, "2026-10", "leanpub") == "x"
    assert sl.sync_start(s, dt.date(2026, 10, 27), "leanpub") == dt.date(2026, 10, 19)
    assert sl.sync_start([lean], dt.date(2026, 10, 27)) == dt.date(2026, 10, 1)  # Gumroad's own first run
