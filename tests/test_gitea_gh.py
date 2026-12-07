"""Tests for scripts/gitea/gh, the gh stand-in that answers from Gitea. A fake HTTP layer, no network."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import shutil
import sys
import urllib.error
from pathlib import Path

import pytest

GH_PATH = Path(__file__).resolve().parents[1] / "scripts" / "gitea" / "gh"
_loader = importlib.machinery.SourceFileLoader("gitea_gh", str(GH_PATH))
_spec = importlib.util.spec_from_loader("gitea_gh", _loader)
gh = importlib.util.module_from_spec(_spec)
sys.modules["gitea_gh"] = gh  # dataclasses look the module up while it loads
_loader.exec_module(gh)

REPO = "arvex/ARVEX"
R = f"repos/{REPO}"
SHA = "a" * 40


class FakeHttp:
    """Answers (method, path) from a table; a value may be a callable(query, body). Records every call."""

    def __init__(self, routes: dict | None = None) -> None:
        self.routes = dict(routes or {})
        self.calls: list[tuple[str, str, dict, object]] = []

    def request(self, method, path, query=None, body=None):
        self.calls.append((method, path, dict(query or {}), body))
        if (method, path) not in self.routes:
            raise gh.HttpError(404, "Not Found")
        answer = self.routes[(method, path)]
        if answer is None:  # an empty answer, such as 204 No Content
            return gh.Response(204, {}, b"")
        if callable(answer):
            answer = answer(dict(query or {}), body)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, gh.Response):
            return answer
        return gh.Response(200, {"content-type": "application/json"}, json.dumps(answer).encode())

    def sent(self, method, path=None):
        return [c for c in self.calls if c[0] == method and (path is None or c[1] == path)]


def run(argv, http, monkeypatch=None):
    return gh.main(argv + ([] if "--repo" in argv or "-R" in argv or argv[0] == "api" else ["--repo", REPO]), http)


def user(name="arvex-bot"):
    return {"login": name, "username": name, "full_name": ""}


def label(name, id_):
    return {"id": id_, "name": name, "color": "0e8a16", "description": ""}


LABELS = [label("ready-to-merge", 1), label("changes-requested", 2), label("bug", 3), label("feature", 4)]


def issue(number=7, **kw):
    item = {"id": 100 + number, "number": number, "title": f"Ticket {number}", "body": "text", "state": "open",
            "user": user(), "labels": [], "milestone": None, "comments": 0, "is_locked": False,
            "created_at": "2026-10-28T09:00:00+11:00", "updated_at": "2026-10-28T10:00:00+11:00",
            "closed_at": None, "html_url": f"http://g/{REPO}/issues/{number}"}
    item.update(kw)
    return item


def pr(number=5, **kw):
    item = issue(number, html_url=f"http://g/{REPO}/pulls/{number}", draft=False, mergeable=True, merged=False,
                 merged_by=None, merged_at=None,
                 head={"ref": "office/x", "sha": SHA, "repo_id": 1, "repo": {"name": "ARVEX", "owner": user("arvex")}},
                 base={"ref": "main", "sha": "b" * 40, "repo_id": 1})
    item.update(kw)
    return item


# ---------------------------------------------------------------- helpers


def test_utc_writes_github_times_and_null_for_never():
    assert gh.utc("2026-10-28T09:34:47+11:00") == "2026-10-27T22:34:47Z"
    assert gh.utc("2026-10-27T22:34:47Z") == "2026-10-27T22:34:47Z"
    assert gh.utc("1970-01-01T11:00:00+11:00") is None
    assert gh.utc("0001-01-01T00:00:00Z") is None
    assert gh.utc("not a time") == "not a time"
    assert gh.utc(None) is None


def test_link_next_keeps_only_the_api_path():
    headers = {"link": '<https://other.host/api/v1/repos/a/b/issues?limit=2&page=2>; rel="next",'
                       '<https://other.host/api/v1/repos/a/b/issues?limit=2&page=9>; rel="last"'}
    assert gh.link_next(headers) == "repos/a/b/issues?limit=2&page=2"
    assert gh.link_next({"link": '<https://h/api/v1/x?page=1>; rel="prev"'}) is None
    assert gh.link_next({}) is None


def test_parse_search_reads_qualifiers_and_words():
    s = gh.parse_search('closed:>=2026-10-14 in:title "Office health" label:bug is:open')
    assert s.title_only and s.words == ["Office health"] and s.labels == ["bug"] and s.state == "open"
    assert s.dates[0][0:2] == ("closed", ">=")
    assert s.since().isoformat() == "2026-10-14T00:00:00+00:00"
    yes = issue(title="Bug: Office health: stuck", closed_at="2026-10-20T00:00:00Z",
                labels=[label("bug", 3)])
    assert s.matches(yes)
    assert not s.matches({**yes, "closed_at": "2026-10-01T00:00:00Z"})
    assert not s.matches({**yes, "title": "Something else", "body": "Office health"})  # in:title
    assert not s.matches({**yes, "labels": []})


def test_parse_search_rejects_a_bad_date():
    with pytest.raises(gh.GhError, match="could not read the date"):
        gh.parse_search("updated:>=yesterday")


def test_walk_reads_pages_lazily_and_stops_at_total_count():
    pages = {"1": [issue(n) for n in range(1, 51)], "2": [issue(n) for n in range(51, 61)]}

    def answer(q, body):
        return gh.Response(200, {"x-total-count": "60"}, json.dumps(pages.get(q["page"], [])).encode())

    http = FakeHttp({("GET", f"{R}/issues"): answer})
    g = gh.Gitea(http, REPO)
    assert len(g.items(f"{R}/issues")) == 60
    assert [c[2]["page"] for c in http.calls] == ["1", "2"]
    http.calls.clear()
    assert len(g.items(f"{R}/issues", limit=1)) == 1
    assert len(http.calls) == 1  # one page is enough for one item


def test_walk_follows_link_header_when_the_server_caps_pages_lower():
    def answer(q, body):
        page = int(q["page"])
        links = '<https://h/api/v1/x?page=2>; rel="next"' if page == 1 else '<https://h/api/v1/x?page=1>; rel="prev"'
        return gh.Response(200, {"link": links}, json.dumps([issue(page)]).encode())

    http = FakeHttp({("GET", f"{R}/issues"): answer})
    assert [i["number"] for i in gh.Gitea(http, REPO).items(f"{R}/issues")] == [1, 2]


# ---------------------------------------------------------------- environment and errors


def test_no_token_is_an_error_and_the_token_is_never_printed(monkeypatch, capsys):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITEA_TOKEN", raising=False)
    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000")
    assert gh.main(["issue", "list", "--repo", REPO]) == 1
    assert "no token" in capsys.readouterr().err


def test_server_url_falls_back_to_github_server_url(monkeypatch):
    monkeypatch.delenv("GITEA_URL", raising=False)
    monkeypatch.setenv("GITHUB_SERVER_URL", "http://gitea:3000/")
    assert gh.api_base() == "http://gitea:3000/api/v1"
    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/api/v1")
    assert gh.api_base() == "http://127.0.0.1:3000/api/v1"
    monkeypatch.delenv("GITEA_URL")
    monkeypatch.delenv("GITHUB_SERVER_URL")
    with pytest.raises(gh.GhError, match="GITEA_URL"):
        gh.api_base()


def test_repo_comes_from_flag_or_environment(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7)})
    assert gh.main(["issue", "view", "7", "--json", "number"], http) == 1
    assert "no repository" in capsys.readouterr().err
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    assert gh.main(["issue", "view", "7", "--json", "number"], http) == 0
    assert gh.main(["issue", "view", "7", "-R", f"gitea.host/{REPO}", "--json", "number"], http) == 0


def test_http_sends_the_token_with_a_timeout_and_keeps_it_out_of_errors(monkeypatch, capsys):
    seen = {}

    def fake_urlopen(req, timeout):
        seen["auth"], seen["timeout"], seen["url"] = req.get_header("Authorization"), timeout, req.full_url
        raise urllib.error.HTTPError(req.full_url, 500, "boom", {}, io.BytesIO(b'{"message": "server broke"}'))

    monkeypatch.setattr(gh._OPENER, "open", fake_urlopen)
    monkeypatch.setenv("GH_TOKEN", "sekret-token-123")
    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000")
    assert gh.main(["issue", "view", "7", "--repo", REPO, "--json", "number"]) == 1
    out = capsys.readouterr()
    assert seen["auth"] == "token sekret-token-123" and seen["timeout"] == gh.TIMEOUT
    assert seen["url"] == f"http://127.0.0.1:3000/api/v1/{R}/issues/7"
    assert "server broke" in out.err and "sekret" not in out.err + out.out


def test_redirects_are_not_followed_so_the_token_stays_home():
    assert gh._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example/") is None


def test_unreachable_server_is_a_clear_error(monkeypatch, capsys):
    def fake_urlopen(req, timeout):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(gh._OPENER, "open", fake_urlopen)
    monkeypatch.setenv("GH_TOKEN", "t")
    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000")
    assert gh.main(["pr", "view", "5", "--repo", REPO, "--json", "number"]) == 1
    assert "could not reach" in capsys.readouterr().err


def test_bad_usage_exits_2(capsys):
    assert gh.main(["issue", "frobnicate"], FakeHttp()) == 2


# ---------------------------------------------------------------- issues


def test_issue_list_shapes_github_fields(capsys):
    milestone = {"id": 2, "title": "Phase 6", "description": "", "due_on": None}
    item = issue(9, labels=[label("bug", 3)], milestone=milestone, comments=1)
    http = FakeHttp({("GET", f"{R}/issues"): [item], ("GET", f"{R}/labels"): LABELS,
                     ("GET", f"{R}/issues/9/comments"): [{"id": 1, "user": user("dilshan"), "body": "hi",
                                                           "created_at": "2026-10-28T09:00:00+11:00"}]})
    assert run(["issue", "list", "--label", "bug", "--json",
                "number,title,labels,milestone,author,comments,updatedAt,state"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == [{"number": 9, "title": "Ticket 9", "labels": [{"id": "3", "name": "bug", "color": "0e8a16",
                                                                  "description": ""}],
                    "milestone": {"number": 2, "title": "Phase 6", "description": "", "dueOn": None},
                    "author": {"login": "arvex-bot", "name": "", "is_bot": False},
                    "comments": [{"id": "1", "author": {"login": "dilshan", "name": "", "is_bot": False},
                                  "body": "hi", "createdAt": "2026-10-27T22:00:00Z", "updatedAt": None, "url": ""}],
                    "updatedAt": "2026-10-27T23:00:00Z", "state": "OPEN"}]
    query = http.sent("GET", f"{R}/issues")[0][2]
    assert query["type"] == "issues" and query["state"] == "open" and query["labels"] == "bug"


PAUSE = ["issue", "list", "--label", "office-paused", "--limit", "1", "--json", "number", "-q", "length"]


def pause_http(labels, issues):
    """A Gitea that ignores the `labels` filter, as the real one does for a label that doesn't exist."""
    return FakeHttp({("GET", f"{R}/labels"): labels, ("GET", f"{R}/issues"): issues})


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq on PATH (the Linux runner has it)")
def test_pause_check_label_missing_is_not_paused(capsys):
    http = pause_http(LABELS, [issue(1), issue(2)])
    assert run(PAUSE, http) == 0
    assert capsys.readouterr().out.strip() == "0"
    assert not http.sent("GET", f"{R}/issues")


