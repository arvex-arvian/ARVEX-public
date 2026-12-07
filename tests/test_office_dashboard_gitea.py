import json
import sqlite3
import urllib.error
from contextlib import closing
from datetime import datetime, timezone

import scripts.hq_jobs as jobs
import scripts.office_dashboard as dash


def gitea(monkeypatch, pages):
    """Answer gitea_get from `pages` (a list of pages) and record the paths asked for."""
    asked = []

    def fake(path):
        asked.append(path)
        return pages.pop(0) if pages else []

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000")
    monkeypatch.setenv("GITEA_WEB", "https://pc.example.ts.net")
    monkeypatch.setattr(dash, "gitea_get", fake)
    return asked


def issue(n, title="Fix it", **extra):
    return {"number": n, "title": title, "pull_request": None,
            "html_url": f"http://127.0.0.1:3000/arvex/ARVEX/issues/{n}", **extra}


def test_gitea_pages_use_its_page_size_and_keep_going_past_copied_history(monkeypatch):
    full_of_history = [issue(i, f"[GitHub #{i}] old") for i in range(49)] + [issue(99)]
    asked = gitea(monkeypatch, [full_of_history, [issue(100)]])
    got = dash.gh_pages("repos/arvex/ARVEX/issues?state=closed")
    assert [i["number"] for i in got] == [99, 100]  # the copied GitHub history is left out
    assert "per_page=50&page=1" in asked[0] and len(asked) == 2  # a full page means read on


def test_gitea_items_look_like_github(monkeypatch):
    gitea(monkeypatch, [[issue(7)]])
    item = dash.gh_pages("repos/arvex/ARVEX/issues?state=open")[0]
    assert "pull_request" not in item  # a plain issue, as GitHub sends it
    assert item["html_url"] == "https://pc.example.ts.net/arvex/ARVEX/issues/7"  # opens on the phone


def test_gitea_runs_get_their_workflow_name(monkeypatch):
    run = {"id": 1, "path": "ci.yml@refs/heads/main", "head_sha": "abc", "status": "completed"}
    gitea(monkeypatch, [{"workflow_runs": [run]}])
    got = dash.gh_pages("repos/arvex/ARVEX/actions/runs?status=failure", "workflow_runs")
    assert got[0]["name"] == "CI"


def test_gitea_get_renames_githubs_list_parameters(monkeypatch):
    seen = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"[]"

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "t")
    monkeypatch.setattr(dash.urllib.request, "urlopen", lambda req, timeout: seen.append(req) or Answer())
    dash.gitea_get("repos/a/b/pulls?state=closed&sort=updated&direction=desc&per_page=50&page=1")
    assert seen[0].full_url == "http://127.0.0.1:3000/api/v1/repos/a/b/pulls?state=closed&sort=recentupdate&limit=50&page=1"
    assert seen[0].get_header("Authorization") == "token t"


def test_runner_counts_read_gitea_read_only(tmp_path):
    path = tmp_path / "gitea.db"
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE action_runner (name TEXT, last_online INTEGER, deleted INTEGER)")
        db.executemany("INSERT INTO action_runner VALUES (?, ?, ?)", [("PRIVATE", now.timestamp() - 10, None),
                                                                      ("OLD", now.timestamp() - 9999, None),
                                                                      ("GONE", now.timestamp(), 5)])
        db.commit()
    assert dash.runner_counts(str(path), now) == {"online": 1, "total": 2, "names": ["PRIVATE"]}
    assert dash.runner_counts(str(tmp_path / "missing.db"), now) is None


def test_cost_comes_from_the_role_jobs_logs(monkeypatch, tmp_path):
    jobs = [{"id": 7, "name": "approver", "run_id": 3, "completed_at": "2026-11-05T01:00:00Z"},
            {"id": 8, "name": "gate", "run_id": 3, "completed_at": "2026-11-05T01:00:00Z"},
            {"id": 9, "name": "recheck (map[number:1])", "run_id": 4, "completed_at": "2026-11-05T01:00:00Z"},
            {"id": 10, "name": "fix", "run_id": 5, "completed_at": None}]
    logs = {7: 'echo "Estimated cost of this $ROLE run: \\$$cost"\nEstimated cost of this approver run: $0.4421\n',
            9: "no Claude here"}
    read = []
    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 4, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", lambda repo, n: read.append(n) or logs[n])
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    cache = tmp_path / "cost.json"

    records = dash.log_costs("o/r", str(cache), now, set())
    assert [r["name"].rsplit("-", 1)[0] for r in records] == ["office-cost-44c-3-1-approver"]
    assert dash._COST.match(records[0]["name"])  # the same shape the sums read
    assert sorted(read) == [7, 9]

    read.clear()
    assert len(dash.log_costs("o/r", str(cache), now, set())) == 1
    assert read == []  # a log is read once
    assert dash.log_costs("o/r", str(cache), now, {"3"}) == []  # the artifact already counts that run


