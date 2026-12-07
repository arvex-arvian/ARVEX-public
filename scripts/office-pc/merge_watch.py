"""Feed approved PRs to the merge helper and push Dilshan on each merge (2 Nov full-speed run).

Every 2 minutes: an open PR into main with the approver's "ready-to-merge" label goes to the merge helper
(add-<n>.json, approved at its current head). PRs into another branch (stacked) are left for later.
Each newly merged PR sends one ntfy push. A PR the merge helper holds gets a re-review started and a push (#1302).
Runs until stopped. Usage: merge_watch.py
"""
import datetime as dt
import json
import pathlib
import re
import subprocess
import sys
import time

from import_bundles import call

HERE = pathlib.Path(__file__).parent
LOG = pathlib.Path(r"C:\gitea\log\merge-watch.log")
REFRESH = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"C:\gitea\dashboard\refresh.ps1"]
NOTIFY = [sys.executable, str(HERE / "notify.py"), "--title", "ARVEX merged", "--high"]
HOLD_NOTIFY = [sys.executable, str(HERE / "notify.py"), "--title", "ARVEX merge held", "--high"]
HELPER_LOG = pathlib.Path(r"C:\gitea\log\auto-merge2.log")
HOLD = re.compile(r"#(\d+) .*(needs a diff-only re-review|needs the builder)")


def log(msg):
    line = f"{dt.datetime.now():%d %b %H:%M} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def holds(pos):
    """New helper log lines holding a PR: re-review starts for a changed patch, a push goes out for both kinds."""
    with HELPER_LOG.open("rb") as f:
        f.seek(pos)
        data = f.read()
    for line in data.decode("utf-8", "replace").splitlines():
        m = HOLD.search(line)
        if not m:
            continue
        n, review = m.group(1), "re-review" in m.group(2)
        if review:
            call("POST", "/actions/workflows/office-review-pr.yml/dispatches",
                 {"ref": "main", "inputs": {"pr_number": n}})
        text = f"PR #{n} held: " + ("re-review started" if review else "real conflict, needs the builder")
        r = subprocess.run([*HOLD_NOTIFY, text], capture_output=True, text=True, cwd=HERE)
        log(f"{text}; push {'sent' if r.returncode == 0 else 'FAILED ' + r.stderr[-200:]}")
    return pos + len(data)


def main():
    sent, queued = set(), set()
    since = dt.datetime.now(dt.timezone.utc)
    pos = HELPER_LOG.stat().st_size
    while True:
        try:
            pos = holds(pos)
            plan = json.loads((HERE / "live_plan.json").read_text(encoding="utf-8")) if (HERE / "live_plan.json").exists() else {}
            for pr in call("GET", "/pulls?state=open&limit=50"):
                n = str(pr["number"])
                if "ready-to-merge" not in {lb["name"] for lb in pr.get("labels") or []}:
                    continue
                if pr["base"]["ref"] != "main":
                    if n not in queued:
                        log(f"#{n} approved but stacked on {pr['base']['ref']}: waits for its base to merge")
                        queued.add(n)
                    continue
                head = pr["head"]["sha"][:7]
                if n in plan or (n, head) in queued:
                    continue
                note = f"Approved by the office approver (ready-to-merge) at {head}; merging once CI is green."
                (HERE / f"add-{n}.json").write_text(json.dumps({n: [f"{pr['title']} (#{n})", head, [], note]}), encoding="utf-8")
                queued.add((n, head))
                log(f"#{n} queued for merge at {head}")
            for pr in call("GET", "/pulls?state=closed&sort=recentupdate&limit=30"):
                if (pr.get("merged_at") and dt.datetime.fromisoformat(pr["merged_at"].replace("Z", "+00:00")) > since
                        and pr["number"] not in sent):
                    sent.add(pr["number"])
                    r = subprocess.run([*NOTIFY, f"Merged #{pr['number']}: {pr['title']}"], capture_output=True,
                                       text=True, cwd=HERE)
                    log(f"#{pr['number']} merged: push {'sent' if r.returncode == 0 else 'FAILED ' + r.stderr[-200:]}")
                    # HQ and the office page are copied from main by refresh.ps1 (hourly); run it now when a
                    # merge touches them, so a merged HQ change is live at once (3 Nov: hand button missed).
                    files = call("GET", f"/pulls/{pr['number']}/files?limit=200") or []
                    if any(f["filename"].startswith("dashboard/") for f in files):
                        r = subprocess.run(REFRESH, capture_output=True, text=True)
                        log(f"#{pr['number']} touches dashboard: refresh {'ok' if r.returncode == 0 else 'FAILED ' + r.stderr[-200:]}")
        except Exception as err:  # keep watching through a Gitea restart
            log(f"error: {err}")
        time.sleep(120)


if __name__ == "__main__":
    main()
