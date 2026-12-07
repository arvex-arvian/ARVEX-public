"""Import cloud builders' out/ bundles into Gitea as branches with one PR each."""
import base64
import json
import pathlib
import re
import subprocess
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # #1572: git_auth sits next to this file
import git_auth  # noqa: E402

REPO_DIR = r"C:\gitea\work\ARVEX"
API = "http://127.0.0.1:3000/api/v1/repos/arvex/ARVEX"
TOKEN = pathlib.Path(r"C:\gitea\secrets\bot-token.txt").read_text().strip()
AUTH = "Authorization: Basic " + base64.b64encode(f"arvex-bot:{TOKEN}".encode()).decode()
DONE = pathlib.Path(r"C:\gitea\import\imported.txt")


def git(*args, check=True):
    r = subprocess.run(["git", "-C", REPO_DIR, *args], capture_output=True, text=True, env=git_auth.env(AUTH))
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]} failed: {r.stderr.strip()[-400:]}")
    return r.stdout.strip()


def call(method, path, body=None, timeout=60):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"token {TOKEN}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # #1515: one stalled Gitea call must not hold every guard
        raw = r.read()
        return json.loads(raw) if raw else None


def gitea_ticket(old: str) -> int | None:
    """The open Gitea ticket rebuilt from GitHub #old, if any."""
    page = 1
    while True:
        got = call("GET", f"/issues?state=all&type=issues&labels=from-github&limit=50&page={page}")
        for i in got:
            if re.search(rf"was GitHub #{old}\b", i.get("body") or ""):
                return i["number"]
        if len(got) < 50:
            return None
        page += 1


def main(pairs):
    done = set(DONE.read_text().split("\n")) if DONE.exists() else set()
    git("fetch", "-q", "gitea")
    remote = set(git("ls-remote", "--heads", "gitea").replace("\t", " ").split())
    in_review = [lb["id"] for lb in call("GET", "/labels?limit=100") if lb["name"] == "in-review"]
    for name, blob in pairs:
        if name in done:
            continue
        ok = subprocess.run(["git", "-C", REPO_DIR, "bundle", "verify", blob], capture_output=True, text=True)
        if ok.returncode:
            print(f"{name}: SKIP, bundle needs commits we don't have: {ok.stderr.strip()[-200:]}")
            continue
        for line in git("bundle", "list-heads", blob).splitlines():
            sha, ref = line.split()
            branch = ref.removeprefix("refs/heads/")
            if f"refs/heads/{branch}" in remote:
                # A fix on top of an imported branch: fast-forward only, never force.
                git("fetch", "-q", "-f", blob, f"{ref}:refs/heads/import/{branch}")
                pushed = subprocess.run(["git", "-C", REPO_DIR, "push", "-q", "gitea",
                                         f"refs/heads/import/{branch}:refs/heads/{branch}"], capture_output=True, text=True,
                                        env=git_auth.env(AUTH))
                if pushed.returncode == 0:
                    print(f"{name}: {branch} updated to {sha[:7]}")
                    continue
                if sha in remote:  # already on Gitea under a restacked name
                    print(f"{name}: {branch} {sha[:7]} already imported")
                    continue
                # Restacked by the builder: a new branch and PR, and the old PR is closed (never force-push).
                old_prs = [p for p in call("GET", "/pulls?state=open&limit=50") if p["head"]["ref"] == branch]
                n = 2
                while f"refs/heads/{branch}-r{n}" in remote:
                    n += 1
                newb = f"{branch}-r{n}"
                git("push", "-q", "gitea", f"refs/heads/import/{branch}:refs/heads/{newb}")
                old = old_prs[0] if old_prs else None
                title = (old["title"] if old else git("log", "-1", "--format=%s", sha)) + " (restacked)"
                body = ((old["body"] or "") if old else "") + f"\n\nRestacked by the builder (bundle `out/{name}`, head {sha[:7]})."
                pr = call("POST", "/pulls", {"title": title, "head": newb, "base": "main", "body": body.strip(),
                                             "labels": in_review})
                if old:
                    call("POST", f"/issues/{old['number']}/comments", {"body": f"Replaced by #{pr['number']} (restacked)."})
                    call("PATCH", f"/pulls/{old['number']}", {"state": "closed"})
                print(f"{name}: restacked as {newb} -> PR #{pr['number']}" + (f" (closed #{old['number']})" if old else ""))
                continue
            git("fetch", "-q", "-f", blob, f"{ref}:refs/heads/import/{branch}")
            git("push", "-q", "gitea", f"refs/heads/import/{branch}:refs/heads/{branch}")
            subject = git("log", "-1", "--format=%s", sha)
            old = re.match(r"(\d+)-", name)
            body = ""
            if old:
                n = gitea_ticket(old.group(1))
                body = f"Closes #{n} (was GitHub #{old.group(1)})" if n else f"From the cloud builders (GitHub #{old.group(1)})"
            body += f"\n\nImported from the cloud builders' bundle `out/{name}` (head {sha[:7]})."
            pr = call("POST", "/pulls", {"title": re.sub(r"\s*\(#\d+\)\s*$", "", subject), "head": branch,
                                         "base": "main", "body": body.strip(), "labels": in_review})
            print(f"{name}: {branch} -> PR #{pr['number']}")
        with DONE.open("a") as f:
            f.write(name + "\n")


if __name__ == "__main__":
    main([a.split("=", 1) for a in sys.argv[1:]])
