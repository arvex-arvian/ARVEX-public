"""The guards the Delivery Lead runs each round, and its merge audit (#1495), moved out of delivery_lead.py (#1778).

`dl` is delivery_lead.py's globals (module_view.ModuleView), read when used, so a patched `delivery_lead.call`, `push`,
`log` or `audit_merged` still takes effect. Each guard is imported when it runs, so a test can swap it in sys.modules.
"""
import datetime as dt
import importlib
import subprocess


def before_merge(dl, lap, begin=lambda step: None):
    """The guards between reading the PRs and the conflict guard. `begin(name)` marks the step under way, which the
    15-minute stop names (#2080)."""
    begin("wal guard")
    try:
        import wal_guard  # #2357: one push over 500 MB. First: only a `stat`, so a slow Gitea can't keep it from running

        wal_guard.check(dl.push, dl.log)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"wal guard skipped: {type(err).__name__}")
    lap("wal guard")
    begin("docker guard")
    try:
        import docker_guard  # #1533: Docker down -> stop the runners so jobs wait instead of failing; start them after

        docker_guard.check(dl.call, dl.push, dl.log)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"docker guard skipped: {type(err).__name__}")
    lap("docker guard")
    begin("speed guard")
    try:
        import speed_guard  # #1571: push when HQ or Gitea is slow or rounds run long, two rounds in a row

        speed_guard.check(dl.call, dl.push, dl.log)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"speed guard skipped: {type(err).__name__}")
    lap("speed guard")
    begin("disk guard")
    try:  # #1529: push when C: is low. The script limits itself to one push an hour and writes data/disk_guard.json.
        if dl.DISK_GUARD.exists():
            subprocess.run([str(dl.ARVEX_PYTHON), str(dl.DISK_GUARD)], capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"disk guard skipped: {type(err).__name__}")
    lap("disk guard")
    begin("disk watch")
    try:
        import disk_watch  # #1619: under 25 GB free, prune regenerable Docker cache and push naming the biggest place

        disk_watch.check(dl.push, dl.log)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"disk watch skipped: {type(err).__name__}")
    lap("disk watch")