def test_a_slow_job_list_page_stops_the_cost_scan_without_losing_the_refresh(monkeypatch, tmp_path):
    def get(path):
        if "page=" in path:
            raise TimeoutError("timed out")
        return {"total_count": 4}

    monkeypatch.setattr(dash, "gitea_get", get)
    monkeypatch.setattr(dash, "WARNINGS", [])
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    assert dash.log_costs("o/r", str(tmp_path / "cost.json"), now, set()) == []
    assert "Cost scan stopped early" in dash.WARNINGS[0]


def test_a_slow_job_count_skips_the_cost_scan_without_losing_the_refresh(monkeypatch, tmp_path):
    def get(path):
        raise TimeoutError("timed out")

    monkeypatch.setattr(dash, "gitea_get", get)
    monkeypatch.setattr(dash, "WARNINGS", [])
    cache = tmp_path / "cost.json"
    assert dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set()) == []
    assert "Cost scan skipped" in dash.WARNINGS[0]
    assert json.loads(cache.read_text(encoding="utf-8"))["scanned"] == ""  # the next refresh scans it all


def test_a_cut_off_later_page_keeps_the_jobs_already_read_but_not_the_scan_time(monkeypatch, tmp_path):
    jobs = [{"id": 70, "name": "approver", "run_id": 3, "completed_at": "2026-11-05T01:00:00Z"}]

    def get(path):
        if "page=1" in path:
            raise json.JSONDecodeError("cut off", "{", 1)
        return {"total_count": 60, "jobs": jobs}

    monkeypatch.setattr(dash, "gitea_get", get)
    monkeypatch.setattr(dash, "gitea_job_log", lambda repo, n: "Estimated cost of this approver run: $0.10\n")
    monkeypatch.setattr(dash, "WARNINGS", [])
    cache = tmp_path / "cost.json"
    records = dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set())
    assert [r["name"].rsplit("-", 1)[0] for r in records] == ["office-cost-10c-3-1-approver"]
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert list(saved["jobs"]) == ["70"] and saved["scanned"] == ""  # page 1 is read again next time
    assert "page 1 not read (JSONDecodeError)" in dash.WARNINGS[0]


def test_a_server_error_leaves_the_job_to_read_again_but_a_gone_log_is_kept(monkeypatch, tmp_path):
    jobs = [{"id": 7, "name": "approver", "run_id": 3, "completed_at": "2026-11-05T01:00:00Z"},
            {"id": 9, "name": "fix", "run_id": 4, "completed_at": "2026-11-05T01:00:00Z"}]

    def log(repo, n):
        raise urllib.error.HTTPError("u", 500 if n == 7 else 404, "x", None, None)

    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 2, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", log)
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set())
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert list(saved["jobs"]) == ["9"] and saved["scanned"]  # one bad log must not keep the long walk going


def test_a_slow_log_is_not_cached_and_the_scan_time_is_saved(monkeypatch, tmp_path):
    jobs = [{"id": 7, "name": "approver", "run_id": 3, "completed_at": "2026-11-05T01:00:00Z"}]

    def log(repo, n):
        raise TimeoutError("timed out")

    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 1, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", log)
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set())
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["jobs"] == {} and saved["scanned"]


def test_reading_stops_after_a_run_of_failed_logs(monkeypatch, tmp_path):
    jobs = [{"id": n, "name": "approver", "run_id": n, "completed_at": "2026-11-05T01:00:00Z"} for n in range(1, 21)]
    read = []

    def log(repo, n):
        read.append(n)
        raise TimeoutError("timed out")

    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 20, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", log)
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set())
    assert len(read) == dash.LOG_FAILS
    assert json.loads(cache.read_text(encoding="utf-8"))["scanned"]


# -- #1441: stage timings, the cost scan's time budget, and counts from Gitea's database


class Clock:
    """A fake monotonic clock that the test moves by hand."""

    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_the_stage_timer_names_each_stage_and_the_total():
    clock = Clock()
    stages = dash.Stages(clock)
    with stages.stage("open lists"):
        clock.t += 12.34
    with stages.stage("cost logs"):
        clock.t += 120
    clock.t += 1
    assert stages.line() == "Timings: open lists 12.3s, cost logs 120.0s, total 133.3s"


