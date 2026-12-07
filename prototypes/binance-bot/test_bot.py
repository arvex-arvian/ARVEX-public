import json
import urllib.request
from decimal import Decimal

import bot
import pytest

S = {"max_order": Decimal(25), "max_exposure": Decimal(50), "daily_loss": Decimal(10)}


def st(qty=0.0, pnl=0.0):
    return {"qty": qty, "cost": 0, "day": "x", "day_pnl": pnl}


def test_buy_ok_capped_at_max_order():
    ok, _, spend = bot.check_buy(S, st(), 100)
    assert ok and spend == 25


def test_exposure_cap():
    ok, why, _ = bot.check_buy(S, st(qty=0.5), 100)  # already 50 USDT held
    assert not ok and "room" in why


def test_daily_loss_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "HALT", tmp_path / "HALT")
    ok, why, _ = bot.check_buy(S, st(pnl=-10), 100)
    assert not ok and "loss" in why


def test_kill_switch(tmp_path, monkeypatch):
    k = tmp_path / "KILL"
    k.write_text("x")
    monkeypatch.setattr(bot, "KILL", k)
    assert not bot.check_buy(S, st(), 100)[0]


def test_live_needs_confirm():
    with pytest.raises(SystemExit):
        bot.settings({"BOT_MODE": "live"})


def test_defaults_are_safe():
    s = bot.settings({})
    assert s["mode"] == "testnet" and s["dry_run"]


def test_only_usdt_pairs():
    with pytest.raises(SystemExit):
        bot.settings({"SYMBOL": "BTCEUR"})


def test_step_round():
    assert bot.step_round("0.123456", "0.00001") == Decimal("0.12345")


def test_dry_run_flag_is_exact_match():
    for v in ("False", "FALSE", "no", "0", "", "true"):
        assert bot.settings({"BOT_DRY_RUN": v})["dry_run"], v
    assert not bot.settings({"BOT_DRY_RUN": "false"})["dry_run"]


# --- main() flow with a fake exchange: never touches the network ---
def http_error(status, code=None):
    body = json.dumps({"code": code, "msg": "x"}) if code is not None else "{}"
    return bot.BinanceError(status, body)


class FakeApi:
    sent = []
    closes = []
    free = "0.000999"
    locked = "0"
    fail = {}  # path -> exception to raise

    def __init__(self, s):
        self.s = s

    def public(self, path, **p):
        if "klines" in path:
            return [[0, 0, 0, 0, str(c)] for c in FakeApi.closes]
        return {"symbols": [{"filters": [{"filterType": "LOT_SIZE", "stepSize": "0.00001"}]}]}

    def signed(self, method, path, **p):
        FakeApi.sent.append((method, path, p))
        if path in FakeApi.fail:
            raise FakeApi.fail[path]
        if path == "/api/v3/account":
            return {"balances": [{"asset": "BTC", "free": FakeApi.free, "locked": FakeApi.locked}]}
        if path == "/api/v3/openOrders":
            return []
        if p["side"] == "BUY":
            return {"executedQty": "0.001", "cummulativeQuoteQty": "100",
                    "fills": [{"commission": "0.000001", "commissionAsset": "BTC"}]}
        return {"cummulativeQuoteQty": "99"}


class _P:  # the state files, resolved when used because the fixture moves STATE_DIR
    def __init__(self, name):
        self.name = name

    def __getattr__(self, attr):
        return getattr(bot.STATE_DIR / self.name, attr)


SENT = _P("state-testnet.json")
DRY = _P("state-dry.json")
LIVE_ENV = {"BOT_DRY_RUN": "false", "BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "ARVEX_NTFY_TOPIC": "t"}


class Resp:
    def close(self):
        pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "STATE_DIR", tmp_path)
    for n in ("ORDERS", "KILL", "HALT"):
        monkeypatch.setattr(bot, n, tmp_path / n.lower())
    FakeApi.sent = []
    FakeApi.fail = {}
    FakeApi.free, FakeApi.locked = "0.000999", "0"
    FakeApi.closes = [100 + i for i in range(120)]  # rising: want long
    monkeypatch.setattr(bot, "load_env", lambda: dict(LIVE_ENV))
    monkeypatch.setattr(bot, "Binance", FakeApi)
    pushes = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: pushes.append(req) or Resp())
    return pushes


