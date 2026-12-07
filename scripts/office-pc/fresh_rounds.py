"""Fresh fix and conflict rounds when the slots sit idle (#1659).

Plain script, no Claude, run by the Delivery Lead every 10 minutes. On 13, 14 and 16 Nov the slots ran dry with 30 to
40 PRs open: office-revise gives up after 2 rounds on the same head (and 3 a day), and conflicted PRs only got help
when office-conflicts happened to run. A person then pushed an empty retry commit to every sent-back PR by hand.

Each round, when fewer than 3 jobs wait and at least one runner slot is free:
1. The oldest sent-back PRs (`changes-requested`, `office/` branch, not draft, no `merge-conflict`) whose head has not
   changed for 6 hours get an empty retry commit, pushed with no force from the Delivery Lead's own clone. A new head
   gets a fresh try under office-revise's own rules. At most 5 a round; a PR that has had 4 is left to a person and
   the digest names it.
2. When PRs with `merge-conflict` are open and no office-conflicts run started in the last 30 minutes, it starts one.

With 3 or more jobs waiting, or no free slot, it pushes and starts nothing. Nor while the office is paused on purpose
(autopilot off, quiet hours, or the burn guard's `office-paused` ticket open): office-revise and office-conflicts skip
their work then, so an empty commit would only use up a fresh round and start CI. A PR whose fix job may still be
running (a revise marker in the last 2 hours), or that already had office-revise's 3 tries today, is skipped too: an
empty commit would refuse the developer's push, or get no try. What it read this round is kept in
`state["fresh_rounds"]["now"]`, so the digest can show "slots idle with N open PRs" and the PRs that need a person.
Waiting jobs, running jobs and the last office-conflicts run come from Gitea's database (read only); the slots are
the capacity in each office runner's config.yaml, without the runners the Docker guard has stopped.
"""
from __future__ import annotations

import contextlib
import pathlib
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fresh_pause import QUIET_DEFAULT, _when, paused, quiet  # noqa: E402,F401 - sits next to this file; re-exported

DB = r"file:C:\gitea\data\gitea.db?mode=ro"
FEW_WAITING = 3
STALE = 6 * 3600
MAX_PER_ROUND = 5
MAX_FRESH = 4
CONFLICT_GAP = 30 * 60
ONLINE = 10 * 60
WAITING, RUNNING = 5, 6  # Gitea's job and task status
CONFLICTS = "office-conflicts.yml"
SHA = re.compile(r"^[0-9a-f]{40}$")
FIX_RUNNING = 2 * 3600  # office-revise's fix job runs up to 95 minutes after its marker comment
TRIES_A_DAY = 3  # office-revise's "three tries today"
REVISE_MARK = "fixing what the reviews asked for"  # in office-revise's "### revise" marker comment


def _labels(p: dict) -> set[str]:
    return {lb["name"] for lb in p.get("labels") or []}


