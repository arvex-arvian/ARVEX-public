"""Apify earnings (#1073): the read-only client with a fake session, the month cache, months and money. No network."""

import datetime as dt
import inspect
import json
import logging
from pathlib import Path

import pytest

from arvex.shop import apify as ap

TOKEN = "apify_api_SECRET123"
TODAY = dt.date(2026, 11, 1)


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status, self._data = status, data or {}

    async def json(self):
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class SlowResponse(FakeResponse):
    def __init__(self, delay):
        super().__init__()
        self.delay = delay

    async def __aenter__(self):
        import asyncio

        await asyncio.sleep(self.delay)
        return self


class FakeSession:
    """Records every call. Anything but GET raises, so a write verb can't pass unnoticed."""

    def __init__(self, data=None, status=200, delay=0.0):
        self.data, self.status, self.delay = data, status, delay
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def get(self, url, params=None, headers=None):
        self.requests.append((url, dict(params or {}), dict(headers or {})))
        if self.delay:
            return SlowResponse(self.delay)
        return FakeResponse(self.status, self.data)

    def __getattr__(self, name):
        if name in ("post", "put", "delete", "patch"):
            raise AssertionError(f"write verb used: {name}")
        raise AttributeError(name)


def answer(revenue=15.5, cost=0.1, month="2026-10"):
    return {"data": {"month": month, "revenueUsd": revenue, "platformCostUsd": cost}}


# --- months and money ---


def test_month_helpers():
    assert ap.month_of(dt.date(2026, 10, 27)) == "2026-10"
    assert ap.shift_month("2026-01", -1) == "2025-12"
    assert ap.shift_month("2026-12", 1) == "2027-01"
    assert ap.shift_month("2026-10", -13) == "2025-09"
    assert ap.month_name("2026-10") == "October"
    assert ap.money(1240) == "$12.40" and ap.money(123456) == "$1,234.56"


def test_a_month_is_final_from_the_14th_of_the_next_month():
    assert not ap.is_final("2026-10", dt.date(2026, 10, 31))
    assert not ap.is_final("2026-10", dt.date(2026, 11, 13))
    assert ap.is_final("2026-10", dt.date(2026, 11, 14))
    assert ap.is_final("2025-12", dt.date(2026, 1, 14))


# --- parsing ---


def test_parse_takes_the_commission_and_the_platform_cost_off():
    earned = ap.parse_month(answer(15.5, 0.1), "2026-10", TODAY)
    assert earned == ap.MonthEarnings("2026-10", 1230, False)  # 15.50 * 0.8 - 0.10 = 12.30
    assert ap.parse_month({"data": {"revenueUsd": 10}}, "2026-10", dt.date(2026, 11, 14)).final
    assert ap.parse_month({"data": {"revenueUsd": 0}}, "2026-10", TODAY).net_cents == 0


@pytest.mark.parametrize("data", [
    None, [], "x", {}, {"data": None}, {"data": []}, {"data": {}},
    {"data": {"revenueUsd": "12"}}, {"data": {"revenueUsd": True}}, {"data": {"revenueUsd": -1}},
    {"data": {"revenueUsd": float("nan")}}, {"data": {"revenueUsd": 1, "platformCostUsd": "x"}},
    {"data": {"month": "2026-09", "revenueUsd": 1}}, {"data": {"month": 9, "revenueUsd": 1}},
])
def test_an_answer_of_another_shape_is_unavailable_never_a_number(data):
    with pytest.raises(ap.EarningsUnavailable):
        ap.parse_month(data, "2026-10", TODAY)


# --- the client ---


async def test_http_client_sends_the_token_in_a_header_only_and_gets_only():
    session = FakeSession(answer())
    client = ap.HttpApify(TOKEN, lambda: session, today=lambda: TODAY)
    assert await client.month("2026-10") == ap.MonthEarnings("2026-10", 1230, False)
    [(url, params, headers)] = session.requests
    assert url == ap.API_URL and url.startswith("https://api.apify.com/")
    assert TOKEN not in url and TOKEN not in json.dumps(params)
    assert params == {"date": "2026-10-01"}
    assert headers == {"Authorization": f"Bearer {TOKEN}"}


async def test_http_error_timeout_and_odd_answers_raise_unavailable_and_never_log_the_token(caplog):
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ap.EarningsUnavailable):
        await ap.HttpApify(TOKEN, lambda: FakeSession(status=401)).month("2026-10")
    with pytest.raises(ap.EarningsUnavailable):
        await ap.HttpApify(TOKEN, lambda: FakeSession(delay=1), timeout=0.05).month("2026-10")
    with pytest.raises(ap.EarningsUnavailable):
        await ap.HttpApify(TOKEN, lambda: FakeSession({"error": "nope"})).month("2026-10")

    def boom():
        raise RuntimeError(f"connection to {TOKEN} failed")  # a library message that carries the token

    with pytest.raises(ap.EarningsUnavailable):
        await ap.HttpApify(TOKEN, boom).month("2026-10")
    assert caplog.records and TOKEN not in caplog.text
    assert "HTTP 401" in caplog.text and "RuntimeError" in caplog.text


