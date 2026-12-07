"""ARVEX's training set for the persona model (#37): built from the daily log, cleaned again, local only."""

import json
import sqlite3

from arvex.brain.fallbacks import SAID_CLAUDE_DOWN
from arvex.training_set import (
    DAYS_FILE,
    EVAL_FILE,
    TRAIN_FILE,
    build,
    forget,
    main,
    read_rows,
    report,
    training_dir,
    write,
)

ROWS = [
    ("what's a good name for a cat?", "How about Biscuit, or Pixel if it's a techy cat.", "[]"),
    ("turn on the PS5 lights", "Done, the PS5 lights are on.", '["lights"]'),
    ("tell me a joke about Melbourne", SAID_CLAUDE_DOWN + "Why did the tram stop?", "[]"),
    ("hi", "Hello.", "[]"),
    ("my password is hunter2 for the router", "Noted.", "[]"),
    ("What's a good name for a cat?", "Maybe Miso.", "[]"),
    ("email me at someone@example.com about the build please", "I'll remember to tell you when it's done.", "[]"),
] + [(f"give me fact number {n} about Sri Lanka", f"Fact {n}: tea grows in the hills of Nuwara Eliya.", "[]")
     for n in range(30)]


def test_only_clean_brain_chats_are_kept_and_each_drop_has_a_reason():
    train, evals, counts = build(ROWS, "Dilshan")
    kept = train + evals
    users = [r["messages"][1]["content"] for r in kept]
    assert "what's a good name for a cat?" in users
    assert counts["used a tool"] == 1 and counts["a fallback line"] == 1 and counts["too short"] >= 1
    assert counts["a repeat"] == 1  # the same question again, in another case
    assert not any("hunter2" in json.dumps(r) or "someone@example.com" in json.dumps(r) for r in kept)
    assert counts["kept"] == len(kept) == 1 + 30 + 1  # the email one is kept, with the address masked
    assert any("email me at" in u and "@" not in u.split("at ", 1)[1].split()[0] for u in users)


def test_records_are_chat_shaped_with_the_local_persona():
    train, evals, _ = build(ROWS, "Dilshan")
    record = (train + evals)[0]
    roles = [m["role"] for m in record["messages"]]
    assert roles == ["system", "user", "assistant"] and "Dilshan" in record["messages"][0]["content"]


def test_about_one_in_ten_goes_to_evaluation_the_same_way_every_time():
    first = build(ROWS, "Dilshan")
    again = build(ROWS, "Dilshan")
    assert first[1] == again[1] and 1 <= len(first[1]) <= 8 and len(first[0]) > len(first[1])


def test_files_and_report(tmp_path):
    train, evals, counts = build(ROWS, "Dilshan")
    write(tmp_path / "training", train, evals)
    lines = (tmp_path / "training" / TRAIN_FILE).read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(train) and json.loads(lines[0])["messages"]
    assert (tmp_path / "training" / EVAL_FILE).exists()
    assert report(counts, None).startswith(f"Kept {counts['kept']} chats (dry run")


def daylog_db(path, extra=()):
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("CREATE TABLE daylog (id INTEGER PRIMARY KEY, at TEXT, day TEXT, source TEXT, user_text TEXT, "
                     "reply_text TEXT, tools TEXT)")
        conn.executemany("INSERT INTO daylog (at, day, source, user_text, reply_text, tools) VALUES (?,?,?,?,?,?)",
                         [("t", "2026-11-02", "voice", u, r, t) for u, r, t in ROWS] + list(extra))
    conn.close()


def use_db(monkeypatch, db):
    settings = type("S", (), {"db_path": db, "user_name": "Dilshan"})()
    monkeypatch.setattr("arvex.config.Settings.from_env", classmethod(lambda cls, env_file=None: settings))


def test_reads_the_daily_log_read_only(tmp_path):
    assert read_rows(tmp_path / "missing.db") == []
    db = tmp_path / "arvex.db"
    sqlite3.connect(db).close()
    assert read_rows(db) == []  # no daylog table yet
    db.unlink()
    daylog_db(db)
    assert read_rows(db)[0] == ("2026-11-02", *ROWS[0])


def test_a_path_with_uri_characters_still_opens(tmp_path):
    db = tmp_path / "chats #1 100%" / "arvex.db"
    db.parent.mkdir()
    daylog_db(db)
    assert len(read_rows(db)) == len(ROWS)


def test_only_owner_turns_are_read(tmp_path):
    db = tmp_path / "arvex.db"
    secret = "the guest asked about the spare key under the mat"
    daylog_db(db, [("t", "2026-11-03", source, secret, "It's a good hiding place, they say.", "[]")
                   for source in ("guest", "internal", "overheard")])
    assert not any(secret in r[1] for r in read_rows(db))
    assert {r[0] for r in read_rows(db)} == {"2026-11-02"}


def test_the_command_writes_next_to_the_database(tmp_path, monkeypatch, capsys):
    db = tmp_path / "data" / "arvex.db"
    db.parent.mkdir()
    daylog_db(db)
    use_db(monkeypatch, db)
    out = tmp_path / "data" / "training"
    assert main(["--dry-run"]) == 0 and not out.exists()
    assert main([]) == 0 and (out / TRAIN_FILE).exists()
    assert json.loads((out / DAYS_FILE).read_text(encoding="utf-8")) == ["2026-11-02"]
    assert (out / ".gitignore").read_text(encoding="utf-8") == "*\n"  # ignored even outside data/
    printed = capsys.readouterr().out
    assert "Kept" in printed and "never upload" in printed


def test_an_unreadable_log_fails_and_keeps_the_last_set(tmp_path, monkeypatch, capsys):
    db = tmp_path / "data" / "arvex.db"
    db.parent.mkdir()
    daylog_db(db)
    use_db(monkeypatch, db)
    assert main([]) == 0
    good = (tmp_path / "data" / "training" / TRAIN_FILE).read_text(encoding="utf-8")
    db.write_bytes(b"not a database, " * 64)  # stands in for locked or unreadable: any error but "no table"
    assert main([]) == 1
    assert (tmp_path / "data" / "training" / TRAIN_FILE).read_text(encoding="utf-8") == good
    assert "Nothing was written" in capsys.readouterr().err


def built(tmp_path, days):
    db = tmp_path / "arvex.db"
    write(training_dir(db), [{"messages": []}], [], days)
    return db, training_dir(db)


def test_forgetting_a_day_deletes_the_set_only_if_it_holds_that_day(tmp_path):
    db, out = built(tmp_path, ["2026-11-02", "2026-11-04"])
    assert not forget(db, day="2026-11-03") and (out / TRAIN_FILE).exists()
    assert forget(db, day="2026-11-04")
    assert not any((out / n).exists() for n in (TRAIN_FILE, EVAL_FILE, DAYS_FILE))
    assert not forget(db)  # nothing left to delete


def test_expiry_deletes_the_set_if_it_holds_an_older_day(tmp_path):
    db, out = built(tmp_path, ["2026-11-02"])
    assert not forget(db, before="2026-11-02") and (out / TRAIN_FILE).exists()
    assert forget(db, before="2026-11-03") and not (out / TRAIN_FILE).exists()


def test_wiping_or_an_unreadable_day_list_deletes_the_set(tmp_path):
    db, out = built(tmp_path, ["2026-11-02"])
    assert forget(db) and not (out / TRAIN_FILE).exists()
    db, out = built(tmp_path, ["2026-11-02"])
    (out / DAYS_FILE).write_text("{broken", encoding="utf-8")
    assert forget(db, day="2026-01-01") and not (out / TRAIN_FILE).exists()