def test_a_stage_that_fails_is_still_timed():
    clock = Clock()
    stages = dash.Stages(clock)
    try:
        with stages.stage("runs"):
            clock.t += 61
            raise TimeoutError("timed out")
    except TimeoutError:
        pass
    assert stages.line() == "Timings: runs 61.0s, total 61.0s"


def test_the_timing_line_is_printed_when_the_refresh_fails(monkeypatch, capsys):
    def broken(args, stages):
        with stages.stage("open lists"):
            raise TimeoutError("timed out")

    monkeypatch.setattr(dash, "refresh", broken)
    monkeypatch.setattr(dash.sys, "argv", ["office_dashboard.py"])
    try:
        dash.main()
    except TimeoutError:
        pass
    assert capsys.readouterr().out.startswith("Timings: open lists ")


def approver_jobs(ids):
    return [{"id": n, "name": "approver", "run_id": n, "completed_at": "2026-11-05T01:00:00Z"} for n in ids]


def test_the_cost_scan_stops_at_its_time_budget_and_the_rest_wait_for_the_next_refresh(monkeypatch, tmp_path):
    jobs = approver_jobs(range(1, 11))
    read = []
    clock = Clock()

    def log(repo, n):  # each log read takes 30 s on a busy Gitea
        read.append(n)
        clock.t += 30
        return "Estimated cost of this approver run: $0.10\n"

    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 10, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", log)
    cache = tmp_path / "cost.json"
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    dash.log_costs("o/r", str(cache), now, set(), clock=clock)
    assert read == [10, 9, 8, 7]  # 4 reads fill the 2 minutes, and no fifth starts
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert len(saved["jobs"]) == 4 and saved["scanned"] == ""  # not finished: the next refresh looks again

    read.clear()
    dash.log_costs("o/r", str(cache), now, set(), clock=clock)
    assert read == [6, 5, 4, 3]  # only logs not read yet, newest first
    dash.log_costs("o/r", str(cache), now, set(), clock=clock)
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert len(saved["jobs"]) == 10 and saved["scanned"]


def test_the_time_budget_also_stops_walking_job_list_pages(monkeypatch, tmp_path):
    asked = []
    clock = Clock()

    def get(path):  # every page is slow and holds no role jobs
        asked.append(path)
        clock.t += 50
        return {"total_count": 500, "jobs": []}

    monkeypatch.setattr(dash, "gitea_get", get)
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set(), clock=clock)
    assert len(asked) == 3  # the count, then two pages: the third would start after the 2 minutes
    assert json.loads(cache.read_text(encoding="utf-8"))["scanned"] == ""


GITEA_TABLES = """
    CREATE TABLE repository (id INTEGER, owner_name TEXT, lower_name TEXT);
    CREATE TABLE action_run_job (id INTEGER, repo_id INTEGER);
    CREATE TABLE issue (id INTEGER, repo_id INTEGER, "index" INTEGER, name TEXT, is_closed INTEGER, is_pull INTEGER);
    CREATE TABLE label (id INTEGER, name TEXT);
    CREATE TABLE issue_label (issue_id INTEGER, label_id INTEGER);
    INSERT INTO repository VALUES (1, 'arvex', 'arvex'), (2, 'arvex', 'other');
    INSERT INTO label VALUES (1, 'earning'), (2, 'bug');
"""


def gitea_db(path):
    """A small copy of the Gitea tables the dashboard reads: two repos, so another repo's rows must not count."""
    with closing(sqlite3.connect(path)) as db:
        db.executescript(GITEA_TABLES)
        db.executemany("INSERT INTO action_run_job VALUES (?, ?)", [(n, 1) for n in range(1, 121)] + [(500, 2)])
        db.executemany("INSERT INTO issue VALUES (?, ?, ?, ?, ?, ?)", [
            (1, 1, 10, "Fiverr gig: logo pack", 1, 0),  # counts
            (2, 1, 11, "Shop: first product", 1, 0),  # counts
            (3, 1, 12, "Fiverr gig still open", 0, 0),  # open
            (4, 1, 13, "Fiverr PR", 1, 1),  # a pull request
            (5, 1, 14, "Fiverr bug", 1, 0),  # not earning
            (6, 2, 15, "Fiverr in another repo", 1, 0),
            (7, 1, 16, "[GitHub #9] old Fiverr gig", 1, 0),  # copied history
        ])
        db.executemany("INSERT INTO issue_label VALUES (?, ?)", [(1, 1), (2, 1), (3, 1), (4, 1), (5, 2), (6, 1),
                                                                  (7, 1)])
        db.commit()
    return str(path)