async def test_only_a_404_means_apify_has_no_earnings_call():
    with pytest.raises(ap.NoEarningsApi):
        await ap.HttpApify(TOKEN, lambda: FakeSession(status=404)).month("2026-10")
    for status in (401, 403, 500, 503):
        with pytest.raises(ap.EarningsUnavailable) as info:
            await ap.HttpApify(TOKEN, lambda s=status: FakeSession(status=s)).month("2026-10")
        assert not isinstance(info.value, ap.NoEarningsApi), status


async def test_http_client_refuses_an_empty_token_and_a_bad_month():
    with pytest.raises(ap.NotConnected):
        ap.HttpApify("")
    with pytest.raises(ValueError):
        await ap.HttpApify(TOKEN, lambda: FakeSession(answer())).month("2026-13")


def test_apify_code_never_writes_to_apify_or_puts_the_token_in_a_url():
    text = Path(ap.__file__).read_text(encoding="utf-8")
    for verb in (".post(", ".put(", ".delete(", ".patch("):
        assert verb not in text
    fetch = inspect.getsource(ap.HttpApify._fetch)  # the one request: the token is in the header and nowhere else
    assert "token" not in fetch.replace("self._token", "", 1)


# --- the cache ---


@pytest.fixture
def cache(tmp_path):
    return ap.EarningsCache(tmp_path / "earning" / "apify.json")


def test_cache_keeps_each_months_last_value_and_when_it_was_fetched(cache):
    when = dt.datetime(2026, 11, 1, 9, 0)
    cache.put(ap.MonthEarnings("2026-10", 1230, False), when)
    cache.put(ap.MonthEarnings("2026-09", 500, True), when - dt.timedelta(days=30))
    cache.put(ap.MonthEarnings("2026-10", 1300, True), when + dt.timedelta(days=14))  # the 14th: final now
    found = cache.get("2026-10")
    assert found.earnings == ap.MonthEarnings("2026-10", 1300, True)
    assert found.fetched_at == when + dt.timedelta(days=14)
    assert cache.get("2026-09").earnings.net_cents == 500 and cache.get("2026-08") is None
    assert found.fresh(when + dt.timedelta(days=14, minutes=59)) and not found.fresh(when + dt.timedelta(days=15))
    assert not found.fresh(when)  # fetched "in the future" (the clock went back) is not fresh
    saved = json.loads(cache.path.read_text(encoding="utf-8"))
    assert set(saved["months"]) == {"2026-09", "2026-10"} and "token" not in cache.path.read_text(encoding="utf-8")


def test_cache_keeps_only_the_newest_months(cache):
    when = dt.datetime(2026, 11, 1, 9, 0)
    ym = "2024-01"
    for _ in range(ap.KEEP_MONTHS + 3):
        cache.put(ap.MonthEarnings(ym, 1, True), when)
        ym = ap.shift_month(ym, 1)
    assert len(cache.read()) == ap.KEEP_MONTHS and cache.get("2024-01") is None and cache.get("2024-04") is not None


@pytest.mark.parametrize("content", [
    "", "{", "[]", '{"months": []}', '{"months": {"2026-10": 5}}',
    '{"months": {"2026-10": {"net_cents": "12", "fetched_at": "2026-11-01T09:00:00"}}}',
    '{"months": {"2026-10": {"net_cents": 12, "fetched_at": "soon"}}}',
    '{"months": {"later": {"net_cents": 12, "fetched_at": "2026-11-01T09:00:00"}}}',
])
def test_a_missing_or_broken_cache_reads_as_empty(cache, content):
    cache.path.parent.mkdir(parents=True)
    cache.path.write_text(content, encoding="utf-8")
    assert cache.read() == {}
    cache.put(ap.MonthEarnings("2026-10", 1, False), dt.datetime(2026, 11, 1))  # and it can be written over
    assert cache.get("2026-10") is not None


def test_one_broken_entry_leaves_the_others(cache):
    cache.path.parent.mkdir(parents=True)
    cache.path.write_text(json.dumps({"months": {
        "2026-09": {"net_cents": 500, "final": True, "fetched_at": "2026-10-01T09:00:00"},
        "2026-10": {"net_cents": None, "fetched_at": "2026-11-01T09:00:00"}}}), encoding="utf-8")
    assert list(cache.read()) == ["2026-09"]
