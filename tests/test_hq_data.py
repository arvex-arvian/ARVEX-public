"""scripts/hq_data.py: the HQ CARDS and INBOX extras (#1183, #1185). Fixture files only, no network."""

import http.client
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import scripts.hq_data as hq

# Mon 2 Nov 2026, 3:25 pm in Melbourne (UTC+11)
NOW = datetime(2026, 11, 2, 4, 25, tzinfo=timezone.utc)


def issue(n, body="", labels=("waiting-on-dilshan",), **extra):
    return {"number": n, "title": f"t{n}", "body": body, "labels": [{"name": x} for x in labels], "state": "open",
            "updated_at": "2026-11-02T15:04:00+11:00", **extra}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    reports = tmp_path / "dilshans-requests" / "daily-reports"
    reports.mkdir(parents=True)
    for name in ("2026-10-28-am-arvex-report.md", "2026-10-28-am-arvex-report.html", "2026-10-28-pm-arvex-report.md",
                 "2026-10-29-arvex-report.md", "2026-10-29-arvex-report.html", "notes.txt"):
        (reports / name).write_text("x", encoding="utf-8")
    proposal = tmp_path / hq.PROPOSAL_DOC
    proposal.parent.mkdir(parents=True)
    proposal.write_text("# p\n\n| Earning track | Ready |\n| --- | --- |\n| Freelance worker (#853) | 4 Nov |\n"
                        "| Digital products shop (#854) | 5 Nov |\n| YouTube Shorts (#838) | 23 Nov |\n\nMore text\n",
                        encoding="utf-8")
    (proposal.parent / "other.md").write_text("Sell the guide on Etsy and Payhip later.", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "earning-handover.md").write_text(
        "| Site | Other |\n| --- | --- |\n| YouTube | not this table |\n\n## 2. What is live today\n\n"
        "| Site | What |\n| --- | --- |\n| Fiverr | 7 gigs |\n| Upwork | profile |\n\n## 3. Next\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(("body", "group"), [
    ("inbox: PRESS SUBMIT\n\ntext", "PRESS SUBMIT"),
    ("\n  Inbox:  approve looks  \nmore", "APPROVE LOOKS"),
    ("inbox: TYPE PASSWORD-CODE", "TYPE PASSWORD-CODE"),
    ("inbox: type a password or code", "TYPE PASSWORD-CODE"),
    ("inbox: DECIDE", "DECIDE"),
    ("inbox: something else", "DECIDE"),
    ("Some text\ninbox: PRESS SUBMIT", "DECIDE"),  # only the first line counts
    ("", "DECIDE"),
    (None, "DECIDE"),
])
def test_inbox_group_comes_from_the_first_line(body, group):
    assert hq.inbox_group(body) == group


def test_inbox_items_are_grouped_checked_and_carry_no_links():
    waiting = [issue(5, "inbox: DECIDE"), issue(7, "inbox: PRESS SUBMIT"), issue(6, "inbox: APPROVE LOOKS"),
               issue(9, "x"), issue(8, labels=("bug",)),  # Gitea ignores an unknown label filter: checked again here
               issue(10, pull_request={"x": 1}), issue(11, state="closed"), issue(5, "dup")]
    later = [issue(4, labels=("discuss-later",)), issue(9, labels=("discuss-later", "waiting-on-dilshan"))]
    items = hq.inbox_items(waiting, later)
    assert [(i["number"], i["group"]) for i in items] == [(7, "PRESS SUBMIT"), (6, "APPROVE LOOKS"), (9, "DECIDE"),
                                                          (5, "DECIDE"), (4, "DISCUSS LATER")]
    assert set(items[0]) == {"number", "title", "group", "updated_at"}  # the page builds links from data.json


def test_earnings_are_zero_and_not_measured_with_the_tracks_from_the_proposal(repo):
    e = hq.earnings(repo)
    assert e["usd"] == 0 and e["measured"] is False
    assert e["tracks"] == 3 and e["track_names"] == ["Freelance worker", "Digital products shop", "YouTube Shorts"]


def test_reports_pick_the_newest_and_prefer_the_html_copy(repo):
    r = hq.reports(repo)
    assert r["count"] == 3
    assert r["latest"] == {"date": "2026-10-29", "name": "arvex report",
                           "path": "dilshans-requests/daily-reports/2026-10-29-arvex-report.html"}
    assert [x["name"] for x in r["recent"]] == ["arvex report", "pm arvex report", "am arvex report"]  # newest first
    assert r["recent"][2]["path"].endswith("2026-10-28-am-arvex-report.html")
    assert hq.reports(repo / "nowhere") == {"count": 0, "latest": None, "recent": []}