def test_the_cost_scan_counts_jobs_in_gitea_read_only_and_asks_the_api_for_no_count(monkeypatch, tmp_path):
    db = gitea_db(tmp_path / "gitea.db")
    before = (tmp_path / "gitea.db").read_bytes()
    asked = []
    monkeypatch.setattr(dash, "gitea_get", lambda path: asked.append(path) or {"jobs": []})
    dash.log_costs("arvex/ARVEX", str(tmp_path / "cost.json"), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set(),
                   db)
    assert dash.job_total(db, "arvex/ARVEX") == 120
    assert not any("limit=1" in p for p in asked) and "page=3" in asked[0]  # 120 jobs: the last page is 3
    assert (tmp_path / "gitea.db").read_bytes() == before


def test_without_gitea_s_database_the_count_comes_from_the_api(monkeypatch, tmp_path, capsys):
    broken = tmp_path / "broken.db"
    broken.write_text("not a database, but long enough for SQLite to look at its header" * 4)
    asked = []
    monkeypatch.setattr(dash, "gitea_get", lambda path: asked.append(path) or {"total_count": 60, "jobs": []})
    for db in (None, str(tmp_path / "missing.db"), str(broken)):
        asked.clear()
        dash.log_costs("arvex/ARVEX", str(tmp_path / "cost.json"), datetime(2026, 11, 5, 2, tzinfo=timezone.utc),
                       set(), db)
        assert "limit=1" in asked[0] and "page=2" in asked[1]
    err = capsys.readouterr().err
    assert "Gitea's database not read (OperationalError)" in err and "(DatabaseError)" in err
    assert not (tmp_path / "missing.db").exists()  # read only: never created


def test_closed_earning_tickets_come_from_gitea_s_database(monkeypatch, tmp_path):
    db = gitea_db(tmp_path / "gitea.db")

    def no_api(*a, **kw):
        raise AssertionError("asked the API")

    monkeypatch.setattr(dash, "gh_pages", no_api)
    got = dash.earning_tickets("arvex/ARVEX", db)
    assert sorted((t["number"], t["title"]) for t in got) == [(10, "Fiverr gig: logo pack"),
                                                              (11, "Shop: first product")]
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    tracks = {t["title"]: (t["done"], t["total"]) for t in dash.earning_tracks([], got, now)}
    assert tracks == {"Freelance: gigs and proposals": (1, 1), "Shop: digital products": (1, 1)}


