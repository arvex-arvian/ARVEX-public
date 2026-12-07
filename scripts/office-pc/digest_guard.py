"""Still-stuck digest (#1515): one push that keeps coming back while the office is stuck.

Plain script, no Claude, run by the Delivery Lead every 10 minutes. The other guards say a problem once. That is
how the queue stayed empty from 9 to 11 Nov after a single push. This one looks at what is stuck right now and
sends ONE combined push: when something new is stuck, then every hour while anything lasts (not between 11pm and
7am), and one "all clear" when the list has been empty for two rounds (held till 7am at night too), so a problem
that flaps for one round is not two pushes.

What counts as stuck:
- approved PRs (ready-to-merge) that have waited over an hour, each with its blocker (digest_blockers.py, #2322);
- sent-back PRs (changes-requested) with no change for a day;
- tickets with `office-queue` that can never start: the label was put on by the office robot, and the ticket's
  milestone is not one the robot may queue (OFFICE_MILESTONES, the one list since #1593). The manager ignores that label, so the
  ticket looks queued and is not (#1517);
- nothing queued that can start, while the office is on;
- runner slots free with 0 jobs waiting while PRs are open ("slots idle with N open PRs"), and sent-back PRs that
  had all their fresh fix rounds and need a person, both from fresh_rounds.py (#1659);
- the office paused by the usage burn guard (its pause ticket is still open);
- a Delivery Lead round that took over 10 minutes, so the next one was skipped;
- the office PC's disk under 15 GB free (under 3 GB it says "almost full").

Every push ends with "Jobs cut off mid-way: N in the last 24 hours" (0 is shown as 0), and the health page has a row
for it (#1617).

The queue is read every round, so an empty queue is pushed within 20 minutes. Who put `office-queue` on a ticket
costs one timeline call, so it is kept in `state` and read again only for a ticket that is new or has changed.
"""
from __future__ import annotations

import contextlib
import pathlib
import shutil
import sqlite3
import sys
import time
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
# digest_problems.py sits next to this file (#1779); its names are re-exported here for the callers and tests
import digest_problems as dp  # noqa: E402
from digest_problems import DAY, FRESH_MAX_AGE, HOLD, HOUR, _labels, fresh_problems, pr_problems, queue_problems  # noqa: E402,F401,E501

REPEAT = HOUR
CLEAR_ROUNDS = 2
DISK_LOW_GB = 15  # warn here: Docker's disk and the page file can take 10 GB in an hour
DISK_CRITICAL_GB = 3
DB = r"file:C:\gitea\data\gitea.db?mode=ro"
CANCELLED = 3  # Gitea task status: cancelled. A job that was running when its runner or a stop ended it is one.
DISK_GUARD_STATE = pathlib.Path(r"C:\Users\dilsh\ARVEX\data\disk_guard.json")  # written by scripts/disk_guard.py


def read_queue(call, seen: dict[str, list] | None = None) -> dict[str, str]:
    """`seen` is {ticket number: [updated_at, who queued it]} from earlier rounds; it is updated in place."""
    seen = {} if seen is None else seen

    def var(name: str, default: str = "") -> str:
        try:
            return (call("GET", f"/actions/variables/{name}") or {}).get("data") or default
        except urllib.error.HTTPError as err:
            if err.code == 404:  # a variable that isn't set
                return default
            raise  # any other failure: check() keeps the last answer instead of guessing

    if var("OFFICE_AUTOPILOT", "true").strip().lower() != "true":
        return {}  # the office is off on purpose: an empty queue is not a problem
    bot, owner = var("OFFICE_QUEUE_BOT", "arvex-bot"), var("OFFICE_OWNER", "dilshan")
    bot_milestones = {m.strip() for m in var("OFFICE_MILESTONES").split(",") if m.strip()}
    tickets, page = [], 1
    while True:
        batch = call("GET", f"/issues?state=open&type=issues&labels=office-queue&limit=50&page={page}")
        tickets += batch
        if len(batch) < 50:
            break
        page += 1
    queued_by = {}
    for t in tickets:
        if _labels(t) & HOLD or t["user"]["login"] == owner:
            continue
        key, stamp = str(t["number"]), t.get("updated_at") or ""
        if key not in seen or seen[key][0] != stamp:  # new, or changed since (a label edit moves updated_at)
            who = ""
            for e in call("GET", f"/issues/{t['number']}/timeline?limit=100"):
                if e.get("type") == "label" and (e.get("label") or {}).get("name") == "office-queue":
                    who = e["user"]["login"]
            seen[key] = [stamp, who]
        queued_by[t["number"]] = seen[key][1]
    for key in set(seen) - {str(t["number"]) for t in tickets}:  # left the queue: forget it
        del seen[key]
    return queue_problems(tickets, queued_by, bot, bot_milestones, owner)


def read_cut_off(now: float, db_path: str = DB) -> int:
    """Jobs cut off mid-way in the last 24 hours (#1617): tasks that had started and ended as cancelled. An estimate:
    a person cancelling a run by hand counts too. The share of usage lost is not in Gitea, so it is not guessed."""
    with contextlib.closing(sqlite3.connect(db_path, uri=True, timeout=20)) as db:
        return db.execute("select count(*) from action_task where status=? and started>0 and stopped>?",
                          (CANCELLED, int(now - DAY))).fetchone()[0]