def test_accounts_live_from_the_handover_table_others_from_the_docs(repo):
    a = hq.accounts(repo)
    assert a["platforms"] == [{"name": "Fiverr", "status": "LIVE"}, {"name": "Upwork", "status": "LIVE"},
                              {"name": "Payhip", "status": "IN PLAN"}, {"name": "Etsy", "status": "IN PLAN"},
                              {"name": "YouTube", "status": "IN PLAN"}]
    assert (a["count"], a["live"]) == (5, 2)


def test_calendar_follows_the_schedule_and_the_usage_line():
    c = hq.calendar(NOW)
    assert c["today"] == "Mon 2 Nov" and c["posts_today"] == ["Revo"]
    assert c["week"]["Sat"] == ["Byte"] and c["week"]["Sun"] == []
    assert c["next_post"] == {"channel": "Nova", "day": "Tue", "at": "2026-11-03T11:00+11:00", "hours": 19.6}
    assert c["usage"]["day"] == 1 and c["usage"]["line_pct"] == 13 and c["usage"]["ends"] == "Tue 10 am"


@pytest.mark.parametrize(("utc", "day", "line"), [
    (datetime(2026, 11, 1, 22, 59, tzinfo=timezone.utc), 7, 99),  # Mon 9:59 am: still the last day of the old week
    (datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc), 1, 13),  # Mon 10 am: a new week
    (datetime(2026, 11, 6, 23, 30, tzinfo=timezone.utc), 6, 81),  # Sat 10:30 am
])
def test_usage_days_run_10am_to_10am_melbourne(utc, day, line):
    u = hq.usage_day(utc)
    assert (u["day"], u["line_pct"]) == (day, line)


def test_next_post_on_a_posting_day_before_and_after_the_slot():
    morning = datetime(2026, 11, 2, 23, 0, tzinfo=timezone.utc)  # Tue 10 am
    assert hq.next_post(morning)["channel"] == "Nova" and hq.next_post(morning)["hours"] == 1.0
    saturday_night = datetime(2026, 11, 7, 9, 0, tzinfo=timezone.utc)  # Sat 8 pm: Byte has posted; Revo on Mon
    assert hq.next_post(saturday_night)["day"] == "Mon"


def test_videos_without_the_upload_log_say_not_connected(tmp_path):
    v = hq.videos(NOW, None)
    assert v["stats_connected"] is False and v["published"] is None and v["per_week"] == 6
    assert hq.videos(NOW, tmp_path)["stats_connected"] is False


def test_videos_count_the_upload_log_and_keep_no_video_ids(tmp_path):
    lines = [{"video_id": "SECRETID01", "channel": "revo", "uploaded_at": "2026-10-30T01:00:00+00:00",
              "publish_at": "2026-10-30T11:00+11:00"},
             {"video_id": "SECRETID02", "channel": "nova", "uploaded_at": "2026-10-31T01:00:00+00:00"}]
    (tmp_path / "uploaded.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")
    v = hq.videos(NOW, tmp_path)
    assert v["stats_connected"] is True and v["published"] == 2 and v["last_upload"] == "2026-10-31T01:00:00+00:00"
    assert [c["published"] for c in v["channels"]] == [1, 1, 0]
    assert "SECRETID" not in json.dumps(v)


def test_main_writes_the_file_and_survives_gitea_being_down(repo, tmp_path, monkeypatch, capsys):
    out = tmp_path / "site" / "hq-extra.json"
    monkeypatch.setattr(sys, "argv", ["hq_data.py", "--out", str(out), "--root", str(repo)])
    monkeypatch.setattr(hq, "gitea_issues", lambda label: [issue(3, "inbox: PRESS SUBMIT")] if label == hq.INBOX_LABEL
                        else [])
    monkeypatch.setattr(hq, "gitea_last_runs", lambda: {"office-release.yml": datetime.now(timezone.utc)})
    monkeypatch.setattr(hq, "gitea_comments", lambda n, timeout=60: [])
    hq.main()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["inbox"][0]["group"] == "PRESS SUBMIT" and data["inbox_error"] is None
    assert data["off_workflows"] == [{"workflow": "office-coo.yml", "group": "OPERATIONS"},
                                     {"workflow": "office-ideas.yml", "group": "GROWTH"}]
    assert set(data["cards"]) == {"earnings", "videos", "calendar", "reports", "accounts"}
    assert "1 inbox items" in capsys.readouterr().out

    def down(label=None):
        raise OSError("no Gitea")
    monkeypatch.setattr(hq, "gitea_issues", down)
    monkeypatch.setattr(hq, "gitea_last_runs", down)
    hq.main()
    data = json.loads(out.read_text(encoding="utf-8"))
    # the last good inbox stays (#1190); the example inbox is only for a PC that never had one
    assert data["inbox"][0]["group"] == "PRESS SUBMIT" and data["inbox_error"] == "OSError"
    assert data["off_workflows"] is None  # unknown is not "off": no tag
    assert data["cards"]["reports"]["count"] == 3