def test_closed_earning_tickets_come_from_the_api_when_the_database_cant_be_read(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(dash, "gh_pages", lambda path, *a, **kw: asked.append(path) or [issue(3)])
    assert dash.earning_tickets("arvex/ARVEX", str(tmp_path / "missing.db")) == [issue(3)]
    assert dash.earning_tickets("arvex/ARVEX", None) == [issue(3)]
    assert asked == ["repos/arvex/ARVEX/issues?state=closed&labels=earning"] * 2


def test_a_database_without_this_repo_is_not_read_and_the_api_is_asked(monkeypatch, tmp_path, capsys):
    db = gitea_db(tmp_path / "gitea.db")
    assert dash.job_total(db, "arvex/renamed") is None
    assert dash.closed_earning(db, "arvex/renamed") is None
    asked = []
    monkeypatch.setattr(dash, "gh_pages", lambda path, *a, **kw: asked.append(path) or [issue(3)])
    assert dash.earning_tickets("arvex/renamed", db) == [issue(3)] and asked
    monkeypatch.setattr(dash, "gitea_get", lambda path: asked.append(path) or {"total_count": 60, "jobs": []})
    dash.log_costs("arvex/renamed", str(tmp_path / "cost.json"), datetime(2026, 11, 5, 2, tzinfo=timezone.utc), set(),
                   db)
    assert any("limit=1" in p for p in asked)  # the count came from the API
    assert "no such repository" in capsys.readouterr().err


def jobs_db(path, running=16, waiting=3, finished=200):
    """Gitea's tables as HQ reads them: our running and waiting jobs, many finished or cancelled ones, a running job of
    another repo and a running reusable-workflow caller, which JOBS leaves out too."""
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE repository (id INTEGER PRIMARY KEY, owner_name TEXT, name TEXT);
            CREATE TABLE action_run (id INTEGER PRIMARY KEY, workflow_id TEXT, title TEXT, event_payload TEXT);
            CREATE TABLE action_run_job (id INTEGER PRIMARY KEY, run_id INT, repo_id INT, name TEXT, status INT,
                started INT, created INT, runs_on TEXT, task_id INT, is_reusable_caller INT);
            CREATE TABLE action_task (id INTEGER PRIMARY KEY, runner_id INT);
            CREATE TABLE action_runner (id INTEGER PRIMARY KEY, name TEXT, last_online INT, deleted INT);
            INSERT INTO repository VALUES (1, 'arvex', 'ARVEX'), (2, 'someone', 'Other');
            INSERT INTO action_run VALUES (1, 'office.yml', 'Office #7', '{}');
        """)
        waits = [jobs.QUEUED, *jobs.BLOCKED]
        rows = ([(1, jobs.RUNNING, 0)] * running + [(1, waits[i % 3], 0) for i in range(waiting)]
                + [(1, jobs.FINISHED[i % 4], 0) for i in range(finished)]
                + [(2, jobs.RUNNING, 0), (1, jobs.RUNNING, 1)])  # another repo's job; a reusable-workflow caller
        db.executemany("INSERT INTO action_run_job (run_id, repo_id, name, status, started, created, runs_on, task_id, "
                       "is_reusable_caller) VALUES (1, ?, 'job', ?, 200, 100, '[]', 0, ?)", rows)
    return path


def build_data(monkeypatch, tmp_path, *argv):
    """main() with every API list empty: the data.json it writes."""
    monkeypatch.setattr(dash, "gh_pages", lambda *a, **kw: [])
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.delenv("GITEA_URL", raising=False)
    out = tmp_path / "site" / "data.json"
    monkeypatch.setattr(dash.sys, "argv", ["office_dashboard.py", "--out", str(out), *argv])
    dash.main()
    return json.loads(out.read_text(encoding="utf-8"))


def test_job_counts_come_from_gitea_like_the_jobs_tab(monkeypatch, tmp_path):
    # #1438: LIVE said 4 working while JOBS said 16. Both now count Gitea's jobs, past any list limit.
    db = jobs_db(tmp_path / "gitea.db")
    data = build_data(monkeypatch, tmp_path, "--gitea-db", str(db))
    assert {k: data["job_counts"][k] for k in ("running", "waiting")} == {"running": 16, "waiting": 3}
    assert data["job_counts"]["at"].endswith("Z")
    shaped = jobs.shape_jobs(jobs.read_job_rows(db), 1000.0)  # what the JOBS tab shows for the same database
    assert shaped["counts"] == {"running": 16, "waiting": 3}
    assert data["runners"] == {"online": 0, "total": 0, "names": []}


def test_job_counts_have_no_row_limit(tmp_path):
    db = jobs_db(tmp_path / "gitea.db", running=jobs.QUERY_ROWS + 5, waiting=130, finished=0)
    assert jobs.read_job_counts(db) == {"running": jobs.QUERY_ROWS + 5, "waiting": 130}


def test_no_gitea_database_leaves_the_counts_null_and_builds_the_rest(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_GITEA_DB", raising=False)
    monkeypatch.setattr(dash.hq_jobs, "GITEA_DB", tmp_path / "missing.db")
    data = build_data(monkeypatch, tmp_path)
    assert data["job_counts"] is None and data["runners"] is None
    assert data["working_now"] == [] and data["tickets"] == [] and "spend" in data


def test_the_gitea_database_comes_from_the_flag_then_the_environment_then_the_jobs_tabs_path(monkeypatch, tmp_path):
    flag, env, default = (jobs_db(tmp_path / f"{name}.db") for name in ("flag", "env", "jobs"))
    monkeypatch.setattr(dash.hq_jobs, "GITEA_DB", default)
    monkeypatch.delenv("ARVEX_GITEA_DB", raising=False)
    assert dash.gitea_db_path(None) == default.resolve()
    monkeypatch.setenv("ARVEX_GITEA_DB", str(env))
    assert dash.gitea_db_path(None) == env.resolve()
    assert dash.gitea_db_path(str(flag)) == flag.resolve()
    assert dash.gitea_db_path(str(tmp_path / "missing.db")) is None  # a named file that isn't there: no counts
    monkeypatch.setenv("ARVEX_GITEA_DB", "relative/missing.db")
    assert dash.gitea_db_path(None) is None


def test_an_unreadable_gitea_database_gives_null_counts_and_says_so(monkeypatch, tmp_path):
    warnings = []
    monkeypatch.setattr(dash, "WARNINGS", warnings)
    now = datetime(2026, 11, 5, 2, tzinfo=timezone.utc)
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not a database at all, just some bytes " * 100)
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")  # an empty file opens as a database with no Gitea tables in it
    assert dash.job_counts(junk, now) is None and dash.job_counts(empty, now) is None
    assert len(warnings) == 2 and all("estimate" in w and str(tmp_path) not in w for w in warnings)
    assert dash.job_counts(None, now) is None and len(warnings) == 2  # no database at all is not a read error