def read_last_audit(call, now: float) -> str | None:
    """#1646: the newest `Security audit YYYY-MM-DD` ticket up to the day of `now`, open or closed. None: never ran."""
    titles = []
    for page in range(1, 11):  # newest first, 500 at most
        batch = call("GET", f"/issues?state=all&type=issues&q=Security%20audit&limit=50&page={page}")
        titles += dp.audit_titles(batch)  # #2203: only the audit's own authors count
        if len(batch) < 50:
            break
    return dp.last_audit(titles, dp.local_day(now))


def cut_off_line(count: int | None) -> str:
    return "" if count is None else f"Jobs cut off mid-way: {count} in the last 24 hours."


def decide(found: dict[str, str], state: dict, now: float) -> tuple[str | None, str | None]:
    """(title, message) to push now, or (None, None). Remembers what was told in `state`."""
    known = set(state.get("keys", []))
    hour = time.localtime(now).tm_hour
    night = hour >= 23 or hour < 7
    if not found:
        if not known:
            return None, None
        state["empty"] = state.get("empty", 0) + 1
        if state["empty"] >= CLEAR_ROUNDS and not night:
            state.clear()
            return "ARVEX office: all clear", "Nothing is stuck in the office any more."
        return None, None  # wait: one empty round may be a flap, and the night is quiet
    state.pop("empty", None)
    new = set(found) - known
    state["keys"] = sorted(found)
    # #1543: sent-back PRs alone are not urgent; the fix rounds work on them. Repeat that once a day, not hourly.
    repeat = DAY if set(found) <= {"sent_back", "audit", "empty"} else REPEAT  # #1646, #1763: not urgent
    if new or (now - state.get("told", 0) >= repeat and not night):
        state["told"] = now
        lines = [found[k] for k in sorted(found)]
        return f"ARVEX office: {len(lines)} thing(s) stuck", " ".join(lines)
    return None, None


def free_gb(drive: str = "C:\\") -> float | None:
    try:
        return shutil.disk_usage(drive).free / 2**30
    except OSError:
        return None


def disk_problem(free: float | None) -> str | None:
    """The office PC's disk (#1528): on 11 Nov it filled twice, and Docker, the runners and the office stopped."""
    if free is None or free >= DISK_LOW_GB:
        return None
    if free < DISK_CRITICAL_GB:
        return (f"The office PC's disk is almost full: {free:.1f} GB free. Docker, the runners and Gitea stop "
                "working when it runs out.")
    return f"The office PC's disk is getting full: {free:.0f} GB free (under {DISK_LOW_GB} GB)."


def check(call, push, log, state: dict, prs: list[dict], last_round_seconds: float | None = None,
          now: float | None = None, free: float | None = None,
          disk_guard_state: pathlib.Path | None = None, cut_off: int | None = None) -> list[str]:
    now = time.time() if now is None else now
    st = state.setdefault("digest", {})
    found = pr_problems(prs, now, st.setdefault("pr_first_seen", {}), dp.digest_blockers.why(state, now))  # #2322
    try:
        st["queue"] = read_queue(call, st.setdefault("queued_by", {}))
    except Exception as err:  # noqa: BLE001 - keep the last answer; the PR half still runs
        log(f"digest: queue read skipped: {type(err).__name__}")
    found.update(dp.queue_empty.reshape(st.get("queue") or {}, now))  # #1763: an empty queue is an ask, not a red
    found.update(fresh_problems(state.get("fresh_rounds") or {}, now))
    try:  # the burn guard's pause ticket (#1458): while it is open the office builds nothing
        paused = call("GET", "/issues?state=open&type=issues&labels=office-paused&limit=1")
        if paused:
            found["paused"] = f"The office is paused by the usage burn guard (ticket {paused[0]['number']})."
    except Exception as err:  # noqa: BLE001 - the rest of the digest still runs
        log(f"digest: pause read skipped: {type(err).__name__}")
    if last_round_seconds and last_round_seconds > 600:
        found["slow"] = f"The last Delivery Lead round took {int(last_round_seconds // 60)} minutes, so a round was skipped."
    # ARVEX's own disk guard (#1529, scripts/disk_guard.py) pushes about the disk once it is installed: its state
    # file is the sign. Then this digest stays out of it, so Dilshan isn't told twice. Without it, this is the alarm.
    if not (disk_guard_state or DISK_GUARD_STATE).exists():
        low = disk_problem(free_gb() if free is None else free)
        if low:
            found["disk"] = low
    try:  # #1617: lost usage must show up, not hide; a failed read leaves it out instead of showing a false 0
        st["cut_off"] = read_cut_off(now) if cut_off is None else cut_off
    except Exception as err:  # noqa: BLE001 - the rest of the digest still runs
        st["cut_off"] = None
        log(f"digest: cut-off count skipped: {type(err).__name__}")
    try:  # #1646: a failed read keeps the last answer; before any answer there is no line, not a false "never"
        st["audit"] = read_last_audit(call, now)
    except Exception as err:  # noqa: BLE001 - the rest of the digest still runs
        log(f"digest: audit read skipped: {type(err).__name__}")
    audit, red = dp.audit_line(st["audit"], now, log) if "audit" in st else ("", False)
    found.update({"audit": audit} if red else {})  # red: said once, as a stuck line
    st["found"] = found  # red_tickets.py and the health page read what is stuck right now from here
    title, msg = decide(found, st.setdefault("told_state", {}), now)
    if title:
        msg = " ".join(x for x in (msg, "" if red else audit, cut_off_line(st["cut_off"])) if x)
        push(title, msg)
        log(f"DIGEST {msg}")
    return sorted(found)
