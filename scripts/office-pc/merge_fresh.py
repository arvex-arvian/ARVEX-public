"""Merge only a head that already contains today's main (#2337).

Main went red after #2093 merged: its checks were green on the branch, but the branch was behind main and had no
clash, so the merge helper never caught it up. Before each merge, merge_loop.py asks `hold()` here. A head behind
main is caught up by the existing catch_up() (a clean merge of main keeps the approval) and waits for its checks
on the new head; a head that already has main goes on as before, with no extra CI run.

`am` is auto_merge2.py's globals (module_view.ModuleView), read when used, so a patched `subprocess`, `log` or
`catch_up` still takes effect.
"""
import os

GIT_TIMEOUT = 120  # seconds for each git call here; a hung fetch must not hold the merge line (lesson 23)
WINDOWS = os.name == "nt"


def kill_tree(am, proc):
    """#1653: on Windows, killing git.exe leaves git-remote-http.exe holding the output pipe, so kill the whole tree."""
    if WINDOWS:
        try:
            am.subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        except (OSError, am.subprocess.TimeoutExpired):
            pass  # a stuck or missing taskkill must not keep git.exe alive
    proc.kill()


def run(am, *args):
    """(returncode, stdout, stderr) of git in wt-auto. Past GIT_TIMEOUT its whole tree is killed and it raises, as in
    lead_calls.git(): subprocess.run(timeout=) kills only git.exe, then waits on the pipe with no timeout (#1653)."""
    proc = am.subprocess.Popen(["git", *am.ID, "-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=30",
                                "-C", am.W, *args], stdout=am.subprocess.PIPE, stderr=am.subprocess.PIPE, text=True,
                               encoding="utf-8", errors="replace", env=am.git_auth.env(am.AUTH))
    try:
        out, err = proc.communicate(timeout=GIT_TIMEOUT)
    except am.subprocess.TimeoutExpired:
        kill_tree(am, proc)
        try:
            proc.communicate(timeout=5)
        except am.subprocess.TimeoutExpired:
            pass
        raise RuntimeError(f"git {args[0]} timed out after {GIT_TIMEOUT}s") from None  # never the command line
    return proc.returncode, (out or "").strip(), (err or out or "").strip()[-300:]


def main_tip_if_behind(am, n, head):
    """Fetch main and this PR's head; return main's sha when it is not in `head`, else None. Raises on a git error."""
    for args in (("fetch", "-q", "gitea", "+refs/heads/main:refs/remotes/gitea/main",
                  f"+refs/pull/{n}/head:refs/remotes/pr/{n}"), ("rev-parse", "refs/remotes/gitea/main")):
        rc, main, err = run(am, *args)
        if rc:
            raise RuntimeError(f"git {args[0]}: {err}")
    rc, _out, err = run(am, "merge-base", "--is-ancestor", main, head)
    if rc not in (0, 1):  # 128: a missing commit. Never read a failed check as "up to date".
        raise RuntimeError(f"git merge-base --is-ancestor: {err}")
    return main if rc else None


def hold(am, n, pr, base, plan, notes, tried):
    """True when #n must not merge this round: its head is behind main. Catches it up once per main tip."""
    head = pr["head"]["sha"]
    main = main_tip_if_behind(am, n, head)
    if main is None:
        return False
    if tried.get(f"fresh-{n}") == main:  # already caught up to this main tip: wait for the new head, don't loop
        return True
    title, approved, _deps, note = plan[n][:4]  # a stacked PR's base (item 4) is dropped on purpose, as on a clash
    got = am.catch_up(n, pr, base)
    tried[f"fresh-{n}"] = main  # set only once catch_up returned: one that raised is tried again next round
    if not got:
        notes.append(f"#{n} clashes with main and needs the builder")
        plan.pop(n)
        return True
    new, carried = got
    if not carried:
        notes.append(f"#{n} caught up to {new[:7]}: needs a diff-only re-review "
                     f"(C:\\gitea\\import\\outgoing\\catchup-{n}-{new[:7]}.txt)")
        plan.pop(n)
        return True
    plan[n] = [title, new[:7], [], note.replace(approved, new[:7]) +
               f" Caught up with main {main[:7]} before merging; every patch unchanged (approval carried over from {approved})."]
    am.log(f"#{n} behind main {main[:7]}: caught up to {new[:7]}, waiting for checks")
    return True