def test_gitea_down_keeps_the_last_good_inbox_and_its_time(repo, tmp_path, monkeypatch):
    out = tmp_path / "site" / "hq-extra.json"
    monkeypatch.setattr(sys, "argv", ["hq_data.py", "--out", str(out), "--root", str(repo)])
    monkeypatch.setattr(hq, "gitea_last_runs", lambda: {})
    monkeypatch.setattr(hq, "gitea_comments", lambda n, timeout=60: [])
    monkeypatch.setattr(hq, "gitea_issues", lambda label: [issue(3, "inbox: PRESS SUBMIT")] if label == hq.INBOX_LABEL
                        else [])
    hq.main()
    good = json.loads(out.read_text(encoding="utf-8"))
    assert good["inbox_last_ok"] == good["updated_at"] and good["inbox_error"] is None

    def down(label=None):
        raise OSError("no Gitea")
    monkeypatch.setattr(hq, "gitea_issues", down)
    hq.main()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["inbox"] == good["inbox"] and data["inbox_error"] == "OSError"
    assert data["inbox_last_ok"] == good["inbox_last_ok"]  # the time of the last good read, not of this run
    hq.main()  # still down: the kept inbox survives a second failed run
    assert json.loads(out.read_text(encoding="utf-8"))["inbox_last_ok"] == good["inbox_last_ok"]


def test_gitea_down_with_no_earlier_inbox_leaves_it_null(repo, tmp_path, monkeypatch):
    def down(label=None):
        raise OSError("no Gitea")
    out = tmp_path / "site" / "hq-extra.json"
    out.parent.mkdir()
    monkeypatch.setattr(sys, "argv", ["hq_data.py", "--out", str(out), "--root", str(repo)])
    monkeypatch.setattr(hq, "gitea_issues", down)
    monkeypatch.setattr(hq, "gitea_last_runs", down)
    for old in ("not json", json.dumps({"inbox": None, "inbox_error": "OSError"}),
                json.dumps({"inbox": [1], "inbox_error": "OSError"})):  # junk, an old failure, no time to show
        out.write_text(old, encoding="utf-8")
        hq.main()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["inbox"] is None and data["inbox_last_ok"] is None


def test_gitea_last_runs_takes_the_newest_run_of_each_group_timer(monkeypatch):
    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"workflow_runs": [
                {"path": "office-coo.yml@refs/heads/main", "created_at": "2026-11-02T01:00:00Z"},
                {"path": "ci.yml@refs/heads/main", "created_at": "2026-11-02T02:00:00Z"},
                {"path": "office-coo.yml@refs/heads/main", "created_at": "2026-10-01T01:00:00Z"}]}).encode()

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq.urllib.request, "urlopen", lambda req, timeout: Answer())
    last = hq.gitea_last_runs()
    assert last["office-coo.yml"] == datetime(2026, 11, 2, 1, tzinfo=timezone.utc)
    assert last["office-release.yml"] is None and "ci.yml" not in last


def test_gitea_last_runs_treats_a_stamp_without_offset_as_utc(monkeypatch):
    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"workflow_runs": [
                {"path": "office-coo.yml", "created_at": "2026-11-02T01:00:00"}]}).encode()

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq.urllib.request, "urlopen", lambda req, timeout: Answer())
    assert hq.gitea_last_runs()["office-coo.yml"] == datetime(2026, 11, 2, 1, tzinfo=timezone.utc)