def revise_busy(call, p: dict, now: float) -> str:
    """Why an empty commit must not go on this PR now, or "": a fix job that may still be running would have its push
    refused, and a PR with 3 tries today gets no try from office-revise."""
    since = datetime.fromtimestamp(now - 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    marks = [_when(c["created_at"]) for c in call("GET", f"/issues/{p['number']}/comments?since={since}")
             if (c.get("body") or "").startswith("### revise") and REVISE_MARK in c["body"]]
    if any(now - at < FIX_RUNNING for at in marks):
        return "a fix round may still be running"
    if len(marks) >= TRIES_A_DAY:
        return "office-revise's 3 tries today are used up"
    return ""


def runner_capacity() -> dict[str, int]:
    """Jobs at once for each office runner, from its config.yaml. Runners the Docker guard stopped have none."""
    import gentle_runner  # next to this file on the office PC
    import runner_guard

    paused = runner_guard.paused_runners()
    win = gentle_runner.Windows()
    out = {}
    for name in gentle_runner.RUNNERS:
        if name in paused:
            continue
        try:
            cap = gentle_runner.current_capacity(win.read_config(name))
        except OSError:
            cap = None
        if cap:
            out[name] = cap
    return out


def read_slots(now: float, capacity: dict[str, int], db_path: str = DB) -> tuple[int, int, float, int]:
    """(jobs waiting, free slots on the online runners, when the newest office-conflicts run was created, all slots on
    the online runners: the daily summary's "busy of", #1594)."""
    with contextlib.closing(sqlite3.connect(db_path, uri=True, timeout=20)) as db:
        waiting = db.execute("select count(*) from action_run_job where status=?", (WAITING,)).fetchone()[0]
        free = slots = 0
        for rid, name in db.execute("select id, name from action_runner where (deleted is null or deleted=0) "
                                    "and coalesce(is_disabled, 0)=0 and last_online>?", (now - ONLINE,)).fetchall():
            if name in capacity:
                busy = db.execute("select count(*) from action_task where runner_id=? and status=?",
                                  (rid, RUNNING)).fetchone()[0]
                free += max(capacity[name] - busy, 0)
                slots += capacity[name]
        last = db.execute("select coalesce(max(created), 0) from action_run where workflow_id=?",
                          (CONFLICTS,)).fetchone()[0]
    return waiting, free, last, slots


def head_time(git, sha: str) -> int | None:
    rc, out = git("log", "-1", "--format=%ct", sha)
    return int(out) if rc == 0 and out.isdigit() else None


def sent_back(prs: list[dict], git, now: float, log, out_of_time=lambda: False) -> list[dict] | None:
    """Sent-back office PRs whose head has not changed for STALE, oldest head first. None once `out_of_time()`."""
    found = []
    for p in prs:
        names = _labels(p)
        if "changes-requested" not in names or "merge-conflict" in names or p.get("draft"):
            continue
        if not p["head"]["ref"].startswith("office/") or p["head"].get("repo_id") != p["base"].get("repo_id"):
            continue
        if out_of_time():
            return None
        at = head_time(git, p["head"]["sha"])
        if at is None:  # not fetched into the clone (yet): the next round looks again
            log(f"#{p['number']} fresh fix round skipped: head not in the clone")
        elif now - at >= STALE:
            found.append((at, p["number"], p))
    return [p for _, _, p in sorted(found, key=lambda x: (x[0], x[1]))]


def fresh_round(git, p: dict) -> tuple[bool, str]:
    """An empty retry commit on the PR's head, pushed with no force: a branch that moved meanwhile refuses it."""
    head = p["head"]["sha"]
    rc, out = git("-c", "user.name=arvex-bot", "-c", "user.email=arvex-bot@localhost", "commit-tree",
                  f"{head}^{{tree}}", "-p", head, "-m", f"Retry: a fresh fix round (#{p['number']}, #1659)")
    if rc or not SHA.match(out):
        return False, out
    rc, out = git("push", "origin", f"{out}:refs/heads/{p['head']['ref']}")
    return rc == 0, out


def check(call, git, log, state: dict, prs: list[dict], now: float | None = None, db_path: str = DB,
          capacity: dict[str, int] | None = None, out_of_time=lambda: False) -> list[int]:
    """One round. Returns the PR numbers that got a fresh round. Once `out_of_time()` (the round budget, #1689) no git,
    push or Gitea call starts; the slot reading is kept, marked "round budget" so the digest doesn't call slots idle."""
    now = time.time() if now is None else now
    st = state.setdefault("fresh_rounds", {})
    last = st.pop("now", None) or {}  # a round that fails below must not leave last round's reading for the digest
    counts = st.setdefault("counts", {})
    for n in set(counts) - {str(p["number"]) for p in prs}:  # merged or closed: forget it
        del counts[n]
    waiting, free, last_conflicts, slots = read_slots(now, runner_capacity() if capacity is None else capacity, db_path)
    stale = None if out_of_time() else sent_back(prs, git, now, log, out_of_time)
    if stale is None or out_of_time():  # also after the head reads: the pause-switch reads below are Gitea calls
        log("fresh rounds skipped: round budget")
        st["now"] = {"at": now, "waiting": waiting, "free": free, "slots": slots, "open": len(prs),
                     "paused": "round budget", "started": 0,  # needs_person: last round's, without PRs closed since
                     "needs_person": [n for n in last.get("needs_person", []) if counts.get(str(n), 0) >= MAX_FRESH]}
        return []
    why = paused(call, now)
    st["now"] = {"at": now, "waiting": waiting, "free": free, "slots": slots, "open": len(prs), "paused": why,
                 "started": 0, "needs_person": [p["number"] for p in stale if counts.get(str(p["number"]), 0) >= MAX_FRESH]}
    if why != st.get("paused", ""):  # one line when a pause starts or ends, not one every round
        log(f"fresh rounds paused: {why}" if why else "fresh rounds on again")
        st["paused"] = why
    if why or waiting >= FEW_WAITING or free < 1:
        return []
    done = []
    for p in [p for p in stale if counts.get(str(p["number"]), 0) < MAX_FRESH]:
        if len(done) >= MAX_PER_ROUND:
            break
        if out_of_time():  # the rest waits for the next round, unpushed and uncounted
            log("fresh rounds skipped: round budget")
            st["now"].update(paused="round budget", started=len(done))  # cut short, so the slots are not idle
            return done
        n = str(p["number"])
        try:
            busy = revise_busy(call, p, now)
        except Exception as err:  # noqa: BLE001 - unknown may mean busy: skip it, the next round looks again
            busy = f"comments not read ({type(err).__name__})"
        if busy:
            log(f"#{n} fresh fix round skipped: {busy}")
            continue
        ok, out = fresh_round(git, p)
        if ok:
            counts[n] = counts.get(n, 0) + 1
            done.append(p["number"])
            log(f"#{n} fresh fix round: empty retry commit pushed ({counts[n]} of {MAX_FRESH})")
        else:
            log(f"#{n} fresh fix round failed: {out[-120:]}")
    st["now"]["started"] = len(done)
    if any("merge-conflict" in _labels(p) for p in prs) and now - max(last_conflicts, st.get("conflicts_at", 0)) >= CONFLICT_GAP:
        if out_of_time():  # the dispatch waits for the next round too
            log("fresh rounds skipped: round budget")
            st["now"]["paused"] = "round budget"
            return done
        call("POST", f"/actions/workflows/{CONFLICTS}/dispatches", {"ref": "main"})
        st["conflicts_at"] = now
        st["now"]["started"] += 1
        log(f"office-conflicts started: conflicted PRs open, {waiting} job(s) waiting, {free} slot(s) free")
    return done
