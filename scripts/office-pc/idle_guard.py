"""Office idle alert (27 Nov, Dilshan: the office should never wait without work).

Run by delivery_lead.py every round. When no office build job (office.yml, office-revise.yml, office-review-pr.yml)
has run for 30 minutes, it releases up to 7 failed tickets for one more try (each ticket once, ever) and sends one
ntfy push; both repeat every 2 hours while still idle. No Claude. Moved into the repo from DILSHAN's
office-tools folder (#2137); lead_guards.after_merge runs it as the "idle guard" step.
"""
import re
import time

from lead_guards import when  # sits next to this file
from runner_pause import runners_may_run

BUILD = {"office.yml", "office-revise.yml", "office-review-pr.yml"}
BUSY = {"office.yml"}  # revise/review also run empty checks, so only their agent jobs count (see AGENT_JOBS)
AGENT_JOBS = {"code-reviewer", "qa-tester", "security-reviewer", "approver", "fix"}
IDLE_AFTER = 30 * 60
REPEAT = 2 * 3600
REFILL = 7  # DILSHAN's runner slots
HOLD = {"blocked", "waiting-on-dilshan", "needs-info", "in-review", "in-progress", "idea"}
LINKED = re.compile(r"(?i)(?:part of|close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)")  # a ticket an open PR builds
# Needing a camera, Dilshan's decision or a step only he can do, or being built on PRIVATE. Since #2279 nothing waits
# for his test: merged work goes on the test checklist (test_checklist.py) instead.
KEEP = {1065, 1072, 1280, 1477, 1593, 1642, 1763, 1947, 1963}


def last_work(runs, now):
    """When agent work last ran, newest first: now if one is running, None if none is in these runs."""
    newest = None
    if any(r.get("status") == "running" for r in runs):
        return now  # tests count too: busy slots are not an idle office (27 Nov: refilled while CI filled every slot)
    for r in runs:
        flow = r.get("workflow_id")
        if flow not in BUILD or (flow not in BUSY and r.get("name") not in AGENT_JOBS) or r.get("status") == "skipped":
            continue
        if not r.get("updated_at"):
            continue
        stamp = when(r["updated_at"]).timestamp()  # a trailing "Z" too, on Python 3.10
        newest = stamp if newest is None else max(newest, stamp)
    return newest


def refill(call, log, st):
    """Takes `office-failed` off up to REFILL queued tickets nobody holds. Each ticket is released once only."""
    queued = []
    for page in range(1, 9):
        batch = call("GET", f"/issues?state=open&type=issues&limit=50&page={page}&labels=office-queue")
        queued += batch
        if len(batch) < 50:
            break
    prs = []
    for page in range(1, 5):
        batch = call("GET", f"/pulls?state=open&limit=50&page={page}")
        prs += batch
        if len(batch) < 50:
            break
    with_pr = {int(n) for pr in prs for n in LINKED.findall(pr.get("body") or "")}
    done = st.setdefault("released", [])
    out = []
    for issue in sorted(queued, key=lambda i: -i["number"]):
        labels = {lb["name"]: lb["id"] for lb in issue["labels"]}
        n = issue["number"]
        held = n in KEEP or n in done or n in with_pr or HOLD & set(labels)
        if len(out) >= REFILL or held or "office-failed" not in labels:
            continue
        for name in ("office-failed", "office-retried"):
            if name in labels:
                call("DELETE", f"/issues/{n}/labels/{labels[name]}")
        done.append(n)
        out.append(n)
    if out:
        log(f"idle guard: released {', '.join(f'#{n}' for n in out)} for one more try")
    return out


def check(call, log, state, push, now=None, may_run=runners_may_run):
    now = time.time() if now is None else now
    st = state.setdefault("idle_guard", {})
    if not may_run(log=log)[0]:  # the Docker guard holds the runners: nothing can run, so the office isn't idle
        st["last_work"] = now  # and the 30 minutes start again when the runners do (lessons 30, 32)
        st.pop("pushed", None)
        return False
    runs = []
    for page in (1, 2, 3, 4):
        runs += call("GET", f"/actions/tasks?limit=50&page={page}").get("workflow_runs") or []
        if last_work(runs, now) is not None:
            break
    seen = last_work(runs, now)
    if seen is not None:
        st["last_work"] = max(seen, st.get("last_work", 0))
    since = st.setdefault("last_work", now)
    if now - since < IDLE_AFTER:
        st.pop("pushed", None)
        return False
    if now - st.get("pushed", 0) < REPEAT:
        return False
    minutes = int((now - since) // 60)
    st["pushed"] = now
    try:
        released = refill(call, log, st)
    except Exception as err:  # noqa: BLE001 - the push must still go out
        log(f"idle guard refill failed: {type(err).__name__}")
        released = []
    more = f"Released {len(released)} waiting tickets." if released else "Nothing could be released: check the queue."
    push("ARVEX office is idle", f"No build or review has run for {minutes} minutes. {more}")
    log(f"idle guard: pushed, no office work for {minutes} min")
    return True