def test_build_carries_the_off_workflow_list_and_null_when_unknown(tmp_path):
    off = [{"workflow": "office-coo.yml", "group": "OPERATIONS"}]
    assert hq.build(now=NOW, root=tmp_path, inbox=[], off=off)["off_workflows"] == off
    assert hq.build(now=NOW, root=tmp_path, inbox=[])["off_workflows"] is None


def test_gitea_reads_every_page_with_the_token(monkeypatch):
    seen = []

    class Answer:
        def __init__(self, items):
            self.body = json.dumps(items).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.body

    def fake_urlopen(req, timeout):
        seen.append((req.full_url, req.get_header("Authorization")))
        page = int(req.full_url.rsplit("page=", 1)[1].split("&")[0])
        return Answer([issue(i) for i in range(50)] if page == 1 else [issue(99)])

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq.urllib.request, "urlopen", fake_urlopen)
    assert len(hq.gitea_issues("waiting-on-dilshan")) == 51
    assert len(seen) == 2 and all(h == "token tok" for _, h in seen)
    assert seen[0][0].startswith("http://127.0.0.1:3000/api/v1/repos/arvex/ARVEX/issues?state=open&type=issues"
                                 "&labels=waiting-on-dilshan")


def test_videos_use_what_youtube_shows_when_the_upload_log_is_elsewhere(tmp_path):
    seen = {"revo": [{"published": "2026-10-29T08:00:32+00:00", "views": 1248}], "nova": [], "byte": "junk"}
    v = hq.videos(datetime(2026, 11, 5, tzinfo=timezone.utc), None, seen)
    assert v["stats_connected"] is True and v["published"] == 1
    assert [c["published"] for c in v["channels"]] == [1, 0, 0]
    path = tmp_path / "public.json"
    path.write_text(json.dumps({"channels": seen}), encoding="utf-8")
    assert hq.public_videos(path) == seen
    assert hq.public_videos(tmp_path / "missing.json") == {} and hq.public_videos(None) == {}


# ---- ANSWERED (#1484): Dilshan's yes reached the coordinator but not the owning thread ---------------------------
def comment(login, body, at="2026-11-02T09:00:00+11:00"):
    return {"user": {"login": login}, "body": body, "created_at": at}


BOTS = frozenset({"arvex-bot"})
QUESTION = comment("arvex-bot", "### coordinator\nShall I publish the new Engine video?", "2026-11-02T08:00:00+11:00")


@pytest.mark.parametrize(("comments", "answered"), [
    ([QUESTION, comment("dilshan", "yes go ahead")], "2026-11-02T09:00:00+11:00"),  # his own reply
    ([QUESTION, comment("Dilshan", "yes")], "2026-11-02T09:00:00+11:00"),  # Gitea logins ignore case
    ([QUESTION, comment("arvex-bot", '### coordinator\nDilshan: "yes, post it"')], "2026-11-02T09:00:00+11:00"),
    ([QUESTION, comment("arvex-bot", '### coordinator\n> Dilshan: "yes"')], "2026-11-02T09:00:00+11:00"),
    ([QUESTION], None),  # nobody answered
    ([], None),  # only the ticket body asks
    ([QUESTION, comment("dilshan", "yes"), comment("arvex-bot", "### coordinator\nNext: which thumbnail?")], None),
    ([QUESTION, comment("someone", "yes")], None),  # not Dilshan
    ([QUESTION, comment("someone", 'Dilshan: "yes"')], None),  # a forged quote from a non-office login
    ([QUESTION, comment("arvex-bot", "Dilshan: which thumbnail, A or B?")], None),  # a question to him
    ([QUESTION, comment("arvex-bot", "### coordinator\nAsked Dilshan: waiting")], None),  # not a line starting it
])
def test_answered_at_is_dilshans_reply_or_quote_as_the_newest_comment(comments, answered):
    assert hq.answered_at(comments, "dilshan", BOTS) == answered


def test_answered_at_with_no_owner_login_still_reads_the_quote():
    assert hq.answered_at([comment("", "yes")], "") is None
    assert hq.answered_at([comment("arvex-bot", 'Dilshan: "yes"')], "", BOTS) =="2026-11-02T09:00:00+11:00"


