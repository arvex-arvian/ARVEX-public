"""The Delivery Lead's merge line (#1477, #1562, #1658), moved out of delivery_lead.py (#1778).

`dl` is delivery_lead.py's globals (module_view.ModuleView), read when used, so a patched `delivery_lead.call`,
`HERE` or `log` still takes effect. delivery_lead.py keeps a function of the same name for each of these.
"""
import json

RETRY_RELEASED = 60 * 60  # #1555: a released PR on the same head is handed over again after this


def files_of(dl, n):
    return {f["filename"] for f in dl.call("GET", f"/pulls/{n}/files?limit=100")}


def order(dl, ready, prs):
    """priority: high first, then fewest files shared with other open PRs, then oldest."""
    touched = {p["number"]: dl.files_of(p["number"]) for p in prs}

    def key(p):
        mine = touched[p["number"]]
        shared = sum(len(mine & f) for n, f in touched.items() if n != p["number"])
        high = any(lb["name"] == "priority: high" for lb in p.get("labels") or [])
        return (0 if high else 1, shared, p["created_at"])

    return sorted(ready, key=key)


def label_names(p):
    return {lb["name"] for lb in p.get("labels") or []}


def drop_conflicted(dl, prs, busy=(), out_of_time=lambda: False):
    """Guard (#1562): ready-to-merge comes off a PR that is not mergeable and that git can't merge alone.

    The merge helper can't settle such a PR ("needs the builder"), and handing it over again stalled the line for two
    hours. merge-conflict stays on it (added if missing), so the conflict fixer picks it up. A PR already in the
    helper (plan or pending handover, `busy`) is left alone: taking its label would not take it out of the plan, and
    release_stuck settles it. Once `out_of_time()` the rest waits for the next round (#1653). Returns the PR numbers.
    """
    dropped = []
    ids = None
    for p in prs:
        if p["base"]["ref"] != "main" or p["mergeable"] is not False or "ready-to-merge" not in dl.label_names(p):
            continue
        if str(p["number"]) in busy:
            continue
        if out_of_time():
            dl.log("conflict guard skipped: round budget")
            break
        rc, _ = dl.git("merge-tree", "--write-tree", "origin/main", p["head"]["sha"])
        if rc == 0:
            continue  # git can merge it alone: catch_up_clean's job, and the helper handles it
        if ids is None:
            ids = {lb["name"]: lb["id"] for lb in dl.call("GET", "/labels?limit=100")}
        n = p["number"]
        dl.call("DELETE", f"/issues/{n}/labels/{ids['ready-to-merge']}")
        if "merge-conflict" not in dl.label_names(p) and "merge-conflict" in ids:
            dl.call("POST", f"/issues/{n}/labels", {"labels": [ids["merge-conflict"]]})
        dl.call("POST", f"/issues/{n}/comments", {"body": (
            "### delivery-lead\n\nThis PR has a real conflict with main, so I took `ready-to-merge` off it and did not "
            "hand it to the merge helper. `merge-conflict` stays: the conflict fixer works on it, then the approver "
            "looks again once it is clean.")})
        p["labels"] = [lb for lb in p["labels"] if lb["name"] != "ready-to-merge"]
        dropped.append(str(n))
    return dropped


def release_stuck(dl, plan, pending, state, prs, now):
    """Guard (#1562): a PR that has waited over STUCK in the merge helper leaves the plan, with a comment.

    The helper keeps the plan in memory, so it is told with drop-<n>.txt. The PR keeps ready-to-merge and is not
    handed over again until its head moves or RETRY_RELEASED has passed (#1555: on the same head it used to wait for
    good, so approved PRs sat for hours), so the next approved PR goes first. Dilshan's push and the PR comment come once
    per head.
    Returns the PR numbers released.
    """
    released = []
    heads = {str(p["number"]): p["head"]["sha"] for p in prs}
    for n in list(plan) + [f.stem[4:] for f in pending]:
        since = state["handed"].setdefault(n, now)
        if now - since <= dl.STUCK or n in released:
            continue
        (dl.HERE / f"add-{n}.json").unlink(missing_ok=True)
        (dl.HERE / f"drop-{n}.txt").write_text("stuck", encoding="utf-8")
        head = heads.get(n, "")
        state["released"][n] = head
        state.setdefault("released_at", {})[n] = now
        state["handed"].pop(n, None)
        told = state.setdefault("stuck_told", {})
        if told.get(n) != head:  # once per head: a retry that sticks again is in the log only
            dl.push("ARVEX merge stuck", f"PR {n} waited over {dl.STUCK // 60} minutes in the merge helper, so I "
                                         "took it off the plan and moved on to the next approved PR. It gets another "
                                         "try in an hour.")
            dl.call("POST", f"/issues/{n}/comments", {"body": (
                f"### delivery-lead\n\nThis PR waited over {dl.STUCK // 60} minutes in the merge helper, so I took it "
                "off the plan "
                "and handed over the next approved PR instead. It keeps `ready-to-merge` and is handed over again "
                "when its branch changes, or in an hour.")})
            told[n] = head
        dl.log(f"#{n} released from the merge helper; another try in an hour")
        released.append(n)
    return released


