"""Bug watch feed: the PC's health and the API spend (moved out of bug_watch_feed.py in #1772)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from bug_watch_feed_log import KEEP

from arvex import hardware  # (memory numbers, the same as "what can this PC run?")
from arvex.config import PROJECT_ROOT

VITALS_KEEP = 360  # one reading per run: six hours at one a minute


# ---- health -----------------------------------------------------------------------------------------------------

def _is_arvex(cmdline: list[str] | None) -> bool:
    """`python -m arvex ...`: the way run.bat, the starter and the phone start it."""
    cmd = cmdline or []
    return any(a == "-m" and b == "arvex" for a, b in zip(cmd, cmd[1:], strict=False))


def read_health(prev_vitals: list, now: float, psutil_module=None, sample: float = 1.0, sleep=time.sleep,
                folder: Path = PROJECT_ROOT) -> dict:
    """Running, memory (arvex/hardware.py), CPU over `sample` seconds, and one more vitals reading."""
    if psutil_module is None:
        import psutil as psutil_module
    hw = hardware.read_hardware(folder, psutil_module, gpu=lambda: None)  # no nvidia-smi call every minute
    procs = []
    for p in psutil_module.process_iter(["cmdline"]):
        try:
            if _is_arvex(p.info.get("cmdline")):
                procs.append(p)
        except Exception:  # noqa: BLE001  (a process can vanish or refuse between the list and the read)
            continue
    psutil_module.cpu_percent(None)
    for p in procs:
        try:
            p.cpu_percent(None)
        except Exception:  # noqa: BLE001
            pass
    sleep(sample)
    cpu = float(psutil_module.cpu_percent(None))
    threads = psutil_module.cpu_count() or 1
    a_cpu = 0.0
    for p in procs:
        try:
            a_cpu += float(p.cpu_percent(None)) / threads
        except Exception:  # noqa: BLE001
            pass
    vitals = [v for v in prev_vitals if isinstance(v, list) and len(v) == 4][-(VITALS_KEEP - 1):]
    vitals.append([round(now, 1), round(cpu, 1), hw.ram_free_gb, round(a_cpu, 1)])
    return {"running": bool(procs), "ram_free_gb": round(hw.ram_free_gb, 1), "ram_total_gb": round(hw.ram_total_gb),
            "cpu": round(cpu, 1), "vitals": vitals}


# ---- money ------------------------------------------------------------------------------------------------------

def read_spend(usage: Path, credit: Path, now: float) -> dict | None:
    """API dollars from ARVEX's usage ledger: today, this month, today's running total and what it went on."""
    try:
        text = usage.read_text(encoding="utf-8")
    except OSError:
        return None
    local = datetime.fromtimestamp(now).astimezone()
    today, month = local.strftime("%Y-%m-%d"), local.strftime("%Y-%m")
    api = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
            at = datetime.fromisoformat(r["time"])
            if at.tzinfo is None:
                at = at.astimezone()
            at = at.astimezone(local.tzinfo)
            if r.get("source") == "api":
                api.append((at, float(r.get("cost_usd") or 0), f'{r.get("kind", "?")} · {r.get("model", "?")}'))
        except (ValueError, KeyError, TypeError):
            continue
    day = [r for r in api if r[0].strftime("%Y-%m-%d") == today]
    run, series, by = 0.0, [], {}
    for at, cost, kind in day:
        run += cost
        series.append([at.timestamp(), round(run, 4)])
        n, c = by.get(kind, (0, 0.0))
        by[kind] = (n + 1, c + cost)
    out = {"today": round(run, 4), "month": round(sum(r[1] for r in api if r[0].strftime("%Y-%m") == month), 4),
           "answers_today": len(day), "series": series[-KEEP:],
           "by_kind": sorted(([k, n, round(c, 4)] for k, (n, c) in by.items()), key=lambda x: -x[2])}
    try:  # optional {"balance_usd": 20.0, "as_of": "2026-10-28T13:00:00+11:00"}, typed in by hand
        c = json.loads(credit.read_text(encoding="utf-8"))
        since = datetime.fromisoformat(c["as_of"])
        out["left"] = round(float(c["balance_usd"]) - sum(r[1] for r in api if r[0] >= since), 2)
        out["start"] = float(c["balance_usd"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return out