def test_replay_a_yes_left_waiting_is_flagged_and_leaves_the_inbox():
    """The 9 Nov mistake: the yes is on the ticket but the label stayed. Fails without #1484."""
    items = hq.inbox_items([issue(20, "inbox: DECIDE"), issue(21), issue(22)],
                           [issue(23, labels=("discuss-later",))])
    comments = {20: [QUESTION, comment("dilshan", "yes")],  # answered, label left on
                21: [QUESTION],  # no answer yet
                22: [QUESTION, comment("dilshan", "yes"), comment("arvex-bot", "### coordinator\nOne more question")]}
    still, answered = hq.split_answered(items, comments, "dilshan", BOTS)
    assert [i["number"] for i in still] == [22, 21, 23]  # the order inbox_items gave
    assert answered == [{"number": 20, "title": "t20", "answered_at": "2026-11-02T09:00:00+11:00"}]


def test_discuss_later_and_unread_tickets_are_never_answered():
    items = hq.inbox_items([], [issue(23, labels=("discuss-later",))]) + hq.inbox_items([issue(24)], [])
    still, answered = hq.split_answered(items, {23: [comment("dilshan", "yes")]}, "dilshan")
    assert [i["number"] for i in still] == [23, 24] and answered == []


def test_main_writes_answered_waiting_and_keeps_it_when_gitea_goes_down(repo, tmp_path, monkeypatch, capsys):
    out = tmp_path / "site" / "hq-extra.json"
    monkeypatch.setattr(sys, "argv", ["hq_data.py", "--out", str(out), "--root", str(repo)])
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq, "gitea_last_runs", lambda: {})
    monkeypatch.setattr(hq, "gitea_issues", lambda label: [issue(3), issue(4)] if label == hq.INBOX_LABEL else [])
    read = []

    def comments(n, timeout=60):
        read.append(n)
        return [QUESTION, comment("dilshan", "yes")] if n == 4 else [QUESTION]
    monkeypatch.setattr(hq, "gitea_comments", comments)
    hq.main()
    good = json.loads(out.read_text(encoding="utf-8"))
    assert [i["number"] for i in good["inbox"]] == [3]  # #4 no longer counts as waiting on him
    assert good["answered_waiting"] == [{"number": 4, "title": "t4", "answered_at": "2026-11-02T09:00:00+11:00"}]
    assert sorted(read) == [3, 4] and "1 inbox items, 1 answered" in capsys.readouterr().out

    for failure in (OSError("timeout"), http.client.IncompleteRead(b"[")):  # a dropped body isn't an OSError
        def one_fails(n, timeout=60, failure=failure):
            if n == 3:
                raise failure
            return comments(n)
        monkeypatch.setattr(hq, "gitea_comments", one_fails)  # one failed comments read fails alone
        hq.main()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert not data.get("inbox_error")
        assert [i["number"] for i in data["inbox"]] == [3] and [a["number"] for a in data["answered_waiting"]] == [4]

    def down(n):
        raise OSError("no Gitea")
    monkeypatch.setattr(hq, "gitea_issues", down)  # the issues read failing is Gitea down: last good list kept
    hq.main()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["inbox_error"] == "OSError"
    assert data["inbox"] == good["inbox"] and data["answered_waiting"] == good["answered_waiting"]


def test_last_good_inbox_from_before_1484_has_no_answered_list(tmp_path):
    old = tmp_path / "hq-extra.json"
    old.write_text(json.dumps({"inbox": [{"number": 1}], "updated_at": "2026-11-02T00:00:00+00:00"}), encoding="utf-8")
    assert hq.last_good_inbox(old) == ([{"number": 1}], "2026-11-02T00:00:00+00:00", [])
    old.write_text(json.dumps({"inbox": [], "updated_at": "x", "answered_waiting": "junk"}), encoding="utf-8")
    assert hq.last_good_inbox(old) == ([], "x", [])


def test_gitea_comments_only_reads_with_the_token(monkeypatch):
    seen = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps([QUESTION, "junk"]).encode()

    def fake_urlopen(req, timeout):
        seen.append((req.get_method(), req.full_url, req.get_header("Authorization"), timeout))
        return Answer()

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq.urllib.request, "urlopen", fake_urlopen)
    assert hq.gitea_comments(7) == [QUESTION]
    assert seen == [("GET", "http://127.0.0.1:3000/api/v1/repos/arvex/ARVEX/issues/7/comments", "token tok", 60)]