def today():
    return bot.datetime.now(bot.timezone.utc).strftime("%Y-%m-%d")


def long_state(path=None, qty=0.000999):
    (path or SENT).write_text(json.dumps({"qty": qty, "cost": 100.0, "day": today(), "day_pnl": 0.0}))
    FakeApi.closes = [200 - i for i in range(120)]  # falling: want flat


def orders_sent():
    return [p for _, path, p in FakeApi.sent if path == "/api/v3/order"]


def test_buy_stores_quantity_after_fee(env):
    bot.main()
    assert json.loads(SENT.read_text())["qty"] == pytest.approx(0.000999)


def test_sell_uses_free_balance_not_bought_quantity(env):
    long_state()
    bot.main()
    sell = orders_sent()[0]
    assert sell["side"] == "SELL" and sell["quantity"] == "0.00099"
    assert json.loads(SENT.read_text())["qty"] == 0.0


def test_4xx_rejected_sell_clears_pending_and_stays_retryable(env):
    long_state()
    FakeApi.fail["/api/v3/order"] = http_error(400, -1013)
    with pytest.raises(SystemExit):
        bot.main()
    saved = json.loads(SENT.read_text())
    assert "pending" not in saved and saved["qty"] == 0.000999


def test_5xx_on_buy_keeps_pending_pushes_and_next_run_does_not_buy_again(env):
    FakeApi.fail["/api/v3/order"] = http_error(503)
    with pytest.raises(SystemExit):
        bot.main()
    assert "pending" in json.loads(SENT.read_text())
    assert any(b"unknown" in r.data for r in env)
    FakeApi.fail = {}
    FakeApi.sent = []
    with pytest.raises(SystemExit, match="unconfirmed"):
        bot.main()
    assert orders_sent() == []
    assert any(b"paused" in r.data for r in env)  # blocked run also pushes


def test_timeout_leaves_pending_pushes_and_blocks_next_run(env):
    FakeApi.fail["/api/v3/order"] = TimeoutError()
    with pytest.raises(TimeoutError):
        bot.main()
    assert "pending" in json.loads(SENT.read_text())
    assert any(b"unknown" in r.data for r in env)
    with pytest.raises(SystemExit, match="unconfirmed"):
        bot.main()


def test_kill_cancels_open_orders_and_places_nothing(env):
    bot.KILL.write_text("x")
    bot.main()
    assert ("DELETE", "/api/v3/openOrders", {"symbol": "BTCUSDT"}) in FakeApi.sent
    assert orders_sent() == []
    assert any(b"KILL" in r.data for r in env)
    assert "KILL" in bot.ORDERS.read_text()


def test_kill_does_not_sell_an_open_position(env):
    long_state()
    bot.KILL.write_text("x")
    bot.main()
    assert orders_sent() == []


def test_kill_runs_before_the_pending_check(env):
    long_state()
    state = json.loads(SENT.read_text())
    SENT.write_text(json.dumps({**state, "pending": "BUY sent, unknown"}))
    bot.KILL.write_text("x")
    bot.main()  # no "unconfirmed" exit: the cancel still goes out
    assert ("DELETE", "/api/v3/openOrders", {"symbol": "BTCUSDT"}) in FakeApi.sent


def test_kill_with_nothing_to_cancel_is_success(env):
    FakeApi.fail["/api/v3/openOrders"] = http_error(400, -2011)
    bot.KILL.write_text("x")
    bot.main()
    assert orders_sent() == []
    assert "no open orders" in bot.ORDERS.read_text()


def test_kill_cancel_failure_is_not_hidden(env):
    FakeApi.fail["/api/v3/openOrders"] = http_error(503)
    bot.KILL.write_text("x")
    with pytest.raises(SystemExit):
        bot.main()
    assert any(b"FAILED" in r.data for r in env)


def test_kill_does_not_call_exchange_in_dry_run(env, monkeypatch):
    monkeypatch.setattr(bot, "load_env", lambda: {})
    bot.KILL.write_text("x")
    bot.main()
    assert FakeApi.sent == [] and env == []


