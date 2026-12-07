"""scripts/office_cards.py (#1183): the five real HQ cards, built from local files only."""

import importlib.util
import json
import time as clock
from datetime import datetime, timezone
from pathlib import Path

import pytest

from arvex.youtube.channels import CHANNELS

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "office_cards.py"
spec = importlib.util.spec_from_file_location("office_cards", SCRIPT)
oc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oc)

NOW = datetime(2026, 11, 2, 1, 0, tzinfo=timezone.utc)  # Mon 2 Nov, 12:00 in Melbourne
PRIVATE = ["buyer@example.com", "hunter2-token", "Acme Client Pty", "bsb-123-456", "https://fiverr.com/secretuser",
           "secretuser"]


def put(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def lines(*items: dict) -> str:
    return "".join(json.dumps(i) + "\n" for i in items)


def ledger_row(date: str, cents: int, **extra) -> dict:
    return {"date": date, "net_cents": cents, "currency": "AUD", "platform": "Fiverr", "email": PRIVATE[0],
            "buyer": PRIVATE[2], "payout": PRIVATE[3], "token": PRIVATE[1], "url": PRIVATE[4],
            "username": PRIVATE[5], **extra}


def test_earnings_totals_in_the_ledger_currency_and_nothing_private(tmp_path):
    put(tmp_path, "data/earnings/ledger.jsonl", lines(
        ledger_row("2026-09-15", 5000), ledger_row("2026-11-01", 12050), ledger_row("2026-11-02", 1000)))
    card = oc.earnings(tmp_path, NOW)
    assert (card["status"], card["v1"], card["v2"]) == ("MEASURED", "A$180.50", "A$130.50")
    assert card["spark"] == [0, 0, 0, 50.0, 0, 130.5]
    assert card["updated_at"] == "2026-11-02T00:00:00+00:00"
    blob = json.dumps(oc.build(tmp_path, NOW))
    assert not [p for p in PRIVATE if p in blob]
    assert "ledger" in card["source"] and "Fiverr" not in blob


def test_empty_ledger_is_zero_and_measured(tmp_path):
    put(tmp_path, "data/earnings/ledger.jsonl", "")
    card = oc.earnings(tmp_path, NOW)
    assert (card["status"], card["v1"], card["v2"]) == ("MEASURED", "US$0", "US$0")


def test_gumroad_sales_are_used_only_when_there_is_no_ledger_and_never_added_to_it(tmp_path):
    sale = {"id": "s1", "date": "2026-11-01", "product_id": "p", "product": "Kit", "price_cents": 2900,
            "fee_cents": 340, "net_cents": 2560, "discover": False}
    put(tmp_path, "data/shop/sales.jsonl", lines(sale))
    put(tmp_path, "data/shop/sales-sync.json", json.dumps({"synced_at": "2026-11-02T00:30:00+00:00"}))
    card = oc.earnings(tmp_path, NOW)
    assert (card["v1"], card["updated_at"]) == ("US$25.60", "2026-11-02T00:30:00+00:00")
    put(tmp_path, "data/earnings/ledger.jsonl", lines(ledger_row("2026-11-01", 100)))
    assert oc.earnings(tmp_path, NOW)["v1"] == "A$1"


def test_a_torn_or_odd_ledger_line_is_skipped(tmp_path):
    put(tmp_path, "data/earnings/ledger.jsonl",
        '{"date": "2026-11-01", "net_cents": 500, "currency": "USD"}\n{torn\n'
        + lines({"date": "nope", "net_cents": 5}, {"date": "2026-11-01", "net_cents": True},
                {"date": "2026-11-01", "net_cents": 5, "currency": "<b>"}))
    assert oc.earnings(tmp_path, NOW)["v1"] == "US$5"


def test_missing_sources_leave_only_that_card_out(tmp_path):
    put(tmp_path, "docs/earning/platforms.json", json.dumps([{"name": "Fiverr", "status": "live"}]))
    out = oc.build(tmp_path, NOW)
    assert list(out["cards"]) == ["CALENDAR", "ACCOUNTS"]  # the week plan needs no file
    assert out["version"] == 1


def test_broken_source_files_do_not_crash(tmp_path):
    put(tmp_path, "docs/earning/platforms.json", "{not json")
    put(tmp_path, "data/earnings/ledger.jsonl", "\x00\x01 garbage\n")
    put(tmp_path, "data/youtube/shorts/uploaded.jsonl", "[1, 2]\n{oops\n")
    cards = oc.build(tmp_path, NOW)["cards"]
    assert "ACCOUNTS" not in cards and "REPORTS" not in cards


def test_videos_count_next_and_last_per_channel(tmp_path):
    put(tmp_path, "data/youtube/shorts/uploaded.jsonl", lines(
        {"channel": "revo", "publish_at": "2026-10-30T00:00:00+00:00", "slot": "A"},
        {"channel": "nova", "publish_at": "2026-11-01T00:00:00Z"},
        {"channel": "nova", "publish_at": "2026-11-03T00:00:00Z"},
        {"channel": "ghost", "publish_at": "2026-11-03T00:00:00Z"}))
    card = oc.videos(tmp_path, NOW)
    assert card["v1"] == "2" and card["v2"] == "NOVA TUE 11:00"
    assert card["text"].startswith("Nova 1 · Byte 0 · Revo 1 published.") and "Nova 1 h ago" not in card["text"]
    assert "Nova 25 h ago" in card["text"]
    assert card["spark"][-1] == 0 and sum(card["spark"]) == 2


def test_calendar_follows_the_week_plan_in_melbourne_time(tmp_path):
    card = oc.calendar(tmp_path, NOW)  # Mon 12:00: Revo's 11:00 has passed, so Nova on Tue 11:00 is next
    assert card["text"] == "Next post: Nova, Tue 11:00 Melbourne time."
    assert (card["v1"], card["v2"], card["at"]) == ("00", "23H 00M", "2026-11-03T00:00:00+00:00")
    assert len(card["spark"]) == 7 and card["spark"][1] == 1


def test_calendar_alternates_revo_slots_and_lets_a_booked_upload_win(tmp_path):
    put(tmp_path, "data/youtube/shorts/uploaded.jsonl",
        lines({"channel": "revo", "publish_at": "2026-10-30T00:00:00Z", "slot": "A"}))
    assert oc.calendar(tmp_path, NOW)["at"] == "2026-11-02T07:00:00+00:00"  # B follows A
    put(tmp_path, "data/youtube/shorts/uploaded.jsonl",
        lines({"channel": "revo", "publish_at": "2026-11-02T04:30:00Z", "slot": "B"}))
    assert oc.calendar(tmp_path, NOW)["at"] == "2026-11-02T04:30:00+00:00"  # booked, 15:30 local


def test_calendar_week_plan_is_held_by_the_channels_table():
    days = {c.id: c.post_days for c in CHANNELS}
    assert days == {"nova": (1, 4), "byte": (2, 5), "revo": (0, 3)}


def test_calendar_needs_time_zone_data(monkeypatch, tmp_path):
    monkeypatch.setattr(oc, "TIMEZONE", "Not/AZone")
    assert "CALENDAR" not in oc.build(tmp_path, NOW)["cards"]


def test_reports_count_newest_and_link(tmp_path):
    for name in ("2026-10-28-am-arvex-report.md", "2026-10-28-pm-arvex-report.md", "2026-10-29-arvex-report.md",
                 "2026-10-29-arvex-report.html", "README.txt"):
        put(tmp_path, f"dilshans-requests/daily-reports/{name}", "x")
    card = oc.reports(tmp_path, NOW, "https://code.example/", "arvex/ARVEX")
    assert (card["v1"], card["v2"]) == ("03", "10-29")
    assert card["link"] == ("https://code.example/arvex/ARVEX/src/branch/main/"
                            "dilshans-requests/daily-reports/2026-10-29-arvex-report.md")
    assert oc.reports(tmp_path, NOW)["link"] is None


def test_reports_folder_without_reports_is_left_out(tmp_path):
    put(tmp_path, "dilshans-requests/daily-reports/notes.txt", "x")
    assert "REPORTS" not in oc.build(tmp_path, NOW)["cards"]


def test_accounts_write_only_names_and_status(tmp_path):
    put(tmp_path, "docs/earning/platforms.json", json.dumps([
        {"name": "Fiverr", "status": "live", "since": "2026-10-27", "email": PRIVATE[0], "login": PRIVATE[5],
         "profile": PRIVATE[4]},
        {"name": "Gumroad<script>", "status": "live", "since": "2026-10-28"},
        {"name": "Payhip", "status": "in_progress"},
        {"name": "Bad", "status": "weird"}, "junk"]))
    card = oc.accounts(tmp_path, NOW)
    assert (card["v1"], card["v2"], card["spark"]) == ("2", "1 TO GO", [1, 2])
    assert card["text"] == "Live: Fiverr, Gumroadscript."
    blob = json.dumps(oc.build(tmp_path, NOW))
    assert not [p for p in PRIVATE if p in blob] and "<" not in blob


def test_every_card_has_the_fields_the_page_needs(tmp_path):
    put(tmp_path, "data/earnings/ledger.jsonl", "")
    put(tmp_path, "data/youtube/shorts/uploaded.jsonl",
        lines({"channel": "byte", "publish_at": "2026-11-01T00:00:00Z"}))
    put(tmp_path, "docs/earning/platforms.json", json.dumps([{"name": "Fiverr", "status": "live"}]))
    put(tmp_path, "dilshans-requests/daily-reports/2026-10-29-arvex-report.md", "x")
    cards = oc.build(tmp_path, NOW)["cards"]
    assert list(cards) == ["EARNINGS", "VIDEOS", "CALENDAR", "REPORTS", "ACCOUNTS"]
    for card in cards.values():
        assert {"status", "text", "v1", "v2", "l1", "l2", "spark", "updated_at", "source", "link"} <= card.keys()
        assert datetime.fromisoformat(card["updated_at"]).tzinfo is not None
        assert all(isinstance(n, (int, float)) for n in card["spark"])


def test_main_writes_the_file_atomically_and_fast(tmp_path):
    put(tmp_path, "data/earnings/ledger.jsonl", "")
    out = tmp_path / "www" / "office" / "cards.json"
    started = clock.monotonic()
    assert oc.main(["--root", str(tmp_path), "--out", str(out)]) == 0
    assert clock.monotonic() - started < 5
    assert json.loads(out.read_text(encoding="utf-8"))["cards"]["EARNINGS"]["v1"] == "US$0"
    assert not out.with_name("cards.json.tmp").exists()


@pytest.mark.parametrize("name", ["requests", "urllib", "socket", "anthropic", "aiohttp"])
def test_the_script_makes_no_network_or_claude_calls(name):
    text = SCRIPT.read_text(encoding="utf-8")
    assert f"import {name}" not in text and f"from {name}" not in text
