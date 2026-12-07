"""Shared fakes for the test checklist tests (#2279): a fake Gitea, merged PRs, tickets and one open checklist."""

import base64
import importlib.util
import pathlib
import sys

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(HERE))


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


build, tc = load("test_checklist_build"), load("test_checklist")
NOW = build.when("2026-12-01T10:00:00Z")
DAY = 12, 23  # hours: daytime and quiet hours
BOT = "arvex-bot"  # the login the checklist script posts as


class Gitea:
    def __init__(self, prs=(), issues=None, comments=None, down=False):
        self.prs, self.issues, self.comments, self.down = list(prs), dict(issues or {}), dict(comments or {}), down
        self.posted, self.patched, self.created = [], [], []

    def __call__(self, method, path, body=None):
        if self.down:
            raise OSError("Gitea down")
        bare = path.split("?")[0]
        if method == "POST" and bare == "/issues":
            n = 900 + len(self.created)
            self.issues[n] = {"number": n, "state": "open", "title": body["title"], "body": body["body"],
                              "created_at": "2026-12-01T09:00:00Z", "user": {"login": BOT}}
            self.created.append(body)
            return {"number": n}
        if method == "POST":
            self.posted.append((int(bare.split("/")[2]), body["body"]))
            return {}
        if method == "PATCH":
            n = int(bare.split("/")[2])
            self.patched.append(n)
            self.issues[n]["state"] = body["state"]
            return {}
        if bare == "/pulls":
            return self.prs if "page=1" in path else []
        if bare.startswith("/labels"):
            return [{"name": "feature", "id": 1}, {"name": "bug", "id": 2}]
        if bare.startswith("/actions/variables"):
            return {"data": "dilshan"}
        if bare == "/issues":
            return [i for i in self.issues.values() if i["state"] == "open"]
        if bare.endswith("/comments"):
            return self.comments.get(int(bare.split("/")[2]), [])
        if bare.endswith("/files"):
            return [{"filename": "changelog.d/7.md"}]
        if bare.startswith("/contents"):
            return {"content": base64.b64encode(b"## Added\n- Say 'lights on', expected: the desk lamp turns on")}
        if bare.startswith("/pulls/"):
            return {"merge_commit_sha": "abc"}
        if bare == "/milestones":
            return []
        if bare == "/user":
            return {"login": BOT}
        return self.issues[int(bare.split("/")[2])]


def pr(n, body):
    return {"number": n, "title": f"PR {n}", "body": body, "merged": True,
            "merged_at": "2026-11-30T20:00:00Z", "updated_at": "2026-11-30T20:00:00Z"}


def ticket(n, area="PC", labels=()):
    return {"number": n, "state": "open", "title": f"Ticket {n}", "body": f"area: **{area}**",
            "labels": [{"name": x} for x in labels]}


def run(gitea, st, hour=DAY[0], now=NOW, pushes=None):
    pushes = [] if pushes is None else pushes
    return tc.run(gitea, st, now, hour, send=lambda t, m: pushes.append(m) or True, clock=lambda: 0)


def checklist(gitea, body):
    """Checklist #50 open in `gitea` with `body`, and the state a round left for it."""
    gitea.issues[50] = {"number": 50, "state": "open", "title": "Test checklist 2026-12-01", "body": body,
                        "created_at": "2026-12-01T09:00:00Z", "user": {"login": BOT}}
    return {"open": 50, "total": 2, "left": 2, "last_published": NOW - 3600}


BODY = build.render([build.fill(build.Feature("f:#7", prs=[10], title="A"), None),
                     build.fill(build.Feature("f:#8", prs=[11], title="B"), None)], "1 Dec")
