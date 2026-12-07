"""Binance SPOT bot, EMA 20/50 cross. Spike for ticket #1133; never imported by arvex/.

Safe by default: testnet, dry-run, no keys needed for dry-run. Keys come only from .env
(git-ignored) and are never printed or logged. Spot only: no margin, futures or leverage.
Stop it any time by creating a file named KILL next to this script.
"""
import csv
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

HERE = Path(__file__).parent
STATE_DIR = HERE  # one state file per mode, so testnet and live never share a position
ORDERS = HERE / "orders.csv"
KILL = HERE / "KILL"
HALT = HERE / "HALT"
URLS = {"testnet": "https://testnet.binance.vision", "live": "https://api.binance.com"}


def load_env(path=HERE / ".env"):
    cfg = dict(os.environ)
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg


def settings(cfg):
    s = {
        "mode": cfg.get("BOT_MODE", "testnet").lower(),
        "dry_run": cfg.get("BOT_DRY_RUN", "true") != "false",  # exact: only the word false sends orders
        "symbol": cfg.get("SYMBOL", "BTCUSDT").upper(),
        "max_order": Decimal(cfg.get("MAX_ORDER_USDT", "25")),
        "max_exposure": Decimal(cfg.get("MAX_EXPOSURE_USDT", "50")),
        "daily_loss": Decimal(cfg.get("DAILY_LOSS_STOP_USDT", "10")),
        "key": cfg.get("BINANCE_API_KEY", ""),
        "secret": cfg.get("BINANCE_API_SECRET", ""),
    }
    if s["mode"] not in URLS:
        raise SystemExit("BOT_MODE must be testnet or live")
    if s["mode"] == "live" and cfg.get("BOT_LIVE_CONFIRM") != "I_UNDERSTAND_REAL_MONEY":
        raise SystemExit("Live mode needs BOT_LIVE_CONFIRM=I_UNDERSTAND_REAL_MONEY in .env (set by you only).")
    if not s["symbol"].endswith("USDT"):
        raise SystemExit("Only USDT spot pairs are allowed.")
    return s


def ema(values, n):
    k = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def signal(closes):
    """True = want to be long. Uses closed candles only."""
    if len(closes) < 60:
        return None
    return ema(closes, 20)[-1] > ema(closes, 50)[-1]


def step_round(qty, step):
    step = Decimal(step)
    return (Decimal(qty) / step).to_integral_value(rounding=ROUND_DOWN) * step


def check_buy(s, state, price):
    """Returns (ok, reason, usdt_to_spend). All hard limits live here."""
    if KILL.exists():
        return False, "KILL file present", Decimal(0)
    if HALT.exists():
        return False, "HALT (daily loss stop) present", Decimal(0)
    if Decimal(str(state["day_pnl"])) <= -s["daily_loss"]:
        HALT.write_text("daily loss stop hit")
        return False, "daily loss stop hit", Decimal(0)
    exposure = Decimal(str(state["qty"])) * Decimal(str(price))
    room = s["max_exposure"] - exposure
    spend = min(s["max_order"], room)
    if spend < Decimal("10"):  # Binance min notional is about 5-10 USDT
        return False, "no exposure room", Decimal(0)
    return True, "ok", spend


class BinanceError(SystemExit):
    """Binance answered with an HTTP error. status 4xx = rejected, 5xx = result unknown."""

    def __init__(self, status, body):
        super().__init__(f"Binance error {status}: {body[:200]}")
        self.status = status
        try:
            self.code = json.loads(body).get("code")
        except (ValueError, AttributeError):
            self.code = None


class Binance:
    def __init__(self, s):
        self.s, self.base = s, URLS[s["mode"]]

    def _open(self, req):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise BinanceError(e.code, e.read().decode()) from None

    def public(self, path, **params):
        return self._open(urllib.request.Request(f"{self.base}{path}?{urllib.parse.urlencode(params)}"))

    def signed(self, method, path, **params):
        params["timestamp"] = int(time.time() * 1000)
        q = urllib.parse.urlencode(params)
        sig = hmac.new(self.s["secret"].encode(), q.encode(), hashlib.sha256).hexdigest()
        req = urllib.request.Request(f"{self.base}{path}?{q}&signature={sig}", method=method,
                                     headers={"X-MBX-APIKEY": self.s["key"]})
        return self._open(req)


def log_order(row):
    new = not ORDERS.exists()
    with ORDERS.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "mode", "dry_run", "side", "symbol", "qty", "price", "note"])
        w.writerow(row)


