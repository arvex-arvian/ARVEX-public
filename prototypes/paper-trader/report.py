"""Weekly paper-trading report: one paragraph plus an equity vs buy-and-hold chart (report.html)."""
import csv
from pathlib import Path

HERE = Path(__file__).parent


def main():
    rows = list(csv.DictReader((HERE / "ledger.csv").open()))
    eq = [float(r["equity"]) for r in rows]
    bh = [float(r["buy_and_hold"]) for r in rows]
    trades = sum(1 for r in rows if r["action"] in ("BUY", "SELL"))
    verdict = "ahead of" if eq[-1] > bh[-1] else "behind"
    text = (f"Paper test (fake $10,000, BTC-USD, EMA 20/50): {len(rows)} runs, {trades} trades. "
            f"Paper equity ${eq[-1]:,.2f} is {verdict} buy-and-hold ${bh[-1]:,.2f}. "
            "Too early to conclude anything: the gate is at least 30 days and 20 trades. Not advice.")
    lo, hi = min(eq + bh), max(eq + bh)
    span = (hi - lo) or 1
    n = max(len(rows) - 1, 1)

    def pts(v):
        return " ".join(f"{40 + 440 * i / n:.1f},{170 - 150 * (x - lo) / span:.1f}" for i, x in enumerate(v))

    svg = (f'<svg viewBox="0 0 500 200" style="width:100%;max-width:520px">'
           f'<polyline fill="none" stroke="#2a6fdb" stroke-width="2" points="{pts(eq)}"/>'
           f'<polyline fill="none" stroke="#e08a00" stroke-width="2" points="{pts(bh)}"/>'
           f'<text x="40" y="190" font-size="11" fill="#2a6fdb">Paper bot ${eq[-1]:,.0f}</text>'
           f'<text x="250" y="190" font-size="11" fill="#e08a00">Buy-and-hold ${bh[-1]:,.0f}</text></svg>')
    (HERE / "report.html").write_text(
        f'<!doctype html><meta charset="utf-8"><title>Paper trading report</title>'
        f'<body style="font:16px system-ui;max-width:600px;margin:16px auto"><h2>Paper trading report</h2>'
        f'<p>{text}</p>{svg}</body>')
    print(text)


if __name__ == "__main__":
    main()
