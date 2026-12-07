"""scripts/hq_jobs.py: the JOBS tab's redaction and data shaping (#1336). Fake rows and files only, no network."""

import base64
import io
import json
import sqlite3
import time
import urllib.error
from contextlib import closing
from pathlib import Path

import pytest

import scripts.hq_jobs as jobs

NOW = 1_793_885_600.0
NO_DB = Path(__file__).with_name("no-such-gitea.db")
# Fake secrets, built when the tests run: written out whole, the Security run's Gitleaks scan rightly stops at them.
FAKE_HEX = "0123456789abcdef" * 2 + "01234567"
FAKE_BASE64 = base64.b64encode(b"this is not a key at all, only a test\x0f\x17\xcf").decode()
FAKE_GH = "gh" + "p_" + "abcdefghij" * 3 + "012345"
PEM = "PRIVATE" + " KEY"
CURL = "cu" + "rl"
SECRET_LINES = [
    (f"Authorization: token {FAKE_HEX}", FAKE_HEX),
    ("authorization: Basic YXJ2ZXgtYm90OnNob3J0", "YXJ2ZXgtYm90OnNob3J0"),
    ('git -c http.extraHeader="Authorization: Basic YWJjZGVmZzEyMw==" fetch', "YWJjZGVmZzEyMw"),
    ("curl -H 'X-Api-Key: abc123' http://x", "abc123"),
    ("Cookie: i_like_gitea=abcd1234", "abcd1234"),
    ("Set-Cookie: session=abcd1234; Path=/", "abcd1234"),
    ("got Bearer abcdef123456 back", "abcdef123456"),
    ("clone with token abc12345xyz", "abc12345xyz"),
    (FAKE_GH, FAKE_GH[:8]),
    ("key is gho_abcdefghijkl", "gho_abc"),
    ("key is github_pat_11ABCDE_abcdefghij", "github_pat_11"),
    ("ANTHROPIC_API_KEY=sk-ant-api03-abcdefghij", "sk-ant"),
    ("use sk-abcdefgh1234 here", "sk-abcdefgh"),
    ("xoxb-1234-abcd-efgh", "xoxb-1234"),
    ("AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7"),
    ("jwt eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.c2lnbmF0dXJl", "eyJhbGci"),
    (f"hash {FAKE_HEX}", FAKE_HEX),
    ("short hex aabbccddeeff00112233 end", "aabbccddeeff00112233"),
    ("uuid 123e4567-e89b-12d3-a456-426614174000", "123e4567"),
    (f"blob {FAKE_BASE64} end", FAKE_BASE64),
    ("https://x-access-token:s3cr3t@github.com/a/b.git", "s3cr3t"),
    ("https://abc123@example.com/a", "abc123"),
    ("GITEA_TOKEN=shortone", "shortone"),
    ("password=hunter2", "hunter2"),
    ("DB_PASSWD: hunter2", "hunter2"),
    ('{"client_secret": "two words"}', "two words"),
    ("{'api_key': 'abc'}", "'abc'"),
    ("api-key=abc&next=1", "abc&"),
    ("private_key=abc", "=abc"),
    ("::add-mask::mysecretvalue", "mysecretvalue"),
    ('{"password":"hunter2"}', "hunter2"),
    ('"token":"abc123"', "abc123"),
    ('"Authorization":"token abc12"', "abc12"),
    ("--password hunter2", "hunter2"),
    ('--password "two words"', "two words"),
    ("deploy --api-key abc123 --fast", "abc123"),
    ("tool --client-secret hunter2", "hunter2"),
    (f"{CURL} -u admin:hunter2 http://x", "hunter2"),
    (f"{CURL} -uadmin:hunter2 http://x", "hunter2"),
    (f"{CURL} --user admin:hunter2 http://x", "hunter2"),
    ("PASS=hunter2", "hunter2"),
    ("DB_PASS: hunter2", "hunter2"),
    ("https://:abcdef123@host", "abcdef123"),
    ("redis://:hunter2@host/0", "hunter2"),
    ("\x1b[32mGITEA_TOKEN=\x1b[0mshortone", "shortone"),  # colour codes can't split a secret from its name
]
KEPT_LINES = [
    "Run actions/checkout@v4",
    "ruff check . found 0 errors",
    "token: ***",
    "persist-credentials: false",
    "usage: input_tokens=1234 output_tokens: 56",
    "Basic authentication failed",
    "the token expired yesterday",
    "tests/test_hq_jobs.py::test_a_very_long_lowercase_test_name_that_keeps_going PASSED",
    "POST /api/v1/repos/arvex/ARVEX/issues/1336/comments",
    "--------------------------------------------",
    "desk-review-is-a-long-kebab-case-name-with-words",
    "mysql -u root --host db",
    "bypass: on, compass: north",
    "3 passed, 1 failed",
    "http://127.0.0.1:3000/a@b",
    "curl --verbose --fail http://x",
]