def test_comment_reads_share_one_budget_and_unread_tickets_stay_in_the_inbox(monkeypatch, capsys):
    """10x load on a slow Gitea: N reads of up to 60 s each must not outrun the 10-minute refresh."""
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq, "gitea_issues", lambda label: [issue(n) for n in (3, 4, 5, 6)]
                        if label == hq.INBOX_LABEL else [])
    now, reads = [0.0], []

    def slow(n, timeout=60):
        reads.append((n, timeout))
        now[0] += 50  # every read takes 50 s
        return [QUESTION, comment("dilshan", "yes")]
    monkeypatch.setattr(hq, "gitea_comments", slow)
    still, answered = hq.gitea_inbox(clock=lambda: now[0])
    assert reads == [(6, 60), (5, 60), (4, 20)]  # the last read only gets what is left of the 120 s
    assert [a["number"] for a in answered] == [6, 5, 4]
    assert [i["number"] for i in still] == [3]  # answered too, but not read in time: kept waiting on him
    assert "1 tickets kept in the inbox" in capsys.readouterr().out


# ---- USAGE tab (#1168) -----------------------------------------------------------------------------------------
def write_readings(root: Path, rows) -> None:
    path = root / hq.USAGE_READINGS
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"readings": rows}), encoding="utf-8")


def row(pool="all", pct=40, at="2026-11-02T10:00:00+11:00", reset="2026-11-09T10:00:00+11:00"):
    return {"pool": pool, "pct": pct, "at": at, "reset": reset}


def test_no_readings_file_or_a_broken_one_gives_no_pools_and_the_block_still_builds(tmp_path):
    for text in (None, "not json", "[]", '{"readings": 5}', '{"readings": [1, "x", null]}'):
        if text is not None:
            (tmp_path / hq.USAGE_READINGS).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / hq.USAGE_READINGS).write_text(text, encoding="utf-8")
        block = hq.build(now=NOW, root=tmp_path, inbox=[])["usage"]
        assert block["pools"] == {"all": None, "fable": None}  # never a made-up 0%
        assert block["day"] == 1 and block["line"] == list(hq.USAGE_LINE)


def test_bad_rows_are_skipped_and_good_ones_kept(tmp_path):
    write_readings(tmp_path, [row(pct=-1), row(pct=101), row(pct="40"), row(pct=True), row(pool="opus"),
                              row(at="yesterday"), row(at="2026-11-02T10:00:00"), row(pct=44, pool="fable")])
    got = hq.screenshot_readings(tmp_path)
    assert [(r["pool"], r["pct"]) for r in got] == [("fable", 44.0)]


def test_fable_comes_only_from_screenshots_and_the_newest_real_reading_wins(tmp_path):
    write_readings(tmp_path, [row(pct=30, at="2026-11-02T09:00:00+11:00"), row(pct=35, at="2026-11-02T14:00:00+11:00"),
                              row(pool="fable", pct=12.34)])
    usage = hq.build(now=NOW, root=tmp_path, inbox=[])["usage"]
    assert usage["pools"]["all"] == {"pct": 35.0, "source": "screenshot", "read_at": "2026-11-02T14:00+11:00",
                                     "reset_at": "2026-11-09T10:00+11:00", "forecast_at": None}
    assert usage["pools"]["fable"]["pct"] == 12.3 and usage["pools"]["fable"]["source"] == "screenshot"


def watch_state(readings, week_end="2026-11-09T10:00:00+11:00"):
    return {"week_end": week_end, "readings": readings}


def test_the_watch_plan_figure_beats_the_estimate_even_when_the_estimate_is_newer():
    state = watch_state([["2026-11-02T13:00:00+11:00", 33.0, "plan"], ["2026-11-02T15:00:00+11:00", 80.0, "estimate"]])
    got = hq.usage(NOW, [], state)["pools"]["all"]
    assert (got["pct"], got["source"]) == (33.0, "plan")


def test_only_the_estimate_is_labelled_estimate_and_a_newer_screenshot_beats_the_plan():
    est = hq.usage(NOW, [], watch_state([["2026-11-02T15:00:00+11:00", 8.0, "estimate"]]))["pools"]["all"]
    assert (est["pct"], est["source"]) == (8.0, "estimate")
    plan = watch_state([["2026-11-02T13:00:00+11:00", 33.0, "plan"]])
    newer = {"pool": "all", "pct": 41.0, "source": "screenshot", "reset": None,
             "at": datetime(2026, 11, 2, 4, 20, tzinfo=timezone.utc)}  # 3:20 pm, after the plan reading
    assert hq.usage(NOW, [newer], plan)["pools"]["all"]["source"] == "screenshot"