def red_gate(dl, p):
    """#1658: the "Approval gate" contexts that are red on the PR's head. The merge helper blocks on any red check, so
    handing such a PR over stalls the line. A status that can't be read counts as not red: the helper still checks."""
    try:
        statuses = dl.call("GET", f"/commits/{p['head']['sha']}/status").get("statuses") or []
    except Exception as err:  # noqa: BLE001 - must not stop the merge order
        dl.log(f"#{p['number']} gate status unread: {type(err).__name__}")
        return []
    return [s["context"] for s in statuses if s["status"] in ("failure", "error")
            and (s["context"] == "Approval gate" or s["context"].startswith("Approval gate /"))]


def merge_step(dl, plan, pending, state, prs, now):
    """Wait for the PR in the merge helper, or hand over the next approved one. Returns the log note."""
    heads = {(str(p["number"]), p["head"]["sha"]) for p in prs}
    for key in ("released", "gate_red", "stuck_told"):  # a moved head or a closed PR is forgotten
        state[key] = {n: h for n, h in state.get(key, {}).items() if (n, h) in heads}
    at = state.setdefault("released_at", {})
    for n in state["released"]:  # released before #1555: its hour starts now, so it isn't kept back for good
        at.setdefault(n, now)
    for n in [n for n in at if n not in state["released"] or now - at[n] >= RETRY_RELEASED]:
        state["released"].pop(n, None)  # #1555: its hour is up, so it may be handed over again on the same head
        del at[n]
    for n in dl.release_stuck(plan, pending, state, prs, now):
        plan.pop(n, None)
        pending = [f for f in pending if f.stem[4:] != n]
        dl.log(f"#{n} stuck over {dl.STUCK // 60} minutes in the merge helper: taken off the plan")
    if plan or pending:
        n = (list(plan) or [f.stem[4:] for f in pending])[0]
        return f"waiting on #{n} in the merge helper"
    ready = [p for p in prs if p["base"]["ref"] == "main" and "ready-to-merge" in dl.label_names(p)
             and state["released"].get(str(p["number"])) != p["head"]["sha"]]
    if not ready:
        return "nothing approved to merge"
    nxt, skipped = None, []
    for p in dl.order(ready, prs):
        red = dl.red_gate(p)
        if not red:
            nxt = p
            break
        n, sha = str(p["number"]), p["head"]["sha"]
        skipped.append(f"#{n}")
        if state["gate_red"].get(n) != sha:  # one note per head; the gate is read again every round
            try:
                dl.call("POST", f"/issues/{n}/comments", {"body": (
                    f"### delivery-lead\n\n{', '.join(red)} is red on {sha[:7]}, so I skipped this PR and handed over "
                    "the next approved one. It is handed over once the gate is green on its head.")})
                state["gate_red"][n] = sha  # only after the post worked, so a failed note is retried
            except Exception as err:  # noqa: BLE001 - a missing note must not stop the next PR being handed over
                dl.log(f"#{n} gate-red note not posted: {type(err).__name__}")
    skip = f"; skipped {', '.join(skipped)} (red gate)" if skipped else ""
    if nxt is None:
        return "nothing approved to merge" + skip
    n = str(nxt["number"])
    head = nxt["head"]["sha"][:7]
    msg = f"Approved by the office approver (ready-to-merge) at {head}; merging in order by the Delivery Lead."
    (dl.HERE / f"add-{n}.json").write_text(json.dumps({n: [f"{nxt['title']} (#{n})", head, [], msg]}), encoding="utf-8")
    (dl.HERE / f"drop-{n}.txt").unlink(missing_ok=True)  # a stale drop from a helper that was down must not eat this add
    state["handed"][n] = now
    return f"handed #{n} to the merge helper ({len(ready) - 1 - len(skipped)} more approved waiting){skip}"