def test_ops_issue_lookup_with_a_missing_label_is_empty(capsys):
    """Guards usage watch and the health check: no office-ops label must not match ordinary tickets."""
    http = pause_http(LABELS, [issue(1), issue(2)])
    assert run(["issue", "list", "-R", "arvex/ARVEX", "--state", "open", "--label", "office-ops", "--limit", "1",
                "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == []


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq on PATH (the Linux runner has it)")
def test_pause_check_label_unused_is_not_paused(capsys):
    http = pause_http(LABELS + [label("office-paused", 9)], [issue(1), issue(2, labels=[label("bug", 3)])])
    assert run(PAUSE, http) == 0
    assert capsys.readouterr().out.strip() == "0"


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq on PATH (the Linux runner has it)")
def test_pause_check_one_paused_issue_is_paused(capsys):
    paused = issue(2, labels=[label("office-paused", 9)])
    assert run(PAUSE, pause_http(LABELS + [label("office-paused", 9)], [issue(1), paused])) == 0
    assert capsys.readouterr().out.strip() == "1"


def test_issue_list_with_two_labels_needs_both(capsys):
    both = issue(3, labels=[label("bug", 3), label("feature", 4)])
    http = pause_http(LABELS, [issue(1, labels=[label("bug", 3)]), issue(2, labels=[label("feature", 4)]), both])
    assert run(["issue", "list", "--label", "bug", "--label", "feature", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 3}]


def test_issue_list_search_filters_and_passes_since(capsys):
    old = issue(1, state="closed", closed_at="2026-10-01T00:00:00Z")
    new = issue(2, state="closed", closed_at="2026-10-20T00:00:00Z")
    http = FakeHttp({("GET", f"{R}/issues"): [new, old]})
    assert run(["issue", "list", "--state", "closed", "--search", "closed:>=2026-10-14", "--json", "number,state"],
               http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 2, "state": "CLOSED"}]
    assert http.calls[0][2]["since"] == "2026-10-14T00:00:00Z"


def test_issue_list_author_filter_and_limit(capsys):
    http = FakeHttp({("GET", f"{R}/issues"): [issue(3, user=user("dilshan")), issue(2), issue(1)]})
    assert run(["issue", "list", "--author", "arvex-bot", "--limit", "1", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 2}]


def test_the_github_bot_author_means_the_office_logins_on_gitea(monkeypatch, capsys):
    # `--author app/github-actions` (the ideas run's daily count, platform_safety) finds the office's own
    # Gitea logins from OFFICE_BOTS, and nobody else's tickets (#123).
    items = [issue(4, user=user("gitea-actions")), issue(3, user=user("dilshan")), issue(2), issue(1, user=user("x"))]
    http = FakeHttp({("GET", f"{R}/issues"): items})
    monkeypatch.setenv("OFFICE_BOTS", "arvex-bot,gitea-actions,github-actions[bot]")
    assert run(["issue", "list", "--author", "app/github-actions", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 4}, {"number": 2}]
    # Without OFFICE_BOTS (use-gh.sh did not run) it matches only the literal name, so nothing here.
    monkeypatch.delenv("OFFICE_BOTS")
    assert run(["issue", "list", "--author", "app/github-actions", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_pr_list_filters_by_author(monkeypatch, capsys):
    http = FakeHttp({("GET", f"{R}/pulls"): [pr(6, user=user("dilshan")), pr(5)]})
    monkeypatch.setenv("OFFICE_BOTS", "arvex-bot")
    assert run(["pr", "list", "--state", "all", "--author", "app/github-actions", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 5}]
    assert run(["pr", "list", "--author", "dilshan", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 6}]


def test_issue_list_stops_scanning_at_the_cap(monkeypatch, capsys):
    monkeypatch.setattr(gh, "MAX_SCAN", 60)

    def answer(q, body):  # an endless list where nothing matches
        return gh.Response(200, {"link": '<https://h/api/v1/x?page=9>; rel="next"'},
                           json.dumps([issue(n, user=user("other")) for n in range(50)]).encode())

    http = FakeHttp({("GET", f"{R}/issues"): answer})
    assert run(["issue", "list", "--author", "arvex-bot", "--json", "number"], http) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == [] and len(http.calls) == 2 and "may be incomplete" in out.err


def test_issue_view_not_found_exits_1(capsys):
    assert run(["issue", "view", "99", "--json", "number"], FakeHttp()) == 1
    assert "Could not resolve" in capsys.readouterr().err


def test_unknown_json_field_is_an_error_listing_the_fields(capsys):
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7)})
    assert run(["issue", "view", "7", "--json", "number,frobs"], http) == 1
    err = capsys.readouterr().err
    assert 'Unknown JSON field: "frobs"' in err and "stateReason" in err