def test_a_reading_from_last_week_or_the_future_is_not_shown():
    old = {"pool": "all", "pct": 90.0, "source": "screenshot", "at": datetime(2026, 11, 1, tzinfo=timezone.utc),
           "reset": datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc)}  # its week reset before NOW
    future = {**old, "at": datetime(2026, 11, 3, tzinfo=timezone.utc), "reset": None}
    assert hq.pool_reading([old, future], NOW) is None


def test_the_watch_forecast_travels_with_the_plan_reading():
    state = watch_state([["2026-11-02T12:00:00+11:00", 20.0, "plan"], ["2026-11-02T14:00:00+11:00", 30.0, "plan"]])
    got = hq.usage(NOW, [], state)["pools"]["all"]
    assert got["forecast_at"] == "2026-11-03T04:00+11:00"  # 5 points an hour from 30%: 14 hours on


@pytest.mark.parametrize("state", [
    {}, {"readings": 3},
    {"readings": [["x", 1, "plan"], [1], None, ["2026-11-02T14:00:00+11:00", "9", "plan"]]},
    {"readings": [["2026-11-02T14:00:00", 9, "plan"]]}])
def test_odd_watch_state_gives_no_all_models_reading(state):
    assert hq.usage(NOW, [], state)["pools"] == {"all": None, "fable": None}


def test_day_job_share_counts_weekdays_so_far_and_stops_at_five():
    assert hq.usage(NOW, [])["day_job"] == {"per_weekday": 2, "weekdays": 1, "total": 2}  # Mon 3:25 pm: day 1
    saturday = datetime(2026, 11, 6, 23, 30, tzinfo=timezone.utc)  # Sat 10:30 am: day 6
    assert hq.usage(saturday, [])["day_job"]["total"] == 10
    assert hq.usage(saturday, [])["office_per_day"] == {"weekday": 11, "Sat": 16, "Sun": 15}


def test_main_survives_gitea_being_down_for_the_usage_state(tmp_path, monkeypatch):
    def down(*_a, **_k):
        raise OSError("no gitea")

    monkeypatch.setattr(hq, "gitea_issues", down)
    monkeypatch.setattr(hq, "gitea_last_runs", down)
    out = tmp_path / "out" / "hq-extra.json"
    monkeypatch.setattr(sys, "argv", ["hq_data", "--out", str(out), "--root", str(tmp_path)])
    hq.main()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["usage"]["pools"] == {"all": None, "fable": None}


def _watch_body(pct):
    state = json.dumps({"week_end": "2026-11-09T10:00:00+11:00",
                        "readings": [["2026-11-02T13:00:00+11:00", pct, "plan"]]})
    return f"{hq.usage_watch.MARKER}\n<!-- usage-watch-state: {state} -->"


def _serve_comments(monkeypatch, pages):
    """Answer the comments calls with `pages` (page 1 first); the issues call is stubbed."""
    class Answer:
        def __init__(self, items):
            self.items = items

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self.items).encode()

    monkeypatch.setenv("GITEA_URL", "http://127.0.0.1:3000/")
    monkeypatch.setenv("GITEA_TOKEN", "tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "arvex/ARVEX")
    monkeypatch.setattr(hq, "gitea_issues", lambda label: [issue(7)])

    def fake(req, timeout):
        page = int(req.full_url.rsplit("page=", 1)[1])
        return Answer(pages[page - 1] if page <= len(pages) else [])

    monkeypatch.setattr(hq.urllib.request, "urlopen", fake)


def test_the_state_comment_must_come_from_an_office_account(monkeypatch):
    bot = sorted(hq.usage_watch.BOTS)[0]
    _serve_comments(monkeypatch, [[{"body": _watch_body(30.0), "user": {"login": bot}},
                                   {"body": _watch_body(10.0), "user": {"login": "someone-else"}},
                                   {"body": _watch_body(5.0)}]])
    assert hq.gitea_usage_state()["readings"][0][1] == 30.0
    _serve_comments(monkeypatch, [[{"body": _watch_body(10.0), "user": {"login": "someone-else"}}]])
    assert hq.gitea_usage_state() is None


def test_the_state_comment_is_found_past_the_first_page_of_comments(monkeypatch):
    bot = sorted(hq.usage_watch.BOTS)[0]
    filler = {"body": "chatter", "user": {"login": bot}}
    _serve_comments(monkeypatch, [[filler] * 50, [{"body": _watch_body(42.0), "user": {"login": bot}}]])
    assert hq.gitea_usage_state()["readings"][0][1] == 42.0
