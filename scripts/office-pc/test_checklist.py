"""Test checklist (#2279): PRs merge without waiting for Dilshan's live test, and he tests them in batches.

Plain script, no Claude. Run every 15 minutes by the scheduled task "ARVEX test checklist" ("do not start a new
instance"). One round, in this order:
1. The open checklist (found again in Gitea when the state file lost it): newly ticked boxes close their tickets, his
   comments become bug tickets, and every box ticked or his `confirmed` closes the checklist.
2. With none open: once a day at most, when something merged, publish ONE "Test checklist <date>" issue (label
   `feature`) with a box per feature merged since the last one. Merges while one is open wait for the next one.
3. While boxes are left: one ntfy push every 15 minutes, none from 11pm to 7am (as ask_reminder.py). When Gitea can't
   be read, the push still goes with the last counts read.
It never touches the running ARVEX (only Gitea and ntfy). State: test_checklist_state.json, through state_file (#1647).
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time
import urllib.error
from datetime import datetime

sys.path.insert(0, r"C:\gitea\office-tools")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import state_file  # noqa: E402
import test_checklist_build as build  # noqa: E402
import test_checklist_reads as reads  # noqa: E402
import test_checklist_ticks as tick  # noqa: E402
from red_tickets import all_labels  # noqa: E402

HERE = pathlib.Path(r"C:\gitea\office-tools")
STATE = HERE / "test_checklist_state.json"
LOG = pathlib.Path(r"C:\gitea\log\test-checklist.log")
GAP = 14 * 60  # every 15-minute round pushes, with a minute's slack for a late start
CALL_TIMEOUT = 20
PUSH_TIMEOUT = 30
BUDGET = 60  # notes reads stop after this many seconds of the round


def log(msg):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%d %b %H:%M')} {msg}\n")


def push(title, msg) -> bool:
    """True when notify.py sent it. A hung one is killed with its whole tree after PUSH_TIMEOUT (#2080)."""
    proc = subprocess.Popen(["python", str(HERE / "notify.py"), "--title", title, msg], cwd=HERE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return proc.wait(timeout=PUSH_TIMEOUT) == 0
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        proc.kill()
        log(f"push timed out after {PUSH_TIMEOUT}s: {title}")
        return False


def quiet(hour: int) -> bool:
    return not (7 <= hour < 23)


def poll(call, st: dict) -> None:
    """Step 1: ticks, comments, and the end of the open checklist."""
    try:
        issue = call("GET", f"/issues/{st['open']}") or {}
    except urllib.error.HTTPError as err:
        if err.code != 404:
            raise
        issue = {}  # deleted: as closed, or it would remind for good
    if issue.get("state") != "open":
        log(f"test checklist #{st['open']} was closed or deleted by hand: reminders stop")
        return finish(st)
    boxes = tick.ticks(call, log, st, issue.get("body") or "")
    st["total"], st["left"] = len(boxes), sum(not t for t in boxes.values())
    ticked = bool(boxes) and all(k in st["final"] for k in boxes)  # a close that failed is retried first
    try:
        confirmed = tick.comments(call, log, st, reads.owner(call), all_labels(call).get("bug"))
    except Exception as err:  # noqa: BLE001 - a failed comments read must not keep a fully ticked checklist open
        if not ticked:
            raise
        log(f"test checklist #{st['open']}: comments unread ({type(err).__name__}), closing as every box is ticked")
        confirmed = False
    if confirmed or ticked:
        why = "every box is ticked" if ticked else "Dilshan confirmed"
        call("POST", f"/issues/{st['open']}/comments", {"body": f"Finished: {why}. Closed, reminders stop. Thank you."})
        call("PATCH", f"/issues/{st['open']}", {"state": "closed"})
        log(f"test checklist #{st['open']} finished: {why}")
        finish(st)


def finish(st: dict) -> None:
    for k in ("open", "total", "left", "keys", "final", "seen", "confirmed", "last_push"):
        st.pop(k, None)


def adopt(call, st: dict) -> None:
    """A lost state file must not lose the open checklist: take it back, its comments counted as already read. The
    next one starts at the cutoff hidden in its body, so PRs that rolled over aren't skipped."""
    issue = reads.open_checklist(call)
    if issue:
        made = build.when(issue["created_at"])
        since = build.next_since(issue.get("body")) or made
        seen = [c["id"] for c in call("GET", f"/issues/{issue['number']}/comments") or []]
        st.update(open=issue["number"], since=st.get("since") or since, keys=list(build.parse(issue.get("body"))),
                  last_published=st.get("last_published") or made, seen=seen)
        log(f"test checklist #{issue['number']} found open with no state: taken back, its comments count as read")


def publish(call, st: dict, now: float, budget_ok) -> None:
    """Step 2."""
    since = st.get("since") or build.when(build.GO_AHEAD)
    last = st.get("last_published")
    if last is not None and now - last < min(build.EVERY, build.AFTER_MAIN):
        return
    merged = reads.merged_since(call, since)
    main = bool(merged) and last is not None and now - last < build.EVERY and reads.main_done(call, last)
    if not build.due(now, last, len(merged), st.get("open"), main):
        return
    feats, cutoff, rest = build.group(merged)
    feats = [reads.notes(call, log, f, budget_ok) for f in feats]
    stamp = datetime.fromtimestamp(since).strftime("%d %b %Y %I:%M%p").lstrip("0")
    labels = all_labels(call)
    issue = call("POST", "/issues", {"title": f"{build.TITLE} {datetime.fromtimestamp(now):%Y-%m-%d}",
                                     "body": build.render(feats, stamp, rest, cutoff),
                                     "labels": [labels["feature"]] if "feature" in labels else []})
    st.update(open=issue["number"], since=cutoff, last_published=now, total=len(feats), left=len(feats),
              keys=[f.key for f in feats], final=[], seen=[], last_push=0)
    log(f"test checklist #{issue['number']} published: {len(feats)} feature(s), {rest} PR(s) roll over")


def remind(st: dict, now: float, hour: int, send) -> None:
    """Step 3."""
    if not st.get("open") or not st.get("left") or quiet(hour) or now - st.get("last_push", 0) < GAP:
        return
    if send("Test checklist", f"{st['left']} of {st.get('total', st['left'])} left to test: #{st['open']}"):
        st["last_push"] = now


def run(call, st: dict, now: float, hour: int, send=push, clock=time.monotonic) -> dict:
    """One round. Each step fails alone: the reminder still goes when Gitea can't be read."""
    end = clock() + BUDGET
    for name, step in (("adopt", lambda: st.get("open") or adopt(call, st)),
                       ("poll", lambda: st.get("open") and poll(call, st)),
                       ("publish", lambda: st.get("open") or publish(call, st, now, lambda: clock() < end))):
        try:
            step()
        except Exception as err:  # noqa: BLE001 - Gitea down or a bad reply: logged, the next round tries again
            log(f"test checklist {name} skipped ({type(err).__name__})")
    remind(st, now, hour, send)
    return st


def main():
    from import_bundles import call  # here: it reads the bot token when imported

    st = state_file.load(STATE, log, push)  # #1647: a broken file must not stop the reminders
    run(lambda m, p, b=None: call(m, p, b, timeout=CALL_TIMEOUT), st, time.time(), datetime.now().hour)
    state_file.save(STATE, st, log)


if __name__ == "__main__":
    main()
