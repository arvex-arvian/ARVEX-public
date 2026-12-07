"""Paper trader: fake money, public prices, no accounts, no keys, no real orders.

Run once a day (or hourly). Each run reads the latest daily candles, applies an
EMA 20/50 cross, and records pretend trades in ledger.csv and state.json.
Throwaway spike for ticket #1133; never imported by arvex/.
"""
import csv
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
STATE = HERE / "state.json"
LEDGER = HERE / "ledger.csv"
SYMBOL = "BTC-USD"
START_CASH = 10_000.0
FEE = 0.001  # 0.1% per side
SLIP = 0.0005


def fetch_closes(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=6mo&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.load(r)["chart"]["result"][0]
    pairs = [(t, c) for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"], strict=True) if c]
    return pairs


def ema(values, n):
    k = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def main():
    state = json.loads(STATE.read_text()) if STATE.exists() else {
        "cash": START_CASH, "coin": 0.0, "start_price": None, "first_run": None}
    pairs = fetch_closes(SYMBOL)
    closes = [c for _, c in pairs]
    price = closes[-1]
    fast, slow = ema(closes, 20), ema(closes, 50)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if state["start_price"] is None:
        state["start_price"], state["first_run"] = price, now
    long_signal = fast[-1] > slow[-1]
    action = "hold"
    if long_signal and state["coin"] == 0:
        buy_price = price * (1 + SLIP)
        state["coin"] = state["cash"] * (1 - FEE) / buy_price
        state["cash"] = 0.0
        action = "BUY"
    elif not long_signal and state["coin"] > 0:
        state["cash"] = state["coin"] * price * (1 - SLIP) * (1 - FEE)
        state["coin"] = 0.0
        action = "SELL"
    equity = state["cash"] + state["coin"] * price
    hold = START_CASH * price / state["start_price"]
    new = not LEDGER.exists()
    with LEDGER.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time_utc", "symbol", "price", "action", "equity", "buy_and_hold"])
        w.writerow([now, SYMBOL, f"{price:.2f}", action, f"{equity:.2f}", f"{hold:.2f}"])
    STATE.write_text(json.dumps(state, indent=2))
    print(f"{now} {SYMBOL} {price:.2f} {action} equity={equity:.2f} hold={hold:.2f} (PAPER)")


if __name__ == "__main__":
    sys.exit(main())