def test_issue_view_closed_reads_completed(capsys):
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7, state="closed", closed_at="2026-10-28T00:00:00Z")})
    assert run(["issue", "view", "7", "--json", "state,stateReason,closedAt"], http) == 0
    assert json.loads(capsys.readouterr().out) == {"state": "CLOSED", "stateReason": "COMPLETED",
                                                   "closedAt": "2026-10-28T00:00:00Z"}


def test_issue_view_plain_with_comments(capsys):
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7, comments=1),
                     ("GET", f"{R}/issues/7/comments"): [{"id": 1, "user": user("dilshan"), "body": "please",
                                                           "created_at": "2026-10-28T09:00:00Z"}]})
    assert run(["issue", "view", "7", "--comments"], http) == 0
    out = capsys.readouterr().out
    assert "title:\tTicket 7" in out and "please" in out and "dilshan" in out


def test_issue_create_sends_label_ids_and_prints_the_url(capsys):
    http = FakeHttp({("GET", f"{R}/labels"): LABELS,
                     ("POST", f"{R}/issues"): {"number": 12, "html_url": "http://g/i/12"}})
    assert run(["issue", "create", "--title", "Bug: x", "--body", "b", "--label", "bug,feature"], http) == 0
    assert capsys.readouterr().out.strip() == "http://g/i/12"
    assert http.sent("POST")[0][3] == {"title": "Bug: x", "body": "b", "labels": [3, 4]}


def test_issue_create_puts_a_new_ticket_in_its_milestone(capsys):
    http = FakeHttp({("GET", f"{R}/labels"): LABELS,
                     ("GET", f"{R}/milestones"): [{"id": 7, "title": "Office wiring"}, {"id": 8, "title": "v0.1.0"}],
                     ("POST", f"{R}/issues"): {"number": 12, "html_url": "http://g/i/12"}})
    assert run(["issue", "create", "--title", "Bug: x", "--body", "area: **office**", "--label", "bug"], http) == 0
    assert http.sent("POST")[0][3]["milestone"] == 7
    http = FakeHttp({("GET", f"{R}/labels"): LABELS,
                     ("GET", f"{R}/milestones"): [{"id": 8, "title": "v0.1.0"}],
                     ("POST", f"{R}/issues"): {"number": 13, "html_url": "http://g/i/13"}})
    assert run(["issue", "create", "--title", "Bug: y", "--body", "b", "--label", "bug"], http) == 0
    assert http.sent("POST")[0][3]["milestone"] == 8


def _copied_gh(tmp_path, rules: str | None):
    """gh as use-gh.sh leaves it: alone in a folder with its ghlib code, and only the rules file (if any) next to it."""
    shutil.copy(GH_PATH, tmp_path / "gh")
    shutil.copytree(GH_PATH.parent / "ghlib", tmp_path / "ghlib", ignore=shutil.ignore_patterns("__pycache__"))
    if rules is not None:
        (tmp_path / "milestone_rules.py").write_text(rules, encoding="utf-8")
    loader = importlib.machinery.SourceFileLoader("gitea_gh_copy", str(tmp_path / "gh"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("gitea_gh_copy", loader))
    sys.modules["gitea_gh_copy"] = mod
    try:
        loader.exec_module(mod)
    finally:
        del sys.modules["gitea_gh_copy"]
    return mod


def test_issue_create_sets_the_milestone_when_gh_is_copied_out_with_only_its_rules(tmp_path):
    # use-gh.sh copies gh out of the checkout and the role action checks out only scripts/gitea (#1594).
    rules = (GH_PATH.parent / "milestone_rules.py").read_text(encoding="utf-8")
    copy = _copied_gh(tmp_path, rules)
    http = FakeHttp({("GET", f"{R}/labels"): LABELS, ("GET", f"{R}/milestones"): [{"id": 8, "title": "v0.1.0"}],
                     ("POST", f"{R}/issues"): {"number": 1, "html_url": "http://g/i/1"}})
    assert copy.main(["issue", "create", "--title", "Bug: x", "--body", "b", "--label", "bug", "--repo", REPO],
                     http) == 0
    assert http.sent("POST")[0][3]["milestone"] == 8


def test_a_broken_or_missing_rules_file_still_creates_the_ticket(tmp_path):
    for rules in ("def default_milestone(:\n", "raise ValueError('odd')\n", None):
        folder = tmp_path / str(len(list(tmp_path.iterdir())))
        folder.mkdir()
        copy = _copied_gh(folder, rules)
        http = FakeHttp({("GET", f"{R}/labels"): LABELS, ("GET", f"{R}/milestones"): [{"id": 8, "title": "v0.1.0"}],
                         ("POST", f"{R}/issues"): {"number": 1, "html_url": "http://g/i/1"}})
        assert copy.main(["issue", "create", "--title", "t", "--label", "bug", "--repo", REPO], http) == 0
        assert "milestone" not in http.sent("POST")[0][3]


def test_issue_create_without_a_known_milestone_still_creates_the_ticket():
    http = FakeHttp({("GET", f"{R}/labels"): LABELS, ("GET", f"{R}/milestones"): [],
                     ("POST", f"{R}/issues"): {"number": 1, "html_url": "http://g/i/1"}})
    assert run(["issue", "create", "--title", "t", "--label", "bug"], http) == 0  # the milestone isn't open
    assert "milestone" not in http.sent("POST")[0][3]


def test_issue_create_with_an_unknown_label_creates_nothing(capsys):
    http = FakeHttp({("GET", f"{R}/labels"): LABELS, ("POST", f"{R}/issues"): {"number": 1}})
    assert run(["issue", "create", "--title", "t", "--label", "nope"], http) == 1
    assert http.sent("POST") == [] and "'nope' not found" in capsys.readouterr().err


def test_issue_edit_adds_and_removes_only_present_labels():
    item = issue(7, labels=[label("ready-to-merge", 1)])
    http = FakeHttp({("GET", f"{R}/issues/7"): item, ("GET", f"{R}/labels"): LABELS,
                     ("POST", f"{R}/issues/7/labels"): [], ("DELETE", f"{R}/issues/7/labels/1"): None})
    assert run(["issue", "edit", "7", "--add-label", "bug", "--remove-label", "ready-to-merge",
                "--remove-label", "changes-requested"], http) == 0
    assert http.sent("POST")[0][3] == {"labels": [3]}
    assert [c[1] for c in http.sent("DELETE")] == [f"{R}/issues/7/labels/1"]  # changes-requested wasn't on it


def test_issue_edit_body_and_unknown_remove_label(tmp_path, capsys):
    body = tmp_path / "b.md"
    body.write_text("new body", encoding="utf-8")
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7), ("GET", f"{R}/labels"): LABELS,
                     ("PATCH", f"{R}/issues/7"): issue(7)})
    assert run(["issue", "edit", "7", "--body-file", str(body)], http) == 0
    assert http.sent("PATCH")[0][3] == {"body": "new body"}
    assert run(["issue", "edit", "7", "--remove-label", "ghost"], http) == 1
    assert "'ghost' not found" in capsys.readouterr().err


def test_issue_comment_close_lock_pin(capsys):
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7),
                     ("POST", f"{R}/issues/7/comments"): {"html_url": "http://g/c/1"},
                     ("PATCH", f"{R}/issues/7"): issue(7), ("PUT", f"{R}/issues/7/lock"): None,
                     ("POST", f"{R}/issues/7/pin"): None})
    assert run(["issue", "comment", "7", "--body", "### engineering-manager\nhi"], http) == 0
    assert capsys.readouterr().out.strip() == "http://g/c/1"
    assert run(["issue", "close", "7", "--reason", "not planned", "--comment", "bye"], http) == 0
    assert http.sent("PATCH")[-1][3] == {"state": "closed"}
    assert http.sent("POST", f"{R}/issues/7/comments")[-1][3] == {"body": "bye"}
    assert "no close reason" in capsys.readouterr().err
    assert run(["issue", "lock", "7"], http) == 0 and http.sent("PUT")
    assert run(["issue", "pin", "7"], http) == 0 and http.sent("POST", f"{R}/issues/7/pin")


