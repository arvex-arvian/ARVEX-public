"""The merge helper's catch-up with main (#986, #987), moved out of auto_merge2.py (#1778).

`am` is auto_merge2.py's globals (module_view.ModuleView), read when used, so a patched `auto_merge2.log` or `git`
still takes effect. auto_merge2.py keeps a function of the same name for each of these.
"""
import subprocess
import sys


def patch_ids(am, rng):
    out = []
    for c in am.git("log", "--no-merges", "--format=%H", rng).split():
        r = subprocess.run(["git", "-C", am.W, "patch-id", "--stable"], input=am.git("show", "--format=", c),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        out.append(r.stdout.split(" ")[0])
    return sorted(out)


def catch_up(am, n, pr, base):
    """Replay the PR's own commits (after base) onto main; push as a merge commit. Returns (new head, carried)."""
    head, branch = pr["head"]["sha"], pr["head"]["ref"]
    am.run("rebase", "--abort")
    am.run("merge", "--abort")
    am.git("fetch", "-q", "gitea", "+refs/heads/main:refs/remotes/gitea/main", f"+refs/pull/{n}/head:refs/remotes/pr/{n}")
    main = am.git("rev-parse", "refs/remotes/gitea/main")
    am.git("checkout", "-q", "--detach", head)
    # First a plain merge of main: a clean one keeps the PR's own change exactly (changes already on main,
    # such as a squash-merged stack base, fold in without copies), so the approval carries over.
    if am.run("merge", "-q", "--no-edit", "-m", "Merge main into this branch", main).returncode == 0:
        new = am.git("rev-parse", "HEAD")
        am.git("push", "-q", "gitea", f"{new}:refs/heads/{branch}")
        am.log(f"#{n} caught up with main {main[:7]} by a clean merge: {head[:7]} -> {new[:7]}; approval carried over")
        return new, True
    am.run("merge", "--abort")
    if base:  # stacked on a merged PR: put this PR's own change (from where it left that PR) on top of main
        base = am.git("merge-base", head, base)
        r = am.run("merge-tree", "--write-tree", "--name-only", f"--merge-base={base}", main, head)
        if r.returncode:
            files = ", ".join(r.stdout.split()[1:]) or "?"
            am.log(f"#{n} own change clashes with main in {files}: needs the builder")
            return None
        tree = r.stdout.split()[0]
        new = am.git("commit-tree", tree, "-p", head, "-p", main, "-m", "Merge main into this branch")
        (am.OUT / f"catchup-{n}-{new[:7]}.txt").write_text(
            f"#{n} own change {base[:7]}..{head[:7]} merged onto main {main[:7]} as {new[:7]}\n" + am.git("diff", main, new),
            encoding="utf-8")
        am.git("push", "-q", "gitea", f"{new}:refs/heads/{branch}")
        am.log(f"#{n} caught up with main {main[:7]}: {head[:7]} -> {new[:7]} (own change from {base[:7]}, clean 3-way); "
               "approval carried over")
        return new, True
    am.git("checkout", "-q", "--detach", head)
    base = am.git("merge-base", main, head)
    r = am.run("rebase", "-q", "--onto", main, base)
    while r.returncode:
        files = am.git("diff", "--name-only", "--diff-filter=U").split()
        if not files:
            if am.run("diff", "--cached", "--quiet").returncode == 0:  # a commit already on main: drop it
                r = am.run("rebase", "--skip")
                continue
            am.run("rebase", "--abort")
            am.log(f"#{n} replay stopped: {(r.stderr or r.stdout).strip()[-200:]}")
            return None
        fx = subprocess.run([sys.executable, r"C:\gitea\office-tools\resolve_merge.py", *[am.W + "\\" + f for f in files]],
                            capture_output=True, text=True)
        if fx.returncode:
            am.run("rebase", "--abort")
            am.log(f"#{n} real conflict in {', '.join(files)}: needs the builder")
            return None
        am.git("add", *files)
        r = am.run("rebase", "--continue")
    tip = am.git("rev-parse", "HEAD")
    carried = am.patch_ids(f"{base}..{head}") == am.patch_ids(f"{main}..{tip}")
    new = am.git("commit-tree", am.git("rev-parse", "HEAD^{tree}"), "-p", head, "-p", main, "-m", "Merge main into this branch")
    rd = am.git("range-diff", "--no-color", f"{base}..{head}", f"{main}..{tip}", check=False)
    (am.OUT / f"catchup-{n}-{new[:7]}.txt").write_text(f"#{n} {head[:7]} -> {new[:7]} on main {main[:7]}\n{rd}",
                                                        encoding="utf-8")
    am.git("push", "-q", "gitea", f"{new}:refs/heads/{branch}")  # fast-forward: new has head as a parent
    am.log(f"#{n} caught up with main {main[:7]}: {head[:7]} -> {new[:7]}; "
           + ("every patch unchanged, approval carried over" if carried else "patches changed, needs a diff-only re-review"))
    return new, carried
