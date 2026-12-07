"""Merge approved PRs when CI is green, in dependency order, and keep them up to date with main by itself.

Plan file (JSON): {"PR": [merge title, approved sha prefix, [dep PRs], approver note, optional own-commits base sha]}

When an approved PR clashes with main (#986, usage-1): merge main into it; if that clashes, replay its own commits onto main in
C:\\gitea\\work\\wt-auto. README/CHANGELOG/doc-section clashes are settled by resolve_merge.py; any other clash
is logged as "needs the builder" and the PR is left alone. The result is recorded as a merge commit (parents: the
PR head and main, tree: the replayed result), so it lands on the SAME branch as a normal fast-forward push.
Approval carry-over (#987, usage-2): when every own commit has the same patch-id after the replay, the approval
stays and only CI runs again; otherwise the range-diff is saved and the PR waits for a diff-only re-review.
Every cycle writes C:\\gitea\\office-state.md (#992, usage-7).
Usage: auto_merge2.py plan.json [more plans...]

The catch-up sits in merge_catch_up.py and the loop in merge_loop.py, next to this file (#1778). A green PR
behind main is caught up and re-checked before it merges (merge_fresh.py, #2337).
"""
import datetime as dt
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # #1778: loaded by file path, not as a package
import git_auth  # noqa: E402 - sits next to this file
import merge_catch_up  # noqa: E402 - sits next to this file
import merge_loop  # noqa: E402 - sits next to this file
from import_bundles import AUTH, call  # noqa: E402
from module_view import ModuleView  # noqa: E402

W = r"C:\gitea\work\wt-auto"
LOG = pathlib.Path(r"C:\gitea\log\auto-merge2.log")
STATE = pathlib.Path(r"C:\gitea\office-state.md")
OUT = pathlib.Path(r"C:\gitea\import\outgoing")
PLANS = [pathlib.Path(__file__).with_name(a) for a in sys.argv[1:]]
ID = ["-c", "user.name=arvex-bot", "-c", "user.email=arvex-bot@localhost", "-c", "core.editor=true"]
LIVE = ModuleView(globals())  # #1778: the helpers read this file's globals through it, so patched ones take effect


def log(msg):
    line = f"{dt.datetime.now():%d %b %H:%M} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(*a, **kw):
    return subprocess.run(["git", *ID, "-C", W, *a], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=git_auth.env(AUTH), **kw)


def git(*a, check=True):
    r = run(*a)
    if check and r.returncode:
        raise RuntimeError(f"git {a[0]}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def ensure_worktree():
    if not pathlib.Path(W).exists():
        subprocess.run(["git", "-C", r"C:\gitea\work\ARVEX", "worktree", "add", "-q", "--detach", W],
                       capture_output=True, text=True, check=True)


def ci(sha):
    ctx = {}
    # The combined status: /statuses can list only the API-written gate and miss CI (#1445, 9 Nov).
    for s in call("GET", f"/commits/{sha}/status").get("statuses") or []:
        ctx.setdefault(s["context"], s["status"])
    # Any red check stops the merge, not only the tests (#1495: #1491 merged with the conflict check and the
    # security scan red). A red "Approval gate /" job counts too, even when the "Approval gate" status is green (#1562).
    # When that job only went red because its run was cancelled or stopped (by a newer run of the same PR, #1658),
    # the gate is run again once per commit and the merge waits for its result (12 Nov, #1523).
    gate_ok = ctx.get("Approval gate") == "success"
    for name, state in ctx.items():
        if state in ("failure", "error") and "windows" not in name:
            if gate_ok and name.startswith("Approval gate /") and rerun_gate(sha):
                log(f"{sha[:7]}: check '{name}' is {state}; ran the gate job again, waiting for it")
                return None
            log(f"{sha[:7]}: check '{name}' is {state}")
            return False
    must = {k: v for k, v in ctx.items() if k.startswith(("Merge conflict check", "Security /"))}
    if any(v in ("pending", "running", "waiting") for v in must.values()):
        return None
    tests = {k: v for k, v in ctx.items() if "test (" in k and "windows" not in k}
    if not tests:
        # Gitea writes no commit status for dispatched CI (#1254): read the newest dispatched ci.yml run on this sha.
        runs = call("GET", f"/actions/runs?head_sha={sha}&event=workflow_dispatch&limit=20").get("workflow_runs") or []
        runs = [r for r in runs if r.get("path", "").startswith("ci.yml") and r.get("head_sha") == sha]
        if not runs or runs[0].get("status") != "completed":
            return None
        return runs[0].get("conclusion") == "success"
    if any(v in ("pending", "running", "waiting") for v in tests.values()):
        return None
    return all(v == "success" for v in tests.values())


GATE_RERUN = set()


def rerun_gate(sha):
    """Run the newest finished approval-gate run on this commit again, once per commit. True if it is (re)running."""
    runs = call("GET", f"/actions/runs?head_sha={sha}&limit=30").get("workflow_runs") or []
    runs = [r for r in runs if r.get("path", "").startswith("approval-gate.yml") and r.get("head_sha") == sha]
    if not runs:
        return False
    newest = max(runs, key=lambda r: r["id"])
    if newest.get("status") != "completed":
        return True  # a newer gate run is queued or running: wait for its result
    # Only a cancelled or stopped run gets its one retry; a real failure (a denied gate) stays red.
    if sha in GATE_RERUN or newest.get("conclusion") not in ("cancelled", "skipped"):
        return False
    try:
        call("POST", f"/actions/runs/{newest['id']}/rerun")
    except Exception as err:  # Gitea refused or timed out: keep the merge blocked, try again next round
        log(f"{sha[:7]}: re-running gate run {newest['id']} failed: {err}")
        return False
    GATE_RERUN.add(sha)
    return True


def patch_ids(rng):
    return merge_catch_up.patch_ids(LIVE, rng)


def repo_check_red(sha):
    """True when the only red checks on this commit are whole-repo ones (security scan, conflict check)."""
    ctx = {}
    for s in call("GET", f"/commits/{sha}/status").get("statuses") or []:
        ctx.setdefault(s["context"], s["status"])
    red = [k for k, v in ctx.items() if v in ("failure", "error")]
    return bool(red) and all(k.startswith(("Security /", "Merge conflict check")) for k in red)


def catch_up(n, pr, base):
    return merge_catch_up.catch_up(LIVE, n, pr, base)


def write_state(plan, notes):
    return merge_loop.write_state(LIVE, plan, notes)


def main():
    return merge_loop.main(LIVE)


if __name__ == "__main__":
    main()