def test_issue_comment_needs_a_body():
    http = FakeHttp({("GET", f"{R}/issues/7"): issue(7)})
    assert run(["issue", "comment", "7"], http) == 2


# ---------------------------------------------------------------- pull requests


def test_pr_view_shapes_github_fields(capsys):
    http = FakeHttp({
        ("GET", f"{R}/pulls/5"): pr(5, labels=[label("ready-to-merge", 1)], comments=0),
        ("GET", f"{R}/pulls/5/commits"): [{"sha": SHA, "commit": {"message": "Fix it\n\nbody",
                                                                  "committer": {"date": "2026-10-28T09:00:00+11:00"},
                                                                  "author": {"date": "2026-10-28T09:00:00+11:00"}}}],
        ("GET", f"{R}/commits/{SHA}/status"): {"statuses": [{"context": "Approval gate", "status": "success",
                                                             "target_url": "u", "created_at": "2026-10-28T09:00:00Z"}]},
    })
    assert run(["pr", "view", "5", "--json", "number,headRefName,headRefOid,headRepositoryOwner,labels,isDraft,"
                "mergeable,mergeStateStatus,autoMergeRequest,commits,statusCheckRollup,state,comments"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["headRefName"] == "office/x" and out["headRefOid"] == SHA
    assert out["headRepositoryOwner"]["login"] == "arvex"
    assert out["mergeable"] == "MERGEABLE" and out["mergeStateStatus"] == "CLEAN" and out["autoMergeRequest"] is None
    assert out["commits"][0]["oid"] == SHA and out["commits"][0]["committedDate"] == "2026-10-27T22:00:00Z"
    assert out["commits"][0]["messageHeadline"] == "Fix it"
    assert out["statusCheckRollup"][0]["context"] == "Approval gate"
    assert out["statusCheckRollup"][0]["state"] == "SUCCESS"
    assert out["state"] == "OPEN" and out["comments"] == [] and out["isDraft"] is False


@pytest.mark.parametrize("fields, expect", [
    ({"mergeable": False}, ("CONFLICTING", "DIRTY")),
    ({"draft": True}, ("MERGEABLE", "DRAFT")),
    ({"state": "closed", "merged": True}, ("UNKNOWN", "UNKNOWN")),
])
def test_pr_merge_states(fields, expect, capsys):
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5, **fields)})
    assert run(["pr", "view", "5", "--json", "mergeable,mergeStateStatus,state"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["mergeable"], out["mergeStateStatus"]) == expect
    if fields.get("merged"):
        assert out["state"] == "MERGED"


def test_pr_view_not_found_and_issue_number_exit_1(capsys):
    assert run(["pr", "view", "8", "--json", "number"], FakeHttp()) == 1
    assert "Could not resolve to a PullRequest" in capsys.readouterr().err


def test_pr_view_by_branch(capsys):
    http = FakeHttp({("GET", f"{R}/pulls"): [pr(4, head={"ref": "other", "sha": SHA}), pr(5)]})
    assert run(["pr", "view", "office/x", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == {"number": 5}
    assert run(["pr", "view", "nobranch", "--json", "number"], http) == 1


def test_pr_list_filters_head_label_and_state(capsys):
    prs = [pr(3, head={"ref": "office/x", "sha": SHA, "repo": {"owner": user("arvex")}},
              labels=[label("ready-to-merge", 1)]),
           pr(2, head={"ref": "office/y", "sha": SHA, "repo": {"owner": user("arvex")}}),
           pr(1, state="closed", merged=True, merged_at="2026-10-28T00:00:00Z", merged_by=user("arvex-bot"),
              updated_at="2026-10-28T00:00:00Z")]
    http = FakeHttp({("GET", f"{R}/pulls"): lambda q, b: [p for p in prs if q["state"] in ("all", p["state"])]})
    assert run(["pr", "list", "--head", "office/x", "--state", "open", "--json", "number"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 3}]
    assert run(["pr", "list", "--label", "ready-to-merge", "--json", "number,labels"], http) == 0
    assert [p["number"] for p in json.loads(capsys.readouterr().out)] == [3]
    assert run(["pr", "list", "--state", "merged", "--search", "merged:>=2026-10-27", "--json", "number,mergedBy"],
               http) == 0
    assert json.loads(capsys.readouterr().out) == [{"number": 1, "mergedBy": {"login": "arvex-bot", "name": "",
                                                                              "is_bot": False}}]
    assert http.calls[-1][2]["state"] == "closed" and http.calls[-1][2]["sort"] == "recentupdate"


def test_pr_list_stops_reading_at_older_updates():
    pages = {"1": [pr(n, updated_at="2026-10-28T00:00:00Z") for n in range(50, 0, -1)],
             "2": [pr(0, updated_at="2026-01-01T00:00:00Z")], "3": [pr(99)]}
    http = FakeHttp({("GET", f"{R}/pulls"): lambda q, b: pages[q["page"]]})
    assert run(["pr", "list", "--state", "all", "--search", "updated:>=2026-10-01", "--limit", "100", "--json",
                "number"], http) == 0
    assert [c[2]["page"] for c in http.calls] == ["1", "2"]


def test_pr_create_defaults_base_and_requires_a_title(capsys):
    http = FakeHttp({(("GET", R)): {"default_branch": "main"},
                     ("POST", f"{R}/pulls"): {"number": 9, "html_url": "http://g/p/9"}})
    assert run(["pr", "create", "--head", "office/x", "--title", "T", "--body", "B"], http) == 0
    assert capsys.readouterr().out.strip() == "http://g/p/9"
    assert http.sent("POST")[0][3] == {"title": "T", "body": "B", "head": "office/x", "base": "main"}
    assert run(["pr", "create", "--head", "office/x"], http) == 2


def test_pr_comment_body_file_and_edit_labels(tmp_path, capsys):
    note = tmp_path / "verdict.md"
    note.write_text("### approver\nVERDICT: APPROVE", encoding="utf-8")
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5, labels=[label("changes-requested", 2)]),
                     ("POST", f"{R}/issues/5/comments"): {"html_url": "http://g/c"},
                     ("GET", f"{R}/labels"): LABELS, ("POST", f"{R}/issues/5/labels"): [],
                     ("DELETE", f"{R}/issues/5/labels/2"): None})
    assert run(["pr", "comment", "5", "--body-file", str(note)], http) == 0
    assert http.sent("POST", f"{R}/issues/5/comments")[0][3] == {"body": "### approver\nVERDICT: APPROVE"}
    assert run(["pr", "edit", "5", "--add-label", "ready-to-merge", "--remove-label", "changes-requested"], http) == 0
    assert http.sent("POST", f"{R}/issues/5/labels")[0][3] == {"labels": [1]}
    assert http.sent("DELETE")[0][1] == f"{R}/issues/5/labels/2"


def test_pr_edit_on_an_issue_number_fails_without_changes():
    http = FakeHttp({("GET", f"{R}/labels"): LABELS})
    assert run(["pr", "edit", "7", "--add-label", "bug"], http) == 1
    assert http.sent("POST") == []


def test_pr_merge_auto_squash_and_head_match():
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5), ("POST", f"{R}/pulls/5/merge"): None})
    assert run(["pr", "merge", "5", "--auto", "--squash", "--body", "Closes #4"], http) == 0
    assert http.sent("POST")[0][3] == {"Do": "squash", "delete_branch_after_merge": False,
                                       "merge_message_field": "Closes #4", "merge_when_checks_succeed": True}
    assert run(["pr", "merge", "5", "--squash", "--match-head-commit", SHA], http) == 0
    second = http.sent("POST")[1][3]
    assert second["head_commit_id"] == SHA and "merge_when_checks_succeed" not in second


def test_pr_merge_refusal_is_non_zero(capsys):
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5),
                     ("POST", f"{R}/pulls/5/merge"): gh.HttpError(405, "Please try again later")})
    assert run(["pr", "merge", "5", "--squash"], http) == 1
    assert "405" in capsys.readouterr().err
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5, merged=True, state="closed")})
    assert run(["pr", "merge", "5", "--squash"], http) == 1