def base_asset(symbol):
    return symbol[:-len("USDT")]


def net_bought(r, symbol):
    """Bought quantity after fees. Binance spot takes the fee from the bought asset, so the
    free balance is executedQty minus the commissions paid in that asset."""
    qty = Decimal(str(r["executedQty"]))
    for f in r.get("fills", []):
        if f.get("commissionAsset") == base_asset(symbol):
            qty -= Decimal(str(f["commission"]))
    return float(qty)


def balances(api, symbol):
    """(free, locked) of the base asset. Locked coins are still ours, e.g. held by an open order."""
    asset = base_asset(symbol)
    for b in api.signed("GET", "/api/v3/account")["balances"]:
        if b["asset"] == asset:
            return Decimal(b["free"]), Decimal(b.get("locked", "0"))
    return Decimal(0), Decimal(0)


def notify(cfg, text):
    """ntfy push. The topic comes from the environment only; no topic means no push."""
    topic = cfg.get("ARVEX_NTFY_TOPIC", "").strip()
    if not topic:
        return
    base = cfg.get("ARVEX_NTFY_URL", "").strip() or "https://ntfy.sh"
    headers = {"Title": "Binance bot"}
    if cfg.get("ARVEX_NTFY_TOKEN"):
        headers["Authorization"] = "Bearer " + cfg["ARVEX_NTFY_TOKEN"]
    req = urllib.request.Request(f"{base.rstrip('/')}/{urllib.parse.quote(topic)}", data=text.encode(),
                                 method="POST", headers=headers)
    try:
        urllib.request.urlopen(req, timeout=10).close()
    except (OSError, ValueError):
        print("ntfy push failed")  # a failed push never stops the bot


def state_path(s, live_send):
    return STATE_DIR / (f"state-{s['mode']}.json" if live_send else "state-dry.json")


def save(state, path):
    path.write_text(json.dumps(state, indent=2))


def live_order(api, state, cfg, path, **params):
    """Send one real order. The state is saved as pending first, so an unknown result blocks
    the next run instead of risking a second order. Only a 4xx rejection by Binance proves
    nothing was placed, so only then is the mark removed. A 5xx, a timeout or a dropped
    connection keeps it and sends a push."""
    state["pending"] = f"{params['side']} sent at {int(time.time())}, result unknown"
    save(state, path)
    try:
        r = api.signed("POST", "/api/v3/order", **params)
    except BinanceError as e:
        if 400 <= e.status < 500:
            state.pop("pending", None)
            save(state, path)
            notify(cfg, f"{params['side']} {params['symbol']} rejected by Binance ({e.status}, code {e.code}); "
                        "nothing placed. Check the bot.")
        else:
            notify(cfg, f"{params['side']} {params['symbol']}: result unknown (Binance {e.status}). "
                        "Bot paused, check Binance.")
        raise
    except BaseException:
        notify(cfg, f"{params['side']} {params['symbol']}: result unknown (no answer). Bot paused, check Binance.")
        raise
    state.pop("pending", None)
    return r


def kill_stop(api, cfg, s, live_send, now):
    """KILL file: cancel open orders (live-send only), push, log, and place nothing."""
    note = "KILL: nothing placed"
    if live_send:
        try:
            api.signed("DELETE", "/api/v3/openOrders", symbol=s["symbol"])
            note = "KILL: open orders cancelled"
        except BinanceError as e:
            if e.status == 400 and e.code == -2011:  # Binance: nothing to cancel
                note = "KILL: no open orders"
            else:
                notify(cfg, f"KILL file present but cancelling open orders FAILED ({e.status}). Check Binance.")
                raise
        except OSError:  # network down, timeout
            notify(cfg, "KILL file present but cancelling open orders FAILED (no answer from Binance). Check Binance.")
            raise
        notify(cfg, f"{note} on {s['symbol']}")
    log_order([now, s["mode"], s["dry_run"], "KILL", s["symbol"], 0, 0, note])
    print(note)