def test_sell_refused_when_free_balance_is_far_short(env):
    long_state()
    FakeApi.free = "0.0005"
    with pytest.raises(SystemExit, match="not sent"):
        bot.main()
    assert orders_sent() == []
    saved = json.loads(SENT.read_text())
    assert saved["qty"] == 0.000999 and saved["day_pnl"] == 0.0
    assert any(b"SELL blocked" in r.data for r in env)


def test_zero_free_balance_resets_to_flat_instead_of_wedging(env):
    long_state()
    FakeApi.free = "0"
    bot.main()
    assert orders_sent() == []
    saved = json.loads(SENT.read_text())
    assert saved["qty"] == 0.0 and saved["day_pnl"] == 0.0


def test_dry_run_position_cannot_cause_a_sent_sell(env, monkeypatch):
    monkeypatch.setattr(bot, "load_env", lambda: {})
    long_state(DRY)
    bot.main()  # dry-run sells its own position, sends nothing
    assert FakeApi.sent == [] and json.loads(DRY.read_text())["qty"] == 0.0
    long_state(DRY)
    monkeypatch.setattr(bot, "load_env", lambda: dict(LIVE_ENV))
    FakeApi.closes = [200 - i for i in range(120)]
    bot.main()  # live-send run reads the other file: flat, so no SELL
    assert orders_sent() == []
    assert not SENT.exists() or json.loads(SENT.read_text())["qty"] == 0.0


def test_empty_kline_reply_is_handled(env):
    FakeApi.closes = []
    bot.main()
    assert orders_sent() == []


def test_ntfy_push_on_sent_order_uses_env_topic(env):
    bot.main()
    assert len(env) == 1 and env[0].full_url == "https://ntfy.sh/t" and b"BUY" in env[0].data


def test_no_push_without_topic_or_in_dry_run(env, monkeypatch):
    monkeypatch.setattr(bot, "load_env", lambda: {})
    bot.main()
    bot.notify({}, "x")
    assert env == []


def test_locked_coins_are_not_a_vanished_position(env):
    long_state()
    FakeApi.free, FakeApi.locked = "0", "0.000999"  # all coins locked by an open order
    with pytest.raises(SystemExit, match="not sent"):
        bot.main()
    assert orders_sent() == []
    saved = json.loads(SENT.read_text())
    assert saved["qty"] == 0.000999  # state kept: no reset, so no second BUY later
    assert any(b"SELL blocked" in r.data for r in env)


def test_reset_to_flat_push_says_position_gone_no_pnl(env):
    long_state()
    FakeApi.free = "0"
    bot.main()
    assert any(b"Position gone" in r.data and b"no P/L booked" in r.data for r in env)


def test_testnet_and_live_do_not_share_a_position(env, monkeypatch):
    long_state()  # testnet long
    monkeypatch.setattr(bot, "load_env", lambda: {**LIVE_ENV, "BOT_MODE": "live",
                                                  "BOT_LIVE_CONFIRM": "I_UNDERSTAND_REAL_MONEY"})
    bot.main()  # live run must not see the testnet long, so it does not SELL it
    assert orders_sent() == []
    assert json.loads(SENT.read_text())["qty"] == 0.000999  # testnet file untouched
    assert (bot.STATE_DIR / "state-live.json").exists()


def test_4xx_rejected_sell_pushes(env):
    long_state()
    FakeApi.fail["/api/v3/order"] = http_error(400, -1013)
    with pytest.raises(SystemExit):
        bot.main()
    assert any(b"rejected" in r.data for r in env)


def test_401_on_account_pushes_while_long(env):
    long_state()
    FakeApi.fail["/api/v3/account"] = http_error(401, -2015)
    with pytest.raises(SystemExit):
        bot.main()
    assert orders_sent() == [] and any(b"could not start" in r.data for r in env)


def test_kill_with_network_down_pushes(env):
    FakeApi.fail["/api/v3/openOrders"] = OSError("network down")
    bot.KILL.write_text("x")
    with pytest.raises(OSError):
        bot.main()
    assert any(b"FAILED" in r.data for r in env)