def test_pr_close_comments_closes_and_deletes_the_branch():
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5), ("POST", f"{R}/issues/5/comments"): {},
                     ("PATCH", f"{R}/pulls/5"): {}, ("DELETE", f"{R}/branches/office%2Fx"): None})
    assert run(["pr", "close", "5", "--delete-branch", "--comment", "### tech-lead\nstale"], http) == 0
    assert [c[0] for c in http.calls[1:]] == ["POST", "PATCH", "DELETE"]
    assert http.sent("PATCH")[0][3] == {"state": "closed"}


def test_pr_close_keeps_going_when_the_branch_is_gone(capsys):
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5), ("PATCH", f"{R}/pulls/5"): {}})
    assert run(["pr", "close", "5", "--delete-branch"], http) == 0
    assert "could not delete" in capsys.readouterr().err


def test_pr_diff_raw_and_name_only(capsys):
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5),
                     ("GET", f"{R}/pulls/5.diff"): gh.Response(200, {"content-type": "text/plain"}, b"diff --git a/x"),
                     ("GET", f"{R}/pulls/5/files"): [{"filename": "a.py"}, {"filename": "b.md"}]})
    assert run(["pr", "diff", "5"], http) == 0
    assert capsys.readouterr().out == "diff --git a/x"
    assert run(["pr", "diff", "5", "--name-only"], http) == 0
    assert capsys.readouterr().out.split() == ["a.py", "b.md"]


@pytest.mark.parametrize("states, code", [(["success", "success"], 0), (["success", "pending"], 8),
                                          (["failure", "pending"], 1), (["error"], 1)])
def test_pr_checks_exit_codes(states, code, capsys):
    statuses = [{"context": f"CI / c{i}", "status": s, "target_url": "u"} for i, s in enumerate(states)]
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5), ("GET", f"{R}/commits/{SHA}/status"): {"statuses": statuses},
                     ("GET", f"{R}/actions/workflows/ci.yml/runs"): {"total_count": 0, "workflow_runs": []}})
    assert run(["pr", "checks", "5"], http) == code
    assert capsys.readouterr().out.count("\n") == len(states)


def test_pr_checks_without_checks_fails(capsys):
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5), ("GET", f"{R}/commits/{SHA}/status"): {"statuses": []}})
    assert run(["pr", "checks", "5"], http) == 1
    assert "no checks reported" in capsys.readouterr().err


# ---------------------------------------------------------------- labels


def test_label_create_new_force_and_existing():
    http = FakeHttp({("GET", f"{R}/labels"): LABELS, ("POST", f"{R}/labels"): {}, ("PATCH", f"{R}/labels/3"): {}})
    assert run(["label", "create", "office-ops", "--color", "5319e7", "--description", "COO"], http) == 0
    assert http.sent("POST")[0][3] == {"color": "#5319e7", "name": "office-ops", "description": "COO"}
    assert run(["label", "create", "bug", "--color", "d73a4a", "--force", "--description", "Broken"], http) == 0
    assert http.sent("PATCH")[0][3] == {"name": "bug", "color": "#d73a4a", "description": "Broken"}
    assert run(["label", "create", "bug", "--color", "d73a4a"], http) == 1


# ---------------------------------------------------------------- runs and workflows


def gitea_run(id_, status="completed", conclusion="success", path="ci.yml@refs/heads/main",
              created="2026-10-28T09:00:00+11:00"):
    return {"id": id_, "run_number": id_, "display_title": f"run {id_}", "path": path, "status": status,
            "conclusion": conclusion, "event": "push", "head_sha": SHA, "created_at": created,
            "updated_at": created, "html_url": f"http://g/runs/{id_}"}


WORKFLOWS = {"workflows": [{"id": "ci.yml", "name": "CI"}, {"id": "release.yml", "name": "Release"}]}


