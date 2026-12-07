"""The Delivery Lead's own clone and its catch-up with main (#1477, #1653), moved out of delivery_lead.py (#1778).

`dl` is delivery_lead.py's globals (module_view.ModuleView), read when used, so a patched `delivery_lead.git` or
`log` still takes effect. delivery_lead.py keeps a function of the same name for each of these.
"""
import pathlib
import tempfile
import time


def ensure_clone(dl):
    if not pathlib.Path(dl.REPO, ".git").exists():
        rc, out = dl.git("clone", "-q", "http://127.0.0.1:3000/arvex/ARVEX.git", dl.REPO, cwd=str(dl.HERE), timeout=None)
        if rc:
            raise RuntimeError(f"clone failed: {out[-200:]}")
    dl.git("fetch", "-q", "origin")


def catch_up_clean(dl, prs, state, out_of_time=lambda: False):
    """Once `out_of_time()` the rest is left unstamped, so the next round catches it up (#1653)."""
    now = time.time()
    fixed = []
    for p in prs:
        n = str(p["number"])
        if p["mergeable"] is not False or p["base"]["ref"] != "main":
            continue
        if now - state["caught_up"].get(n, 0) < dl.CATCH_UP_GAP:
            continue
        if out_of_time():
            dl.log("catch-up skipped: round budget")
            break
        state["caught_up"][n] = now
        head = p["head"]["sha"]
        rc, _ = dl.git("merge-tree", "--write-tree", "origin/main", head)
        if rc:
            continue  # a real conflict: the conflict fixer's job
        wt = tempfile.mkdtemp(prefix=f"dl-{n}-")
        try:  # a git call that times out must not leave the worktree behind
            dl.git("worktree", "add", "-q", "--detach", wt, head)
            rc, out = dl.git("-c", "user.name=arvex-bot", "-c", "user.email=arvex-bot@localhost", "merge", "--no-edit",
                             "-m", f"Catch up with main (#{n})", "origin/main", cwd=wt)
            if rc == 0 and out_of_time():  # the push is the slow network call: it waits for the next round
                del state["caught_up"][n]
                dl.log("catch-up skipped: round budget")
                break
            if rc == 0:
                rc, out = dl.git("push", "origin", f"HEAD:refs/heads/{p['head']['ref']}", cwd=wt)
                if rc == 0:
                    fixed.append(n)
                else:
                    dl.log(f"#{n} catch-up push failed: {out[-120:]}")
        finally:
            try:  # a cleanup that times out must not hide the merge or push error being raised
                dl.git("worktree", "remove", "--force", wt)
            except RuntimeError as err:
                dl.log(f"#{n} catch-up worktree not removed: {err}")
    return fixed