def after_merge(dl, state, prs, lap, guard, gitea, out_of_time=lambda: False, begin=lambda step: None, alarm=None,
                alert_gitea=None):
    """The merge audit and the guards after the merge step and fresh rounds. `guard` and `gitea` are the round's
    budgeted runner and Gitea call (#1689): a new optional step goes through `guard` with `gitea` for its calls.
    `alarm` and `alert_gitea` are the same with the later ALERT_BUDGET line (#2187), for the runner guard, the promise
    guard, the Claude app guard (#1539), the digest and red tickets, so a busy round still raises them. `guard` marks
    its step for the 15-minute stop; `begin(name)` marks the others (#2080)."""
    alarm, alert_gitea = alarm or guard, alert_gitea or gitea
    mod = importlib.import_module  # each guard is imported when it runs, so a test can swap it in sys.modules
    guard("merge audit", lambda: dl.audit_merged(state, gitea))
    # #1562: OFFICE_MODEL back to Sonnet when a dated Opus window is over (alert only)
    guard("model guard", lambda: mod("model_guard").check(
        gitea, dl.push, dl.log, state, dt.datetime.now(dt.timezone(dt.timedelta(hours=11))).date()))
    # #2289: the week's real usage against the straight line to 98% at the reset, the step-up ladder, one log line
    guard("usage pacer", lambda: mod("usage_pacer_step").check(gitea, dl.log, state=state))
    # #1498: offline or broken runners, a stuck office, no merges for an hour
    alarm("runner guard", lambda: mod("runner_guard").check(alert_gitea, dl.push, dl.log, state))
    # #2353: a stall's cause with counts, 15 minutes after "stuck"; few buildable tickets while a slot sits free
    alarm("stuck alert", lambda: mod("stuck_alert").check(alert_gitea, dl.push, dl.log, state, prs))
    # #1506: the watcher's problems become office-queue tickets
    guard("auto bug tickets", lambda: mod("auto_bug_tickets").run(gitea, dl.log))
    # #1508: a missed promised time reaches Dilshan even with no Claude session up
    alarm("promise guard", lambda: mod("promise_guard").check(alert_gitea, dl.push, dl.log, state))
    # #1514: the Claude app stays open, so office threads on this laptop can be woken
    # #1539: an alarm, so a busy round doesn't skip it; two skipped rounds would look like sleep to it
    alarm("claude app guard", lambda: mod("claude_app_guard").check(dl.push, dl.log, state))
    # #2137: 30 minutes with no office work releases failed tickets and pushes; a CI job the machine killed reruns
    guard("idle guard", lambda: mod("idle_guard").check(gitea, dl.log, state, dl.push))
    # #2277: too little to start, flat usage with idle slots, or tickets stuck in review with no PR: one push, why
    guard("starve guard", lambda: mod("starve_guard").check(gitea, dl.log, state, dl.push))
    guard("ci retry", lambda: mod("ci_retry").check(gitea, dl.log, state, out_of_time=out_of_time))
    # #2290: pull requests only run a smoke check, so a failed nightly full run files a ticket and pushes once
    guard("nightly guard", lambda: mod("nightly_guard").check(gitea, dl.log, dl.push))
    # #2322: an approved PR the merge queue set aside for good loses ready-to-merge, before the digest counts it
    guard("queue skip guard", lambda: mod("queue_skip_guard").check(gitea, dl.log, state, prs))
    begin("digest")
    try:
        import digest_guard  # #1515: one push that repeats while anything is stuck

        digest_guard.check(alert_gitea, dl.push, dl.log, state, prs, last_round_seconds=state.get("round_seconds"))
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"digest skipped: {type(err).__name__}")
    lap("digest")
    begin("red tickets")
    try:
        import red_tickets  # #1515: every red gets one ticket, so it is fixed and can't quietly come back

        red_tickets.check(alert_gitea, dl.log, state)
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"red tickets skipped: {type(err).__name__}")
    lap("red tickets")
    # #1594: every open ticket gets a milestone (or a close) once a day, so none sits unbuilt; queued tickets with
    # none get one every round (#2275)
    guard("milestone guard", lambda: mod("milestone_guard").check(gitea, dl.push, dl.log))
    # #1641: Mondays, log the clash hotspots and the code files near 200 lines (report only). Git work: past the
    # round budget (#1653) it waits for the next round
    guard("clash report", lambda: mod("clash_week").check(dl.git, dl.files_of, dl.log, state, prs, out_of_time=out_of_time))
    guard("clash count", lambda: mod("clash_days").check(dl.LOG, dl.log, state))  # #1934: clashes per day, local logs only


def when(stamp):
    """Gitea's ISO time as an aware datetime. Python 3.10's fromisoformat doesn't accept a trailing "Z"."""
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def audit_merged(dl, state, gitea=None):
    """Guard (#1495): every PR merged since the last run must have been approved and have no red check on its head.

    Any red check counts, a red "Approval gate /" job too even when the "Approval gate" status is green (#1562). One
    push per bad merge. main() passes `gitea`, its budgeted call (#1689).
    """
    gitea = gitea or dl.call
    saved = state.get("audited_until")
    since = when(saved) if saved else dt.datetime.now(dt.timezone.utc)
    newest = since
    for p in gitea("GET", "/pulls?state=closed&sort=recentupdate&limit=30"):
        if not p.get("merged_at"):
            continue
        merged_at = when(p["merged_at"])  # compared as times, so any timezone works
        if merged_at <= since:
            continue
        newest = max(newest, merged_at)
        ctx = {s["context"]: s["status"] for s in (gitea("GET", f"/commits/{p['head']['sha']}/status").get("statuses") or [])}
        red = [k for k, v in ctx.items() if v in ("failure", "error") and "windows" not in k]
        approved = "ready-to-merge" in {lb["name"] for lb in p.get("labels") or []}
        if red or not approved:
            why = ("red: " + ", ".join(red)) if red else "no approval"
            dl.log(f"MERGE AUDIT #{p['number']} merged with {why}")
            dl.push("ARVEX merged a PR that wasn't green", f"PR {p['number']} merged with {why}. Checking it now.")
    state["audited_until"] = newest.isoformat()
    state["audited_at"] = dt.datetime.now(dt.timezone.utc).timestamp()  # #2353: an old one makes the stall alerts wait