@pytest.mark.parametrize(("line", "secret"), SECRET_LINES)
def test_secrets_are_hidden(line: str, secret: str) -> None:
    out = jobs.redact_line(line)
    assert secret not in out
    assert jobs.HIDDEN in out


@pytest.mark.parametrize("line", KEPT_LINES)
def test_normal_log_text_stays_readable(line: str) -> None:
    assert jobs.redact_line(line) == line


def test_redaction_strips_colour_and_control_codes() -> None:
    assert jobs.redact_line("\x1b[31mred\x1b[0m\x07 text\x00") == "red text"


def test_a_line_is_cut_only_after_it_is_redacted() -> None:
    line = "x " * (jobs.LINE_CHARS // 2 - 5) + FAKE_HEX  # the token sits across the cut
    out = jobs.redact_line(line)
    assert len(out) <= jobs.LINE_CHARS
    assert FAKE_HEX[:8] not in out


def test_a_huge_line_is_capped() -> None:
    assert len(jobs.redact_line("a.b " * 1_000_000)) == jobs.LINE_CHARS


def test_private_key_block_is_dropped_whole() -> None:
    out = jobs.hide_private_keys(["before", f"-----BEGIN OPENSSH {PEM}-----", "c2hvcnQ=",
                                  f"-----END OPENSSH {PEM}-----", "after"])
    assert out == ["before", "[hidden] private key", "after"]


def test_an_unfinished_private_key_hides_the_rest() -> None:
    assert jobs.hide_private_keys([f"-----BEGIN RSA {PEM}-----", "c2hvcnQ=", "more"]) == ["[hidden] private key"]


def test_a_key_that_starts_above_the_tail_is_still_dropped() -> None:
    log = [f"-----BEGIN RSA {PEM}-----"] + ["c2hvcnQ="] * (jobs.LOG_LINES + 50) + [f"-----END RSA {PEM}-----", "after"]
    assert jobs.log_lines("\n".join(log).encode()) == ["[hidden] private key", "after"]


def test_a_log_cut_inside_a_key_drops_what_came_before_the_end() -> None:
    assert jobs.hide_private_keys(["c2hvcnQ=", f"-----END RSA {PEM}-----", "after"], cut=True) == [
        "[hidden] private key", "after"]
    assert jobs.hide_private_keys(["kept", f"-----END RSA {PEM}-----"]) == ["kept", "[hidden] private key"]


@pytest.mark.parametrize("line", ["2026-13-45T99:99:99Z text", "0001-01-01T00:00:00Z text",
                                  "9999-12-31T23:59:59Z text"])
def test_text_that_only_looks_like_a_time_keeps_its_line(line: str) -> None:
    (out,) = jobs.redact_lines([line])
    assert out.endswith("text")


@pytest.mark.parametrize(("piece", "times"), [("token.", 3000), ("eyJ-", 4000), ("--token ", 2000), ("pass.", 4000),
                                              ("a", 100_000), ("-", 100_000), (" ", 100_000), ("://a", 30_000)])
def test_a_crafted_line_costs_little(piece: str, times: int) -> None:
    line = piece * times
    start = time.perf_counter()
    jobs.redact_line(line)
    assert time.perf_counter() - start < 0.2


def test_the_raw_cut_never_leaves_the_start_of_a_word() -> None:
    long_key = "x" * 3990 + " token=" + "y" * 40  # the cut falls inside the value
    assert "yyy" not in jobs.redact_line(" " + long_key)


def test_log_time_stamp_is_shortened_and_the_text_kept() -> None:
    (line,) = jobs.redact_lines(["2026-11-05T13:33:15.3472982Z Job succeeded"])
    assert line.endswith(" Job succeeded")
    assert len(line.split(" ")[0]) == 8  # HH:MM:SS on the PC's clock


def test_log_lines_keeps_the_last_ones_and_drops_a_cut_first_line() -> None:
    raw = b"\n".join(b"line %d" % n for n in range(500)) + b"\n"
    assert jobs.log_lines(raw) == [f"line {n}" for n in range(300, 500)]
    assert jobs.log_lines(b"rest of a line\nwhole\r\n", cut=True) == ["whole"]
    assert jobs.log_lines(b"") == []
    assert jobs.log_lines(b"\xff bad bytes\n") == ["� bad bytes"]


@pytest.mark.parametrize(("name", "title", "payload", "ref"), [
    ("fix (map[head:3cfc695db2065a13c85db6afcea2c7cf3c0a0445 light:true number:1309])", "A commit", "{}", ("PR", 1309)),
    ("review", "A commit (#1)", '{"inputs": {"pr_number": "1286"}}', ("PR", 1286)),
    ("developer", "Office #1264", '{"inputs": {"issue_number": "1264"}}', ("ticket", 1264)),
    ("test", "A PR title", '{"pull_request": {"number": 1333}}', ("PR", 1333)),
    ("label", "A commit (#1)", '{"issue": {"number": 1336}}', ("ticket", 1336)),
    ("ask", "A commit (#1)", '{"is_pull": true, "issue": {"number": 1298}}', ("PR", 1298)),
    ("developer", "Office #16", "not json", ("ticket", 16)),
    ("automerge", "A commit (#1)", '{"workflow_run": {"display_title": "Review desk on PR #1312"}}', ("PR", 1312)),
    # main's newest commit title says nothing about a dispatched job
    ("gate", "YouTube: post-upload check (#1101) (#1298)", '{"inputs": {}}', (None, None)),
    ("gate", "A commit", None, (None, None)),
    ("gate", "A commit", "[1, 2]", (None, None)),
    ("gate", "A commit", '{"inputs": {"pr_number": "12; drop"}, "issue": "x"}', (None, None)),
])
def test_job_ref(name: str, title: str, payload: str | None, ref: tuple) -> None:
    assert jobs.job_ref(name, title, payload) == ref


def row(job_id: int, status: int = jobs.RUNNING, **extra: object) -> dict:
    base = {"id": job_id, "name": "developer", "status": status, "started": int(NOW) - 600, "created": int(NOW) - 900,
            "runs_on": '["ubuntu-latest"]', "workflow_id": "office.yml", "title": "Office #7",
            "event_payload": '{"inputs": {"issue_number": "7"}, "sender": {"email": "private@example.com"}}',
            "runner": "DILSHAN-2"}
    return {**base, **extra}


def test_shape_job_gives_only_the_listed_fields() -> None:
    assert jobs.shape_job(row(5), NOW) == {
        "id": 5, "state": "running", "kind": "ticket", "number": 7, "job": "developer", "workflow": "office",
        "runner": "DILSHAN-2", "wants": "ubuntu-latest", "minutes": 10}


def test_waiting_jobs_count_from_when_they_were_made() -> None:
    job = jobs.shape_job(row(5, jobs.QUEUED, started=0, runner=None, runs_on='["macos-latest"]'), NOW)
    assert (job["state"], job["minutes"], job["runner"], job["wants"]) == ("queued", 15, "", "macos-latest")


def test_odd_rows_dont_break_the_list() -> None:
    job = jobs.shape_job(row(5, name=None, started=0, created=0, runs_on="not json", workflow_id=None, title=None,
                             event_payload=None, runner=None), NOW)
    assert (job["job"], job["kind"], job["minutes"], job["wants"]) == ("", None, 0, "")
    assert jobs.shape_job(row(6, started=int(NOW) + 500), NOW)["minutes"] == 0  # a clock step never goes negative
    assert jobs.shape_job(row(7, runs_on='{"a": 1}'), NOW)["wants"] == ""


def test_names_in_the_list_are_redacted_too() -> None:
    job = jobs.shape_job(row(5, name=f"deploy {FAKE_HEX}", runner=FAKE_GH), NOW)
    assert FAKE_HEX not in json.dumps(job) and FAKE_GH not in json.dumps(job)


def test_shape_jobs_sorts_and_splits() -> None:
    out = jobs.shape_jobs([row(1, started=int(NOW) - 60), row(2, started=int(NOW) - 6000),
                           row(3, 7, created=int(NOW) - 9000), row(4, 9), row(5, jobs.QUEUED)], NOW)
    assert [j["id"] for j in out["running"]] == [2, 1]
    assert [j["id"] for j in out["waiting"]] == [5, 3, 4]  # needs a runner first, then longest wait
    assert [j["state"] for j in out["waiting"]] == ["queued", "blocked", "blocked"]
    assert out["counts"] == {"running": 2, "waiting": 3}


def test_lists_are_capped_but_the_count_stays_true() -> None:
    out = jobs.shape_jobs([row(n) for n in range(jobs.LIST_ROWS + 5)], NOW)
    assert len(out["running"]) == jobs.LIST_ROWS
    assert out["counts"]["running"] == jobs.LIST_ROWS + 5


@pytest.fixture
def gitea_db(tmp_path: Path) -> Path:
    """Just the columns the query reads, with a job for another repo, a finished job and a reusable-workflow caller."""
    path = tmp_path / "gitea.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE repository (id INTEGER PRIMARY KEY, owner_name TEXT, name TEXT);
            CREATE TABLE action_run (id INTEGER PRIMARY KEY, workflow_id TEXT, title TEXT, event_payload TEXT);
            CREATE TABLE action_run_job (id INTEGER PRIMARY KEY, run_id INT, repo_id INT, name TEXT, status INT,
                started INT, created INT, runs_on TEXT, task_id INT, is_reusable_caller INT);
            CREATE TABLE action_task (id INTEGER PRIMARY KEY, runner_id INT);
            CREATE TABLE action_runner (id INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO repository VALUES (1, 'arvex', 'ARVEX'), (2, 'someone', 'Other');
            INSERT INTO action_run VALUES (1, 'office.yml', 'Office #7', '{}');
            INSERT INTO action_task VALUES (9, 3);
            INSERT INTO action_runner VALUES (3, 'PRIVATE');
            INSERT INTO action_run_job VALUES
                (1, 1, 1, 'waits', 5, 0, 100, '["ubuntu-latest"]', 0, 0),
                (2, 1, 1, 'runs', 6, 200, 100, '["ubuntu-latest"]', 9, 0),
                (3, 1, 1, 'after', 7, 0, 100, '[]', 0, 0),
                (4, 1, 1, 'also-after', 9, 0, 100, '[]', 0, 0),
                (5, 1, 1, 'done', 1, 200, 100, '[]', 9, 0),
                (6, 1, 2, 'other-repo', 6, 200, 100, '[]', 9, 0),
                (7, 1, 1, 'caller', 6, 200, 100, '[]', 0, 1);
        """)
    return path


def test_read_job_rows_reads_only_our_unfinished_jobs_running_first(gitea_db: Path) -> None:
    rows = jobs.read_job_rows(gitea_db)
    assert [r["name"] for r in rows] == ["runs", "also-after", "after", "waits"]
    assert rows[0]["runner"] == "PRIVATE" and rows[1]["runner"] is None


def test_running_jobs_survive_the_row_limit(gitea_db: Path) -> None:
    assert [r["name"] for r in jobs.read_job_rows(gitea_db, limit=1)] == ["runs"]


def test_the_job_read_stays_on_the_status_index(gitea_db: Path) -> None:
    with closing(sqlite3.connect(gitea_db)) as db:
        db.execute("CREATE INDEX IDX_status ON action_run_job (status)")
        db.execute("CREATE INDEX IDX_caller ON action_run_job (is_reusable_caller)")
        plan = " ".join(r[3] for r in db.execute(f"EXPLAIN QUERY PLAN {jobs.JOBS_QUERY}", (6, 5, 7, 9, "a", "b", 6, 1)))
    assert "IDX_status" in plan and "IDX_caller" not in plan


def test_the_database_is_opened_read_only(gitea_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list = []
    real = sqlite3.connect
    monkeypatch.setattr(jobs.sqlite3, "connect", lambda *a, **kw: seen.append(a[0]) or real(*a, **kw))
    jobs.read_job_rows(gitea_db)
    assert seen[0].endswith("?mode=ro")


def test_feed_jobs_reply_and_cache(gitea_db: Path, tmp_path: Path) -> None:
    now = [NOW]
    feed = jobs.Feed(db_path=gitea_db, token_file=tmp_path / "none", clock=lambda: now[0])
    status, body = feed.jobs()
    assert status == 200 and body["ok"] and body["at"] == int(NOW)
    assert [j["job"] for j in body["running"]] == ["runs"]
    gitea_db.unlink()  # the cache answers for a moment, then the failure shows
    assert feed.jobs()[0] == 200
    now[0] += jobs.CACHE_S + 1
    assert feed.jobs() == (503, {"ok": False, "error": "jobs-unreadable"})


def test_feed_jobs_failure_says_nothing_about_paths(tmp_path: Path) -> None:
    feed = jobs.Feed(db_path=tmp_path / "missing" / "gitea.db", token_file=tmp_path / "none")
    assert feed.jobs() == (503, {"ok": False, "error": "jobs-unreadable"})


class FakeReply(io.BytesIO):
    pass


@pytest.fixture
def token_file(tmp_path: Path) -> Path:
    path = tmp_path / "token.txt"
    path.write_text(f"{FAKE_HEX}\n", encoding="utf-8")
    return path


def fake_gitea(monkeypatch: pytest.MonkeyPatch, answer: object) -> list:
    """Stands in for the opener; `answer` is the log bytes, or an exception to raise. Returns the requests it got."""
    seen: list = []

    def open_(request: object, timeout: float) -> FakeReply:
        seen.append((request, timeout))
        if isinstance(answer, Exception):
            raise answer
        return FakeReply(answer)

    monkeypatch.setattr(jobs, "_OPENER", type("Opener", (), {"open": staticmethod(open_)}))
    return seen


def http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://127.0.0.1:3000/x", code, "no", {}, io.BytesIO(body))


def test_log_is_redacted_and_the_token_only_goes_to_gitea(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    seen = fake_gitea(monkeypatch, f"2026-11-05T13:33:15.3472982Z GITEA_TOKEN={FAKE_HEX}\nplain\n".encode())
    status, body = jobs.Feed(db_path=NO_DB, token_file=token_file).log(41306)
    assert status == 200 and body["started"] is True and body["id"] == 41306
    assert body["lines"][1] == "plain"
    assert FAKE_HEX not in json.dumps(body)
    request, timeout = seen[0]
    assert request.full_url == "http://127.0.0.1:3000/api/v1/repos/arvex/ARVEX/actions/jobs/41306/logs"
    assert request.get_header("Authorization") == f"token {FAKE_HEX}"
    assert timeout == jobs.LOG_TIMEOUT_S


@pytest.mark.parametrize(("job_id", "done"), [(1, False), (2, False), (3, False), (4, False), (5, True), (404, False)])
def test_only_gitea_status_says_a_job_finished(
        monkeypatch: pytest.MonkeyPatch, token_file: Path, gitea_db: Path, job_id: int, done: bool) -> None:
    fake_gitea(monkeypatch, b"x\n")
    assert jobs.Feed(db_path=gitea_db, token_file=token_file).log(job_id)[1]["done"] is done


def test_a_job_with_no_database_is_not_called_finished(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    fake_gitea(monkeypatch, b"x\n")
    assert jobs.Feed(db_path=NO_DB, token_file=token_file).log(1)[1]["done"] is False


def test_log_reply_keeps_only_the_last_lines(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    fake_gitea(monkeypatch, b"".join(b"line %d\n" % n for n in range(1000)))
    assert jobs.Feed(db_path=NO_DB, token_file=token_file).log(1)[1]["lines"] == [f"line {n}" for n in range(800, 1000)]


def test_a_huge_log_keeps_only_its_end_in_memory(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    monkeypatch.setattr(jobs, "LOG_BYTES", 1000)
    fake_gitea(monkeypatch, b"x" * 200_000 + b"\nthe end\n")
    raw, cut = jobs.read_log(1, jobs.GITEA_API, token_file)
    assert cut and len(raw) <= 1000 and raw.endswith(b"the end\n")


def test_a_log_that_never_ends_stops_at_the_deadline(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    fake_gitea(monkeypatch, b"more\n" * 100)
    with pytest.raises(TimeoutError):
        jobs.read_log(1, jobs.GITEA_API, token_file, deadline_s=0)


def test_a_job_with_no_log_yet_is_a_normal_reply(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    fake_gitea(monkeypatch, http_error(404, b'{"message":"job not started"}'))
    status, body = jobs.Feed(db_path=NO_DB, token_file=token_file, clock=lambda: NOW).log(1)
    assert (status, body) == (200, {"ok": True, "id": 1, "lines": [], "started": False, "done": False, "at": int(NOW)})


def test_unknown_job_is_404(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    fake_gitea(monkeypatch, http_error(404, b'{"message":"run job with id 9: resource does not exist"}'))
    assert jobs.Feed(db_path=NO_DB, token_file=token_file).log(9) == (404, {"ok": False, "error": "no-such-job"})


@pytest.mark.parametrize("failure", [
    http_error(401, b"token is bad"), http_error(500, b"oops"), http_error(302, b""),
    urllib.error.URLError("refused"), TimeoutError("slow"), ConnectionResetError("gone")])
def test_gitea_failures_are_one_plain_error(
        monkeypatch: pytest.MonkeyPatch, token_file: Path, failure: Exception) -> None:
    fake_gitea(monkeypatch, failure)
    assert jobs.Feed(db_path=NO_DB, token_file=token_file).log(1) == (502, {"ok": False, "error": "gitea-unreachable"})


def test_a_missing_token_file_is_the_same_error(tmp_path: Path) -> None:
    feed = jobs.Feed(db_path=NO_DB, token_file=tmp_path / "none")
    assert feed.log(1) == (502, {"ok": False, "error": "gitea-unreachable"})


def test_log_cache_shares_reads_and_stays_small(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    seen = fake_gitea(monkeypatch, b"x\n")
    feed = jobs.Feed(db_path=NO_DB, token_file=token_file, clock=lambda: NOW)
    feed.log(1), feed.log(1)
    assert len(seen) == 1
    for n in range(2, jobs.CACHE_LOGS + 10):
        feed.log(n)
    assert len(feed._logs) == jobs.CACHE_LOGS


def test_a_log_is_read_again_after_one_second(monkeypatch: pytest.MonkeyPatch, token_file: Path) -> None:
    # #1367: the page reads an open log every 2 seconds, so the server's copy is never more than 1 second old
    seen = fake_gitea(monkeypatch, b"x\n")
    now = [NOW]
    feed = jobs.Feed(db_path=NO_DB, token_file=token_file, clock=lambda: now[0])
    feed.log(1)
    now[0] += 0.9
    feed.log(1)
    assert len(seen) == 1
    now[0] += 0.2
    feed.log(1)
    assert len(seen) == 2 and jobs.LOG_CACHE_S == 1.0 and jobs.CACHE_S == 2.0  # the job list keeps its 2 seconds


def test_the_opener_uses_no_proxy_and_follows_no_redirect() -> None:
    handlers = jobs._OPENER.handlers
    assert not any(h.__class__.__name__ == "ProxyHandler" and h.proxies for h in handlers)
    redirect = [h for h in handlers if isinstance(h, jobs.urllib.request.HTTPRedirectHandler)]
    assert [type(h) for h in redirect] == [jobs._NoRedirect]
    assert redirect[0].redirect_request("req", "fp", 302, "Found", {}, "http://elsewhere/") is None


TAILNET = jobs.HQ_HOST


@pytest.mark.parametrize(("host", "origin", "site", "ok"), [
    ("127.0.0.1:8770", None, None, True),
    ("localhost:8770", None, "same-origin", True),
    ("127.0.0.1:8770", "http://127.0.0.1:8770", "same-origin", True),
    (TAILNET, None, "same-origin", True),
    (TAILNET.upper(), None, None, True),
    (f"{TAILNET}:443", None, None, True),
    (TAILNET, f"https://{TAILNET}", "same-origin", True),
    ("evil.example", None, None, False),  # DNS rebinding: a stranger's name pointed at 127.0.0.1
    ("127.0.0.1.evil.example", None, None, False),
    ("someone-else.other.ts.net", None, None, False),
    (f"{TAILNET}:8443", None, None, False),
    ("127.0.0.1", None, None, False),
    ("127.0.0.1:8771", None, None, False),
    ("localhost", None, None, False),
    (None, None, None, False),
    ("", None, None, False),
    ("[", None, None, False),  # these made the URL parser raise ValueError
    ("[::1", None, None, False),
    ("127.0.0.1:8770", "http://[", None, False),
    ("127.0.0.1:8770", "https://evil.example", None, False),
    ("127.0.0.1:8770", "http://localhost:8770", None, False),
    ("127.0.0.1:8770", "http://127.0.0.1:9999", None, False),
    (TAILNET, f"http://{TAILNET}", None, False),
    (TAILNET, f"https://{TAILNET}:8443", None, False),
    ("127.0.0.1:8770", "null", None, False),
    ("127.0.0.1:8770", None, "cross-site", False),
])
def test_only_hqs_own_page_is_allowed(host: str | None, origin: str | None, site: str | None, ok: bool) -> None:
    assert jobs.allowed_request(host, origin, site) is ok


class FakeFeed:
    def __init__(self) -> None:
        self.asked: list = []

    def jobs(self) -> tuple[int, dict]:
        self.asked.append("jobs")
        return 200, {"ok": True}

    def log(self, job_id: int) -> tuple[int, dict]:
        self.asked.append(job_id)
        return 200, {"ok": True}


HOST = {"Host": "127.0.0.1:8770"}


def test_respond_routes_the_two_paths() -> None:
    feed = FakeFeed()
    assert jobs.respond("/hq/api/jobs", HOST, feed) == (200, b'{"ok": true}')
    assert jobs.respond("/hq/api/jobs/41306/log", HOST, feed)[0] == 200
    assert feed.asked == ["jobs", 41306]


@pytest.mark.parametrize("path", [
    "/hq/api/", "/hq/api/jobs/", "/hq/api/jobs/1", "/hq/api/jobs/1/log/", "/hq/api/jobs/abc/log", "/hq/api/jobs/-1/log",
    "/hq/api/jobs/1.5/log", "/hq/api/jobs/1/log?x=1", "/hq/api/jobs?x=1", "/hq/api/jobs/%31/log", "/hq/api/jobs/../log",
    "/hq/api/jobs/1%2f..%2f2/log", "/hq/api/jobs/١/log", "/hq/api/jobs/1234567890123/log", "/hq/api/jobs/1/log\n"])
def test_respond_refuses_every_other_path(path: str) -> None:
    feed = FakeFeed()
    assert jobs.respond(path, HOST, feed)[0] == 404
    assert feed.asked == []


def test_respond_checks_the_caller_first() -> None:
    feed = FakeFeed()
    assert jobs.respond("/hq/api/jobs", {"Host": "evil.example"}, feed) == (403, b'{"ok": false, "error": "forbidden"}')
    assert jobs.respond("/hq/api/jobs", {"Host": "["}, feed)[0] == 403
    assert jobs.respond("/hq/api/jobs", {**HOST, "Origin": "http://["}, feed)[0] == 403
    assert feed.asked == []