def main():
    cfg = load_env()
    s = settings(cfg)
    api = Binance(s)
    live_send = not s["dry_run"]
    if live_send and not (s["key"] and s["secret"]):
        raise SystemExit("BOT_DRY_RUN=false needs keys in .env")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if KILL.exists():  # first of all, before any state check: no BUY or SELL goes out
        kill_stop(api, cfg, s, live_send, now)
        return
    state_file = state_path(s, live_send)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    state = (json.loads(state_file.read_text()) if state_file.exists()
             else {"qty": 0.0, "cost": 0.0, "day": today, "day_pnl": 0.0})
    if state.get("pending"):
        msg = f"Last order is unconfirmed ({state['pending']}). Check Binance, fix the state file, remove 'pending'."
        notify(cfg, "Bot paused: " + msg)
        raise SystemExit(msg)
    if state["day"] != today:
        state.update(day=today, day_pnl=0.0)
        HALT.unlink(missing_ok=True)
    # Price history is read-only public data, so it always comes from the main site (testnet has few candles).
    kl = Binance({**s, "mode": "live"}).public("/api/v3/klines", symbol=s["symbol"], interval="1d", limit=120)
    if not kl:
        print("no candles returned")
        return
    closes = [float(k[4]) for k in kl[:-1]]  # drop the still-open candle
    price = Decimal(str(kl[-1][4]))
    want_long = signal(closes)
    if want_long is None:
        print("not enough candles")
        return
    tag = (s["mode"], s["dry_run"])
    if want_long and state["qty"] == 0:
        ok, why, spend = check_buy(s, state, price)
        if not ok:
            log_order([now, *tag, "BUY", s["symbol"], 0, price, f"blocked: {why}"])
            print("BUY blocked:", why)
            return
        qty = float(spend / price)
        spent = float(spend)
        if live_send:
            r = live_order(api, state, cfg, state_file, symbol=s["symbol"],
                           side="BUY", type="MARKET", quoteOrderQty=str(spend))
            qty = net_bought(r, s["symbol"])
            spent = float(r["cummulativeQuoteQty"])
        state.update(qty=qty, cost=spent)
        save(state, state_file)
        log_order([now, *tag, "BUY", s["symbol"], qty, price, "sent" if live_send else "dry-run"])
        print("BUY", qty, "at", price, "(sent)" if live_send else "(dry-run)")
        if live_send:
            notify(cfg, f"BUY {qty} {s['symbol']} at {price} ({s['mode']})")
    elif not want_long and state["qty"] > 0:
        qty = state["qty"]
        proceeds = float(Decimal(str(qty)) * price)
        if live_send:
            try:
                info = api.public("/api/v3/exchangeInfo", symbol=s["symbol"])["symbols"][0]["filters"]
                step = next(f["stepSize"] for f in info if f["filterType"] == "LOT_SIZE")
                free, locked = balances(api, s["symbol"])
            except (BinanceError, OSError) as e:  # e.g. 401 on /account: the long stays open, so say so
                notify(cfg, f"SELL could not start ({getattr(e, 'status', 'no answer')}); the long is still open. "
                            "Check the keys and Binance.")
                raise
            want = Decimal(str(qty))
            sell_qty = step_round(min(want, free), step)
            if free + locked < Decimal(step):  # not even one step left anywhere: the position is really gone
                state.update(qty=0.0, cost=0.0)
                save(state, state_file)
                log_order([now, *tag, "SELL", s["symbol"], 0, price, "position gone: reset to flat, no P/L booked"])
                notify(cfg, f"Position gone: no {base_asset(s['symbol'])} left (free or locked). "
                            "Reset to flat, no P/L booked.")
                print("position gone, reset to flat, no P/L booked")
                return
            if sell_qty == 0 or want - free > want * Decimal("0.001"):
                # free coins are short (maybe locked by an open order): no part-sale, no false loss, state kept
                msg = f"free {free} (locked {locked}) is below the held {want} by more than a fee; SELL not sent"
                log_order([now, *tag, "SELL", s["symbol"], 0, price, f"blocked: {msg}"])
                notify(cfg, "SELL blocked: " + msg)
                raise SystemExit(msg)
            r = live_order(api, state, cfg, state_file, symbol=s["symbol"],
                           side="SELL", type="MARKET", quantity=str(sell_qty))
            proceeds = float(r["cummulativeQuoteQty"])
        pnl = proceeds - state["cost"]
        state.update(qty=0.0, cost=0.0, day_pnl=state["day_pnl"] + pnl)
        save(state, state_file)
        log_order([now, *tag, "SELL", s["symbol"], qty, price, f"pnl={pnl:.2f}"])
        print("SELL", qty, "at", price, f"pnl={pnl:.2f}", "(sent)" if live_send else "(dry-run)")
        if live_send:
            notify(cfg, f"SELL {qty} {s['symbol']} at {price}, pnl {pnl:.2f} ({s['mode']})")
    else:
        print("hold", "long" if state["qty"] else "flat")
        save(state, state_file)


if __name__ == "__main__":
    sys.exit(main())
