"""The merge helper's loop and its state file (#992), moved out of auto_merge2.py (#1778).

`am` is auto_merge2.py's globals (module_view.ModuleView), read when used, so a patched `auto_merge2.call`, `log` or
`ci` still takes effect. auto_merge2.main() runs main() here.
"""
import datetime as dt
import json
import pathlib
import time
import urllib.error

import merge_fresh  # sits next to this file; auto_merge2.py puts this folder on sys.path


def write_state(am, plan, notes):
    try:
        q = am.call("GET", "/actions/runs?status=queued&limit=1")["total_count"]
        running = am.call("GET", "/actions/runs?status=in_progress&limit=1")["total_count"]
        closed = am.call("GET", "/pulls?state=closed&sort=recentupdate&limit=20")
        last = max((p["merged_at"] for p in closed if p.get("merged_at")), default="-")
        lines = [f"# Office state ({dt.datetime.now():%d %b %H:%M} Melbourne)", "",
                 f"- Test queue: {q} waiting, {running} running", f"- Last merge: {last}",
                 f"- Merge helper waiting on: {', '.join('#' + n for n in plan) or 'nothing'}", "",
                 "## Recent", *[f"- {x}" for x in notes[-15:]], "",
                 "Handoff notes: C:\\gitea\\office-tools\\HANDOFF.md. Log: C:\\gitea\\log\\auto-merge2.log."]
        am.STATE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as err:  # the state file must never stop merging
        am.log(f"state file not written: {err}")


def main(am):
    am.ensure_worktree()
    plan = {}
    for p in am.PLANS:
        plan.update(json.loads(p.read_text(encoding="utf-8-sig")))
    label = [lb["id"] for lb in am.call("GET", "/labels?limit=100") if lb["name"] == "ready-to-merge"]
    commented, notes, tried = set(), [], {}
    deadline = time.time() + 30 * 24 * 3600  # keeps running; new approvals arrive as add-*.json
    here = pathlib.Path(am.__file__).parent
    while time.time() < deadline:
        for extra in sorted(here.glob("add-*.json")):
            try:
                got = json.loads(extra.read_text(encoding="utf-8-sig"))
                plan.update(got)
                extra.unlink()
                am.log(f"added to the plan: {', '.join('#' + n for n in got)}")
            except (OSError, ValueError) as err:
                am.log(f"{extra.name} not read: {err}")
        for drop in sorted(here.glob("drop-*.txt")):  # #1562: the Delivery Lead gave up on a PR stuck here for 30 minutes
            plan.pop(drop.stem[5:], None)
            drop.unlink(missing_ok=True)
            am.log(f"#{drop.stem[5:]} dropped from the plan by the Delivery Lead")
        (here / "live_plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
        for n, item in list(plan.items()):
            title, approved, deps, note = item[:4]
            base = item[4] if len(item) > 4 else None
            try:
                pr = am.call("GET", f"/pulls/{n}")
                if pr["merged"] or pr["state"] != "open":
                    plan.pop(n)
                    am.log(f"#{n} already {'merged' if pr['merged'] else 'closed'}")
                    continue
                if any(d in plan or not am.call("GET", f"/pulls/{d}")["merged"] for d in deps):
                    continue
                if base is None and deps:  # stacked: its own commits start after the last dep's head
                    base = am.call("GET", f"/pulls/{deps[-1]}")["head"]["sha"]
                head = pr["head"]["sha"]
                if not head.startswith(approved):
                    am.log(f"#{n} head moved to {head[:7]} since review: skipped")
                    notes.append(f"#{n} head moved: needs review")
                    plan.pop(n)
                    continue
                if pr["mergeable"] is False:
                    if tried.get(n) == head:
                        continue
                    tried[n] = head
                    got = am.catch_up(n, pr, base)
                    if not got:
                        notes.append(f"#{n} clashes with main and needs the builder")
                        plan.pop(n)
                        continue
                    new, carried = got
                    if carried:
                        plan[n] = [title, new[:7], [], note.replace(approved, new[:7]) +
                                   f" Caught up with main by the merge helper; every patch unchanged (approval carried over from {approved})."]
                    else:
                        notes.append(f"#{n} caught up to {new[:7]}: needs a diff-only re-review "
                                     f"(C:\\gitea\\import\\outgoing\\catchup-{n}-{new[:7]}.txt)")
                        plan.pop(n)
                    continue
                ok = am.ci(head)
                if ok is None:
                    continue
                if not ok:
                    # Red only on a whole-repo check (security scan, conflict check) while the branch is behind main:
                    # main may have fixed it since (11 Nov: a scan finding on main made every older PR red). Catch up
                    # by a clean merge, as for a clash, and wait for the checks on the new head (#1496).
                    if am.repo_check_red(head) and tried.get(f"red-{n}") != head:
                        tried[f"red-{n}"] = head
                        got = am.catch_up(n, pr, base)
                        if got and got[1]:
                            plan[n] = [title, got[0][:7], [], note.replace(approved, got[0][:7]) +
                                       f" Caught up with main to re-run a whole-repo check that was red on {head[:7]}."]
                            am.log(f"#{n} red on a whole-repo check only: caught up to {got[0][:7]}, waiting for its checks")
                            continue
                    am.log(f"#{n} RED on {head[:7]}: not merged")
                    notes.append(f"#{n} red on {head[:7]}")
                    plan.pop(n)
                    continue
                if merge_fresh.hold(am, n, pr, base, plan, notes, tried):  # #2337: behind main, caught up instead
                    continue
                if n not in commented:
                    am.call("POST", f"/issues/{n}/comments", {"body": note})
                    am.call("POST", f"/issues/{n}/labels", {"labels": label})
                    commented.add(n)
                am.call("POST", f"/pulls/{n}/merge", {"Do": "squash", "MergeTitleField": title, "MergeMessageField": "",
                                                      "delete_branch_after_merge": True, "head_commit_id": head})
                am.log(f"#{n} MERGED ({head[:7]})")
                notes.append(f"#{n} merged")
                plan.pop(n)
            except urllib.error.HTTPError as err:
                msg = err.read().decode(errors="replace")[:150]
                if "try again later" not in msg:
                    am.log(f"#{n} merge refused: {msg}")
                    plan.pop(n)
            except Exception as err:
                am.log(f"#{n} error: {err}")
        am.write_state(plan, notes)
        time.sleep(60)
    am.log(f"left: {list(plan)}")
    am.write_state(plan, notes)