def test_run_list_shapes_and_filters(capsys):
    runs = [gitea_run(3, status="in_progress", conclusion=None), gitea_run(2, conclusion="failure"),
            gitea_run(1, created="2026-10-20T00:00:00Z")]
    http = FakeHttp({("GET", f"{R}/actions/runs"): {"total_count": 3, "workflow_runs": runs},
                     ("GET", f"{R}/actions/workflows"): WORKFLOWS})
    assert run(["run", "list", "--created", ">=2026-10-27T00:00:00Z", "--json",
                "databaseId,workflowName,status,conclusion,createdAt,headBranch"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == [{"databaseId": 3, "workflowName": "CI", "status": "in_progress", "conclusion": "",
                    "createdAt": "2026-10-27T22:00:00Z", "headBranch": "main"},
                   {"databaseId": 2, "workflowName": "CI", "status": "completed", "conclusion": "failure",
                    "createdAt": "2026-10-27T22:00:00Z", "headBranch": "main"}]
    assert run(["run", "list", "--status", "failure", "--json", "databaseId"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"databaseId": 2}]


def test_run_list_by_workflow_name_or_file():
    http = FakeHttp({("GET", f"{R}/actions/workflows"): WORKFLOWS,
                     ("GET", f"{R}/actions/workflows/release.yml/runs"): {"total_count": 0, "workflow_runs": []}})
    assert run(["run", "list", "--workflow", "Release", "--json", "databaseId"], http) == 0
    assert run(["run", "list", "--workflow", "release.yml", "--limit", "1", "--json", "databaseId"], http) == 0
    assert run(["run", "list", "--workflow", "Nope", "--json", "databaseId"], http) == 1


def test_run_view_jobs_and_steps(capsys):
    jobs = {"total_count": 1, "jobs": [{"id": 40, "name": "test (ubuntu-latest, 3.12)", "status": "completed",
                                        "conclusion": "success", "started_at": "1970-01-01T11:00:00+11:00",
                                        "steps": [{"name": "Product manager files ideas", "number": 1,
                                                   "status": "completed", "conclusion": "success"}]}]}
    http = FakeHttp({("GET", f"{R}/actions/runs/7"): gitea_run(7), ("GET", f"{R}/actions/runs/7/jobs"): jobs})
    assert run(["run", "view", "7", "--json", "jobs"], http) == 0
    job = json.loads(capsys.readouterr().out)["jobs"][0]
    assert job["databaseId"] == 40 and job["startedAt"] is None
    assert job["steps"] == [{"name": "Product manager files ideas", "number": 1, "status": "completed",
                             "conclusion": "success", "startedAt": None, "completedAt": None}]


def test_run_view_log_failed_and_not_found(capsys):
    jobs = {"jobs": [{"id": 40, "name": "ok", "status": "completed", "conclusion": "success"},
                     {"id": 41, "name": "bad", "status": "completed", "conclusion": "failure"}]}
    http = FakeHttp({("GET", f"{R}/actions/runs/7"): gitea_run(7), ("GET", f"{R}/actions/runs/7/jobs"): jobs,
                     ("GET", f"{R}/actions/jobs/41/logs"): gh.Response(200, {}, b"line one\nrate limit hit\n")})
    assert run(["run", "view", "7", "--log-failed"], http) == 0
    assert capsys.readouterr().out == "bad\tline one\nbad\trate limit hit\n"
    assert run(["run", "view", "8", "--json", "jobs"], http) == 1


def test_run_rerun_failed_and_all():
    http = FakeHttp({("GET", f"{R}/actions/runs/7"): gitea_run(7),
                     ("POST", f"{R}/actions/runs/7/rerun-failed-jobs"): None,
                     ("POST", f"{R}/actions/runs/7/rerun"): None})
    assert run(["run", "rerun", "7", "--failed"], http) == 0
    assert run(["run", "rerun", "7"], http) == 0
    assert [c[1] for c in http.sent("POST")] == [f"{R}/actions/runs/7/rerun-failed-jobs", f"{R}/actions/runs/7/rerun"]


def test_workflow_run_dispatches_with_inputs_and_default_ref(capsys):
    http = FakeHttp({("GET", R): {"default_branch": "main"},
                     ("POST", f"{R}/actions/workflows/office-review-pr.yml/dispatches"): None,
                     ("POST", f"{R}/actions/workflows/ci.yml/dispatches"): None})
    assert run(["workflow", "run", "office-review-pr.yml", "-f", "pr_number=12"], http) == 0
    assert http.sent("POST")[0][3] == {"ref": "main", "inputs": {"pr_number": "12"}}
    assert run(["workflow", "run", "ci.yml", "--ref", "office/x"], http) == 0
    assert http.sent("POST")[1][3] == {"ref": "office/x", "inputs": {}}


def test_workflow_run_failure_is_non_zero():
    http = FakeHttp({("GET", R): {"default_branch": "main"}})
    assert run(["workflow", "run", "missing.yml"], http) == 1


# ---------------------------------------------------------------- releases


def test_release_view_edit_create(tmp_path, capsys):
    notes = tmp_path / "notes.md"
    notes.write_text("## 0.0.12", encoding="utf-8")
    rel = {"id": 3, "tag_name": "v0.0.11", "name": "ARVEX v0.0.11", "body": "old", "html_url": "http://g/r/3",
           "published_at": "2026-10-28T09:39:30+11:00"}
    http = FakeHttp({("GET", f"{R}/releases/tags/v0.0.11"): rel, ("PATCH", f"{R}/releases/3"): rel,
                     ("POST", f"{R}/releases"): {"html_url": "http://g/r/4"}, ("GET", f"{R}/releases"): [rel]})
    assert run(["release", "view", "v0.0.11", "--json", "body,publishedAt"], http) == 0
    assert json.loads(capsys.readouterr().out) == {"body": "old", "publishedAt": "2026-10-27T22:39:30Z"}
    assert run(["release", "edit", "v0.0.11", "--notes-file", str(notes)], http) == 0
    assert http.sent("PATCH")[0][3] == {"body": "## 0.0.12"}
    assert run(["release", "create", "v0.0.12", "--target", SHA, "--title", "ARVEX v0.0.12", "--notes-file",
                str(notes), "--latest"], http) == 0
    assert http.sent("POST")[0][3] == {"tag_name": "v0.0.12", "name": "ARVEX v0.0.12", "body": "## 0.0.12",
                                       "draft": False, "prerelease": False, "target_commitish": SHA}
    assert capsys.readouterr().out.splitlines()[-1] == "http://g/r/4"
    assert run(["release", "list", "--exclude-drafts", "--limit", "1", "--json", "tagName,publishedAt"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"tagName": "v0.0.11", "publishedAt": "2026-10-27T22:39:30Z"}]


def test_release_view_missing_exits_1(capsys):
    assert run(["release", "view", "v9", "--json", "body"], FakeHttp()) == 1
    assert "release not found" in capsys.readouterr().err


# ---------------------------------------------------------------- gh api


def api(argv, http):
    return gh.main(["api", *argv], http)


def test_api_maps_query_names_and_prints_github_names(capsys):
    statuses = {"state": "success", "statuses": [{"context": "Approval gate", "status": "success",
                                                  "created_at": "2026-10-28T09:00:00+11:00"}]}
    http = FakeHttp({("GET", f"{R}/commits/{SHA}/status"): statuses,
                     ("GET", f"{R}/issues"): [issue(3, is_locked=True)]})
    assert api([f"{R}/commits/{SHA}/status?per_page=100"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["statuses"][0]["state"] == "success" and out["statuses"][0]["created_at"] == "2026-10-27T22:00:00Z"
    assert http.calls[0][2] == {"limit": "100"}
    assert api([f"{R}/issues?labels=idea&state=open&creator=github-actions%5Bbot%5D&per_page=100"], http) == 0
    assert json.loads(capsys.readouterr().out)[0]["locked"] is True
    assert http.calls[1][2] == {"labels": "idea", "state": "open", "created_by": "github-actions[bot]", "limit": "100"}


def test_api_fields_make_a_post_body_or_a_query():
    http = FakeHttp({("POST", f"{R}/statuses/{SHA}"): {}, ("PATCH", f"{R}/issues/comments/9"): {},
                     ("GET", f"{R}/issues"): [], ("PUT", f"{R}/issues/4/lock"): None})
    assert api([f"{R}/statuses/{SHA}", "-f", "state=success", "-f", "context=Approval gate",
                "-f", "description=ok", "-f", "target_url=http://x/pull/1"], http) == 0
    assert http.calls[-1][3] == {"state": "success", "context": "Approval gate", "description": "ok",
                                 "target_url": "http://x/pull/1"}
    assert api(["-X", "PATCH", f"{R}/issues/comments/9", "-f", "body=new", "--silent"], http) == 0
    assert http.calls[-1][:2] == ("PATCH", f"{R}/issues/comments/9") and http.calls[-1][3] == {"body": "new"}
    assert api(["-X", "GET", f"{R}/issues", "-F", "per_page=5", "-f", "state=closed"], http) == 0
    assert http.calls[-1][2] == {"limit": "5", "state": "closed"}
    assert api(["-X", "PUT", f"{R}/issues/4/lock", "--silent"], http) == 0
    assert http.calls[-1][3] == {}


def test_api_typed_fields():
    assert gh.key_values(["a=1"], ["n=3", "t=true", "z=null", "s=x"]) == {"a": "1", "n": 3, "t": True, "z": None,
                                                                         "s": "x"}
    with pytest.raises(gh.GhError):
        gh.key_values(["novalue"], None)


def test_api_paginate_follows_link_and_slurps(capsys):
    def answer(q, body):
        if q.get("page") == "2":
            return gh.Response(200, {}, json.dumps([{"id": 2}]).encode())
        return gh.Response(200, {"link": '<https://public.host/api/v1/repos/arvex/ARVEX/issues/5/comments?page=2>; '
                                          'rel="next"'}, json.dumps([{"id": 1}]).encode())

    http = FakeHttp({("GET", f"{R}/issues/5/comments"): answer})
    assert api([f"{R}/issues/5/comments", "--paginate"], http) == 0
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [[{"id": 1}], [{"id": 2}]]
    assert api(["--paginate", "--slurp", f"{R}/issues/5/comments"], http) == 0
    assert json.loads(capsys.readouterr().out) == [[{"id": 1}], [{"id": 2}]]
    assert api([f"{R}/issues/5/comments"], http) == 0  # no --paginate: the first page only
    assert json.loads(capsys.readouterr().out) == [{"id": 1}]


def test_api_slurp_with_jq_is_refused():
    assert api([f"{R}/issues", "--paginate", "--slurp", "-q", ".[]"], FakeHttp()) == 2


def test_api_check_runs_come_from_actions_jobs(capsys):
    http = FakeHttp({
        ("GET", f"{R}/actions/runs"): {"total_count": 1, "workflow_runs": [gitea_run(7)]},
        ("GET", f"{R}/actions/runs/7/jobs"): {"total_count": 2, "jobs": [
            {"id": 41, "name": "test (windows-latest, 3.12)", "status": "in_progress", "conclusion": None},
            {"id": 40, "name": "test (ubuntu-latest, 3.12)", "status": "completed", "conclusion": "failure"}]},
    })
    assert api([f"{R}/commits/{SHA}/check-runs?per_page=100"], http) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["total_count"] == 2
    assert [(c["id"], c["name"], c["status"], c["conclusion"], c["app"]["slug"]) for c in out["check_runs"]] == [
        (40, "test (ubuntu-latest, 3.12)", "completed", "failure", "github-actions"),
        (41, "test (windows-latest, 3.12)", "in_progress", None, "github-actions")]
    assert http.calls[0][2]["head_sha"] == SHA


def dispatched_pr(jobs, statuses=(), runs=None):
    """A PR whose CI was started with `workflow run`: Gitea writes no commit status for such a run (#1246)."""
    pr = {"number": 8, "head": {"sha": SHA, "ref": "feature/x"}, "html_url": "u"}
    return pr, FakeHttp({
        ("GET", f"{R}/pulls/8"): pr,
        ("GET", f"{R}/commits/{SHA}/status"): {"statuses": list(statuses)},
        ("GET", f"{R}/actions/workflows/ci.yml/runs"): {
            "total_count": 1, "workflow_runs": [{"id": 7, "conclusion": "success"}] if runs is None else runs},
        ("GET", f"{R}/actions/runs/7/jobs"): {"total_count": len(jobs), "jobs": jobs},
    })


def test_pr_checks_show_ci_that_was_started_by_a_dispatch(capsys):
    jobs = [{"id": 1, "name": "test (ubuntu-latest, 3.12)", "status": "completed", "conclusion": "success"}]
    _, http = dispatched_pr(jobs)
    assert run(["pr", "checks", "8"], http) == 0
    assert capsys.readouterr().out.startswith("CI / test (ubuntu-latest, 3.12) (workflow_dispatch)\tpass\t")
    query = http.sent("GET", f"{R}/actions/workflows/ci.yml/runs")[0][2]
    assert query["head_sha"] == SHA and query["event"] == "workflow_dispatch"


@pytest.mark.parametrize(("job", "code", "bucket"), [
    ({"status": "completed", "conclusion": "failure"}, 1, "fail"),
    ({"status": "in_progress", "conclusion": None}, 8, "pending")])
def test_pr_checks_show_a_dispatched_run_red_or_pending(capsys, job, code, bucket):
    _, http = dispatched_pr([{"id": 1, "name": "test (a)", **job}])
    assert run(["pr", "checks", "8"], http) == code
    assert f"\t{bucket}\t" in capsys.readouterr().out


def test_a_cancelled_dispatch_is_no_check_and_only_the_newest_counts(capsys):
    _, http = dispatched_pr([], runs=[{"id": 7, "conclusion": "cancelled"}])
    assert run(["pr", "checks", "8"], http) == 1
    assert "no checks reported" in capsys.readouterr().err
    jobs = [{"id": 1, "name": "test (a)", "status": "completed", "conclusion": "success"}]
    _, http = dispatched_pr(jobs, runs=[{"id": 3, "conclusion": "failure"}, {"id": 7, "conclusion": "success"}])
    assert run(["pr", "checks", "8"], http) == 0


def test_a_ci_status_with_no_dispatched_run_decides_alone(capsys):
    status = {"context": "CI / test (a) (pull_request)", "status": "success"}
    _, http = dispatched_pr([], statuses=[status], runs=[])
    assert run(["pr", "checks", "8"], http) == 0
    assert capsys.readouterr().out.startswith("CI / test (a) (pull_request)\tpass\t")


@pytest.mark.parametrize(("ci", "code", "bucket"), [("success", 8, "pending"), ("failure", 1, "fail")])
def test_a_failed_runs_read_never_lets_an_older_ci_pass_decide(capsys, ci, code, bucket):
    statuses = [{"context": "Approval gate / gate", "status": "success"},
                {"context": "CI / test (a) (pull_request)", "status": ci}]
    _, http = dispatched_pr([], statuses=statuses)
    del http.routes[("GET", f"{R}/actions/workflows/ci.yml/runs")]
    assert run(["pr", "checks", "8"], http) == code
    captured = capsys.readouterr()
    assert "could not read the CI runs" in captured.err
    assert captured.out.splitlines()[0].startswith("Approval gate / gate\tpass\t")
    assert captured.out.splitlines()[1].startswith(f"CI / test (a) (pull_request)\t{bucket}\t")


def test_a_failed_jobs_read_keeps_the_rollup_json_off_green(capsys):
    _, http = dispatched_pr([], statuses=[ci_status("success", "2026-11-10T09:00:00Z")])
    del http.routes[("GET", f"{R}/actions/runs/7/jobs")]
    assert run(["pr", "view", "8", "--json", "statusCheckRollup"], http) == 0
    rollup = json.loads(capsys.readouterr().out)["statusCheckRollup"]
    assert [(c["context"], c["state"]) for c in rollup] == [("CI / test (a) (pull_request)", "PENDING")]


# A head commit with no CI row has no CI result yet: never a pass, so it can't auto-merge (#1246).
GATE_PASS = {"context": "Approval gate / gate", "status": "success", "created_at": "2026-11-10T09:00:00Z"}


@pytest.mark.parametrize("runs", [[], [{"id": 7, "conclusion": "cancelled"}]], ids=["no-run", "cancelled-only"])
def test_no_ci_row_beside_other_checks_is_pending_not_pass(capsys, runs):
    jobs = [{"id": 1, "name": "test (a)", "status": "completed", "conclusion": "cancelled"}]
    _, http = dispatched_pr(jobs, statuses=[GATE_PASS], runs=runs)
    assert run(["pr", "checks", "8"], http) == 8
    assert capsys.readouterr().out == "Approval gate / gate\tpass\t0\t\n"


def ci_status(state, at):
    return {"context": "CI / test (a) (pull_request)", "status": state, "created_at": at, "updated_at": at}


def dispatch_run(conclusion, at, id_=7):
    return {"id": id_, "status": "completed", "conclusion": conclusion, "started_at": at}


def dispatch_job(conclusion):
    return [{"id": 1, "name": "test (a)", "status": "completed", "conclusion": conclusion}]


@pytest.mark.parametrize(("older", "newer", "code", "context"), [
    ("success", "failure", 1, "(workflow_dispatch)"),
    ("failure", "success", 0, "(workflow_dispatch)")], ids=["pass-then-dispatched-fail", "fail-then-dispatched-pass"])
def test_a_newer_dispatched_run_replaces_an_older_ci_status(capsys, older, newer, code, context):
    _, http = dispatched_pr(dispatch_job(newer), statuses=[GATE_PASS, ci_status(older, "2026-11-10T09:00:00+11:00")],
                            runs=[dispatch_run(newer, "2026-11-10T00:00:00Z")])
    assert run(["pr", "checks", "8"], http) == code
    lines = capsys.readouterr().out.splitlines()
    assert [line.split("\t")[0] for line in lines] == ["Approval gate / gate", f"CI / test (a) {context}"]


def test_a_newer_ci_status_beats_an_older_dispatched_run(capsys):
    _, http = dispatched_pr(dispatch_job("failure"), statuses=[ci_status("success", "2026-11-10T10:00:00Z")],
                            runs=[dispatch_run("failure", "2026-11-10T09:00:00Z")])
    assert run(["pr", "checks", "8"], http) == 0
    assert capsys.readouterr().out.startswith("CI / test (a) (pull_request)\tpass\t")


def test_the_rollup_json_shows_a_dispatched_failure_after_an_older_pass(capsys):
    _, http = dispatched_pr(dispatch_job("failure"), statuses=[ci_status("success", "2026-11-10T09:00:00Z")],
                            runs=[dispatch_run("failure", "2026-11-10T10:00:00Z")])
    assert run(["pr", "view", "8", "--json", "statusCheckRollup"], http) == 0
    rollup = json.loads(capsys.readouterr().out)["statusCheckRollup"]
    assert [(c["context"], c["state"]) for c in rollup] == [("CI / test (a) (workflow_dispatch)", "FAILURE")]


@pytest.mark.parametrize(("finished", "code"), [("success", 0), ("failure", 1)])
def test_a_newer_cancelled_dispatch_leaves_the_finished_one_to_decide(capsys, finished, code):
    runs = [dispatch_run(finished, "2026-11-10T09:00:00Z"), dispatch_run("cancelled", "2026-11-10T10:00:00Z", 9)]
    _, http = dispatched_pr(dispatch_job(finished), statuses=[GATE_PASS], runs=runs)
    http.routes[("GET", f"{R}/actions/runs/9/jobs")] = {"total_count": 1, "jobs": dispatch_job("cancelled")}
    assert run(["pr", "checks", "8"], http) == code
    assert "CI / test (a) (workflow_dispatch)\t" in capsys.readouterr().out
    assert http.sent("GET", f"{R}/actions/runs/9/jobs") == []


def test_a_dispatched_run_that_fails_after_an_overlapping_pass_is_newer(capsys):
    # The dispatched run started at 10:00, before the pull_request run passed at 10:10, but it failed later, at 10:20.
    jobs = [{"id": 1, "name": "test (a)", "status": "completed", "conclusion": "failure",
             "started_at": "2026-11-10T10:01:00Z", "completed_at": "2026-11-10T10:20:00Z"}]
    _, http = dispatched_pr(jobs, statuses=[ci_status("success", "2026-11-10T10:10:00Z")],
                            runs=[dispatch_run("failure", "2026-11-10T10:00:00Z")])
    assert run(["pr", "checks", "8"], http) == 1
    assert capsys.readouterr().out.startswith("CI / test (a) (workflow_dispatch)\tfail\t")


@pytest.mark.parametrize(("job_at", "status_at", "code"), [
    ("2026-11-10T10:00:00Z", "2026-11-10T09:00:00Z", 1),
    ("2026-11-10T08:00:00Z", "2026-11-10T09:00:00Z", 0),
    (None, "2026-11-10T09:00:00Z", 0),
    (None, None, 1)], ids=["job-time-newer", "job-time-older", "no-run-time-status-has-one", "no-time-at-all"])
def test_a_dispatched_run_without_its_own_time_falls_back(capsys, job_at, status_at, code):
    jobs = [{"id": 1, "name": "test (a)", "status": "completed", "conclusion": "failure", "started_at": job_at}]
    status = {"context": "CI / test (a) (pull_request)", "status": "success", "created_at": status_at}
    _, http = dispatched_pr(jobs, statuses=[status], runs=[{"id": 7, "status": "completed", "conclusion": "failure"}])
    assert run(["pr", "checks", "8"], http) == code


def test_api_issue_events_from_the_timeline(capsys):
    timeline = [{"id": 1, "type": "label", "body": "1", "label": {"name": "office-queue"}, "user": user("dilshan")},
                {"id": 2, "type": "label", "body": "", "label": {"name": "office-queue"}, "user": user()},
                {"id": 3, "type": "change_title", "old_title": "a", "new_title": "b", "user": user()},
                {"id": 4, "type": "comment", "user": user()}]
    http = FakeHttp({("GET", f"{R}/issues/4/timeline"): timeline})
    assert api(["--paginate", f"{R}/issues/4/events"], http) == 0
    events = json.loads(capsys.readouterr().out)
    assert [(e["event"], (e.get("label") or {}).get("name"), e["actor"]["login"]) for e in events] == [
        ("labeled", "office-queue", "dilshan"), ("unlabeled", "office-queue", "arvex-bot"),
        ("renamed", None, "arvex-bot"), ("comment", None, "arvex-bot")]
    assert api([f"{R}/issues/4/timeline"], http) == 0
    assert json.loads(capsys.readouterr().out)[2]["rename"] == {"from": "a", "to": "b"}


def test_api_branch_rules_from_protections(capsys):
    rules = [{"rule_name": "main", "enable_status_check": True, "status_check_contexts": ["Approval gate"]},
             {"rule_name": "release/*", "enable_status_check": True, "status_check_contexts": ["CI"]}]
    http = FakeHttp({("GET", f"{R}/branch_protections"): rules})
    assert api([f"{R}/rules/branches/main"], http) == 0
    assert json.loads(capsys.readouterr().out) == [{"type": "required_status_checks", "parameters": {
        "required_status_checks": [{"context": "Approval gate"}]}}]
    assert api([f"{R}/rules/branches/other"], http) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_api_branch_rules_neutral_when_protections_cannot_be_read(capsys):
    http = FakeHttp({("GET", f"{R}/branch_protections"): gh.HttpError(403, "Forbidden")})
    assert api([f"{R}/rules/branches/main"], http) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == [] and "no rules" in out.err


def test_api_endpoints_without_a_gitea_equivalent(capsys):
    http = FakeHttp()
    assert api([f"{R}/deployments?environment=github-pages&per_page=1"], http) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == [] and "no Gitea equivalent" in out.err
    assert api([f"{R}/code-scanning/alerts?state=open"], http) == 0
    assert json.loads(capsys.readouterr().out) == []
    # GitHub answers 404 when Pages is off, and the dashboard workflow reads that as "off".
    assert api([f"{R}/pages"], http) == 1
    assert "404" in capsys.readouterr().err
    assert http.calls == []


def test_api_graphql_answers_no_data(capsys):
    assert api(["graphql", "-F", "n=4", "-f", "query=query { x }"], FakeHttp()) == 0
    assert json.loads(capsys.readouterr().out)["data"] is None


def test_api_single_commit_compare_and_logs(capsys):
    http = FakeHttp({("GET", f"{R}/git/commits/main"): {"sha": SHA},
                     ("GET", f"{R}/compare/v1...HEAD"): {"commits": [{"files": [{"filename": "a.py"}]},
                                                                     {"files": [{"filename": "a.py"},
                                                                                {"filename": "b.md"}]}]},
                     ("GET", f"{R}/actions/jobs/40/logs"): gh.Response(200, {"content-type": "text/plain"},
                                                                        b"2026-10-28T00:00:00Z boom\n")})
    assert api([f"{R}/commits/main"], http) == 0
    assert json.loads(capsys.readouterr().out)["sha"] == SHA
    assert api([f"{R}/compare/v1...HEAD"], http) == 0
    assert [f["filename"] for f in json.loads(capsys.readouterr().out)["files"]] == ["a.py", "b.md"]
    assert api([f"{R}/actions/jobs/40/logs"], http) == 0
    assert capsys.readouterr().out == "2026-10-28T00:00:00Z boom\n"


def test_api_placeholders_use_the_repo(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    http = FakeHttp({("GET", R): {"default_branch": "main"}})
    assert api(["repos/{owner}/{repo}"], http) == 0
    assert json.loads(capsys.readouterr().out)["default_branch"] == "main"


def test_api_error_is_non_zero(capsys):
    assert api([f"{R}/pulls/999"], FakeHttp()) == 1
    assert "HTTP 404" in capsys.readouterr().err


# ---------------------------------------------------------------- jq


def test_jq_missing_is_a_clear_error(monkeypatch, capsys):
    monkeypatch.setattr(gh.shutil, "which", lambda name: None)
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5)})
    assert run(["pr", "view", "5", "--json", "headRefOid", "-q", ".headRefOid"], http) == 1
    assert "needs jq on PATH" in capsys.readouterr().err


def test_jq_gets_raw_output_flag_and_one_document_per_page(monkeypatch, capsys):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "out\n", ""

    def fake_run(cmd, input, **kw):
        seen["cmd"], seen["input"] = cmd, input
        return Done()

    monkeypatch.setattr(gh.shutil, "which", lambda name: "/usr/bin/jq")
    monkeypatch.setattr(gh.subprocess, "run", fake_run)
    http = FakeHttp({("GET", f"{R}/issues/5/comments"): [{"id": 1}]})
    assert api([f"{R}/issues/5/comments", "-q", ".[].id"], http) == 0
    assert seen["cmd"] == ["/usr/bin/jq", "-r", ".[].id"] and json.loads(seen["input"]) == [{"id": 1}]
    assert capsys.readouterr().out == "out\n"


def test_jq_error_is_non_zero(monkeypatch, capsys):
    class Done:
        returncode, stdout, stderr = 5, "", "jq: error: syntax"

    monkeypatch.setattr(gh.shutil, "which", lambda name: "/usr/bin/jq")
    monkeypatch.setattr(gh.subprocess, "run", lambda *a, **k: Done())
    http = FakeHttp({("GET", f"{R}/pulls/5"): pr(5)})
    assert run(["pr", "view", "5", "--json", "number", "-q", ".[[["], http) == 5
    assert "syntax" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq on PATH (the Linux runner has it)")
def test_real_jq_filters_like_the_workflows(capsys):
    http = FakeHttp({("GET", f"{R}/issues"): [issue(2, labels=[label("bug", 3)]), issue(1)]})
    assert run(["issue", "list", "--json", "number,labels", "-q", '.[] | "#\\(.number) [\\([.labels[].name] | '
                'join(", "))]"'], http) == 0
    assert capsys.readouterr().out == "#2 [bug]\n#1 []\n"
    assert run(["issue", "list", "--label", "office-paused", "--limit", "1", "--json", "number", "-q", "length"],
               FakeHttp({("GET", f"{R}/issues"): [], ("GET", f"{R}/labels"): LABELS})) == 0
    assert capsys.readouterr().out == "0\n"
