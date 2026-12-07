"""Chart analyst: reads public Binance price data and explains it. Analysis only.

Local only: numbers come from public Binance market data, nothing from a screen or account
is sent anywhere. No keys, no orders, no Buy/Sell clicks. Futures/leverage is explained, never traded.
"""
import json
import re
import urllib.request

SPOT = "https://api.binance.com/api/v3/klines"
FUT = "https://fapi.binance.com/fapi/v1"
INTERVALS = ("1m", "5m", "15m", "1h", "4h", "1d", "1w")
RISK = "Risk: this is analysis from past prices, not advice or a promise of profit; you place every order yourself."


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "arvex-analyst"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def ema(values, n):
    k = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(closes, n=14):
    gains = losses = 0.0
    for a, b in zip(closes[-n - 1:-1], closes[-n:], strict=True):
        d = b - a
        gains += max(d, 0)
        losses += max(-d, 0)
    return 100.0 if losses == 0 else 100 - 100 / (1 + gains / losses)


def atr(h, lo, c, n=14):
    trs = [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(1, len(c))]
    return sum(trs[-n:]) / n


def analyze(symbol="BTCUSDT", interval="1h"):
    kl = _get(f"{SPOT}?symbol={symbol}&interval={interval}&limit=200")
    h, lo, c = ([float(k[i]) for k in kl] for i in (2, 3, 4))
    price = c[-1]
    e20, e50 = ema(c, 20)[-1], ema(c, 50)[-1]
    r, a = rsi(c), atr(h, lo, c)
    support, resistance = min(lo[-50:]), max(h[-50:])
    trend = "up" if price > e20 > e50 else "down" if price < e20 < e50 else "mixed"
    notes = []
    if r >= 70:
        notes.append("RSI is high, so a pullback is more likely")
    elif r <= 30:
        notes.append("RSI is low, so a bounce is more likely")
    if a / price > 0.03:
        notes.append("moves are large right now, so be careful")
    signal = "the bot's rule (EMA 20 above EMA 50) would be long" if e20 > e50 else "the bot's rule would be flat"
    text = (f"{symbol} {interval}: price {price:,.2f}. Trend is {trend}: EMA 20 {e20:,.2f}, EMA 50 {e50:,.2f}. "
            f"RSI {r:.0f}. Recent support {support:,.2f}, resistance {resistance:,.2f}. "
            f"Typical swing per candle is {a:,.2f} ({100 * a / price:.1f}%). Rule check: {signal}. "
            + ("; ".join(notes).capitalize() + ". " if notes else "") + RISK)
    return {"symbol": symbol, "interval": interval, "price": price, "trend": trend, "rsi": r,
            "support": support, "resistance": resistance, "text": text}


def multi(symbol="BTCUSDT"):
    rows = [analyze(symbol, i) for i in ("15m", "1h", "4h", "1d")]
    line = ", ".join(f"{x['interval']} {x['trend']}" for x in rows)
    agree = len({x["trend"] for x in rows}) == 1
    return {"text": f"{symbol} across timeframes: {line}. " +
            ("They agree." if agree else "They disagree, so the picture is unclear.") + " " + RISK}


def leverage(symbol="BTCUSDT", lev=10):
    if lev < 1:
        return {"text": "Leverage must be at least 1x. 1x means no leverage."}
    price = float(_get(f"{FUT}/ticker/price?symbol={symbol}")["price"])
    mm = 0.004  # rough maintenance margin; real value depends on position size
    long_liq = price * (1 - 1 / lev + mm)
    short_liq = price * (1 + 1 / lev - mm)
    try:
        fr = float(_get(f"{FUT}/premiumIndex?symbol={symbol}")["lastFundingRate"]) * 100
        funding = f"Funding rate is {fr:.4f}% per 8 hours (longs pay if positive). "
    except OSError:
        funding = ""
    move = 100 / lev
    return {"text": f"At {lev}x on {symbol} (price {price:,.2f}) a long is liquidated near {long_liq:,.2f} "
            f"and a short near {short_liq:,.2f} (rough estimate). "
            f"A move of only about {move:.0f}% against you wipes the position. "
            f"{funding}Leverage can lose more than you can afford; this bot and ARVEX stay spot-only. " + RISK}


def ask(q):
    t = q.lower()
    filler = r"\b(analy[sz]e|trend|what|is|the|should|i|be|careful|here|check|leverage|liquidation|risk|on|of|at|x)\b"
    m = re.search(r"\b([a-z]{2,6})(?:usdt)?\b", re.sub(filler, " ", t))
    sym = (m.group(1).upper() if m else "BTC")
    sym = sym if sym.endswith("USDT") else sym + "USDT"
    if sym[:-4] in INTERVALS or not sym[:-4].isalpha():
        sym = "BTCUSDT"
    iv = next((i for i in INTERVALS if re.search(rf"\b{i}\b", t)), None)
    lv = re.search(r"(\d{1,3})\s*x", t)
    if "leverage" in t or "liquidation" in t or lv:
        return leverage(sym, int(lv.group(1)) if lv else 10)
    if "careful" in t or "trend" in t and not iv:
        return multi(sym)
    return analyze(sym, iv or "1h")
