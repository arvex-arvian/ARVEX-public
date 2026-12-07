"""Trading Watch: read-only local page that shows the paper and Binance bots. 127.0.0.1 only.

Reads orders.csv, state-<mode>.json (state-dry.json in dry-run) and the paper bot's ledger.csv. No keys, no buttons.
Run: python server.py   then open http://127.0.0.1:8790
"""
import csv
import json
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import analyst

HERE = Path(__file__).parent
BOT = HERE.parent
PAPER = BOT.parent / "paper-trader"
PORT = 8790
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}  # blocks DNS-rebinding from web pages
ALLOWED_ORIGINS = {f"http://{h}" for h in ALLOWED_HOSTS}


def read_csv(path):
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def candles(symbol="BTCUSDT", limit=120):
    url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1d&limit={limit}"
    with urllib.request.urlopen(url, timeout=20) as r:
        return [{"t": k[0], "c": float(k[4])} for k in json.load(r)]


def env_limits():
    out = {"MAX_ORDER_USDT": "25", "MAX_EXPOSURE_USDT": "50", "DAILY_LOSS_STOP_USDT": "10",
           "BOT_MODE": "testnet", "BOT_DRY_RUN": "true"}
    env = BOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() in out and not line.lstrip().startswith("#"):
                out[k.strip()] = v.strip()
    return out  # never includes keys: only the five names above are read


def payload():
    limits = env_limits()
    # the bot keeps dry-run and sent positions in separate files
    mode = limits["BOT_MODE"].lower()
    state_name = f"state-{mode}.json" if limits["BOT_DRY_RUN"] == "false" else "state-dry.json"
    try:
        cs = candles()
        err = None
    except OSError as e:
        cs, err = [], str(e)
    return {
        "candles": cs, "error": err,
        "orders": read_csv(BOT / "orders.csv")[-50:],
        "paper": read_csv(PAPER / "ledger.csv"),
        "state": read_json(BOT / state_name, {"qty": 0, "cost": 0, "day_pnl": 0}),
        "limits": limits,
        "kill": (BOT / "KILL").exists(), "halt": (BOT / "HALT").exists(),
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        origin, site = self.headers.get("Origin"), self.headers.get("Sec-Fetch-Site")
        # no-cors GETs from other sites send no Origin, so Sec-Fetch-Site is checked too
        if (self.headers.get("Host") not in ALLOWED_HOSTS
                or (origin is not None and origin not in ALLOWED_ORIGINS)
                or site not in (None, "same-origin", "none")):
            self.send_error(403, "forbidden")
            return
        if self.path.startswith("/api/data"):
            body, ctype = json.dumps(payload()).encode(), "application/json"
        elif self.path.startswith("/api/ask"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q", [""])[0][:200]
            try:
                out = analyst.ask(q)
            except OSError as e:
                out = {"text": f"I could not reach Binance's public data: {e}"}
            except (ValueError, KeyError, IndexError):  # bad JSON, empty list or an unexpected reply from Binance
                out = {"text": "Binance sent a reply I could not read. Try again in a moment."}
            body, ctype = json.dumps(out).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            body, ctype = (HERE / "index.html").read_bytes(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"Trading Watch on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
