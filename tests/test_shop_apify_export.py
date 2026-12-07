"""Apify earnings from the Analytics export (#1250): the newest file wins, anything odd fails closed. tmp_path only."""

import datetime as dt
import logging
import os
import shutil
import threading
from pathlib import Path

import pytest

from arvex.shop import apify as ap

FIXTURE = Path(__file__).parent / "fixtures" / "apify_export.csv"
TODAY = dt.date(2026, 11, 1)  # October isn't final until the 14th of November
HEADER = "Date,Revenue (USD),Platform cost (USD)\n"


def save(folder, name, text, mtime=None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def reader(folder, today=TODAY, whole_month=False):
    return ap.ExportFile(folder, today=lambda: today, whole_month=whole_month)


def on(day):
    """A file time (local) at noon on `day`."""
    return dt.datetime(day.year, day.month, day.day, 12).timestamp()


# --- the documented shape ---


async def test_the_fixture_sums_the_month_with_the_same_net_formula(tmp_path):
    shutil.copy(FIXTURE, tmp_path / "analytics.csv")
    # October: $10.00 + $1,005.50 revenue, less 20%, less $0.75 platform cost = $811.65.
    assert await reader(tmp_path).month("2026-10") == ap.MonthEarnings("2026-10", 81165, False)
    assert await reader(tmp_path).month("2026-09") == ap.MonthEarnings("2026-09", 150, True)
    final = reader(tmp_path, today=dt.date(2026, 11, 14))
    assert (await final.month("2026-10")).final  # the same 14th rule as before


def test_month_rows_header_case_and_an_excel_bom_are_fine():
    text = "﻿month,PLATFORM COST,revenue\n2026-10,1.00,5\n"
    assert ap.parse_export(text, "2026-10", TODAY) == ap.MonthEarnings("2026-10", 300, False)


def test_a_month_with_rows_that_add_to_nothing_is_a_real_zero():
    assert ap.parse_export(HEADER + "2026-10-03,0,0\n", "2026-10", TODAY).net_cents == 0


async def test_the_newest_file_wins(tmp_path):
    save(tmp_path, "new.csv", HEADER + "2026-10-01,5.00,0\n", mtime=2_000_000_000)
    save(tmp_path, "old.csv", HEADER + "2026-10-01,99.00,0\n", mtime=1_000_000_000)
    save(tmp_path, "~$new.csv", "an Excel lock file", mtime=2_100_000_000)
    save(tmp_path, ".hidden", "not an export", mtime=2_100_000_000)
    assert (await reader(tmp_path).month("2026-10")).net_cents == 400


async def test_only_csv_files_count_so_a_newer_other_file_never_hides_the_export(tmp_path):
    save(tmp_path, "analytics.CSV", HEADER + "2026-10-01,5.00,0\n", mtime=1_000_000_000)
    for name in ("desktop.ini", "Thumbs.db", "analytics.xlsx", "analytics.json"):
        save(tmp_path, name, "not the export", mtime=2_000_000_000)
    assert (await reader(tmp_path).month("2026-10")).net_cents == 400
    (tmp_path / "analytics.CSV").unlink()
    with pytest.raises(ap.NotConnected):  # an .xlsx alone is no export ARVEX can read
        await reader(tmp_path).month("2026-10")


async def test_an_export_saved_again_by_excel_as_cp1252_is_read(tmp_path):
    text = "Date,Actor,Revenue (USD),Platform cost (USD)\n2026-10-01,café checker,5.00,0\n"
    (tmp_path / "analytics.csv").write_bytes(text.encode("cp1252"))
    assert (await reader(tmp_path).month("2026-10")).net_cents == 400


# --- an export saved before the month ended holds only part of it ---


async def test_an_export_saved_inside_the_month_is_never_final(tmp_path):
    save(tmp_path, "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 10, 15)))
    late = reader(tmp_path, today=dt.date(2026, 11, 20))  # past the 14th, but the file has only half of October
    assert await late.month("2026-10") == ap.MonthEarnings("2026-10", 800, False)
    save(tmp_path, "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 11, 14)))
    assert (await late.month("2026-10")).final  # saved on the 14th: the invoice was out


async def test_the_whole_month_reader_treats_a_part_month_export_as_none(tmp_path):
    save(tmp_path, "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 10, 31)))
    with pytest.raises(ap.NotConnected, match="before 2026-10 ended"):
        await reader(tmp_path, whole_month=True).month("2026-10")
    save(tmp_path, "analytics.csv", HEADER + "2026-10-01,10,0\n", mtime=on(dt.date(2026, 11, 1)))
    assert (await reader(tmp_path, whole_month=True).month("2026-10")).net_cents == 800


# --- no export at all: not connected ---


async def test_no_folder_or_an_empty_folder_is_not_connected(tmp_path):
    with pytest.raises(ap.NotConnected):
        await reader(tmp_path / "apify").month("2026-10")
    (tmp_path / "apify" / "sub").mkdir(parents=True)  # a folder in it is not an export either
    with pytest.raises(ap.NotConnected):
        await reader(tmp_path / "apify").month("2026-10")


# --- an export that can't be read: unavailable, never $0 or a guess ---


@pytest.mark.parametrize("text", [
    "",  # empty file
    "Date,Revenue (USD)\n2026-10-01,5\n",  # no platform cost column
    "Date,Revenue,Revenue (USD),Platform cost\n2026-10-01,5,5,0\n",  # two revenue columns
    '{"data": {"revenueUsd": 5}}',  # JSON, an unknown shape
    HEADER + "1 Oct 2026,5,0\n",  # a date we don't read
    HEADER + "2026-13-01,5,0\n",  # no such month
    HEADER + "2026-10-01,five,0\n",  # an amount that isn't a number
    HEADER + "2026-10-01,-5,0\n",  # a negative amount
    HEADER + "2026-10-01,nan,0\n",
    HEADER + "2026-10-01,5\n",  # a short row
    HEADER + "2026-09-01,oops,0\n2026-10-01,5,0\n",  # a broken row in another month still breaks the file
])
def test_an_odd_export_fails_closed(text):
    with pytest.raises(ap.EarningsUnavailable) as raised:
        ap.parse_export(text, "2026-10", TODAY)
    assert not isinstance(raised.value, ap.NotConnected)


async def test_a_month_the_export_does_not_have_is_unavailable_not_zero(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    shutil.copy(FIXTURE, tmp_path / "analytics.csv")
    with pytest.raises(ap.MonthNotInExport, match="no row for 2026-08") as raised:
        await reader(tmp_path).month("2026-08")
    assert isinstance(raised.value, ap.EarningsUnavailable) and not isinstance(raised.value, ap.NotConnected)
    assert "not understood" in caplog.text and "$" not in caplog.text  # the reason, never an amount


async def test_a_file_that_is_not_text_or_too_big_is_unavailable(tmp_path, monkeypatch):
    (tmp_path / "analytics.csv").write_bytes(b"PK\x03\x04\x81\xff\xfe\x00")  # a workbook saved as .csv
    with pytest.raises(ap.EarningsUnavailable) as raised:
        await reader(tmp_path).month("2026-10")
    assert not isinstance(raised.value, ap.NotConnected)
    (tmp_path / "analytics.csv").unlink()
    save(tmp_path, "big.csv", HEADER + "2026-10-01,5,0\n", mtime=2_000_000_000)
    monkeypatch.setattr("arvex.shop.apify_export.MAX_BYTES", 10)
    with pytest.raises(ap.EarningsUnavailable, match="too big"):
        await reader(tmp_path).month("2026-10")


async def test_a_read_that_hangs_answers_in_time(tmp_path, monkeypatch):
    gate = threading.Event()

    def stuck(self, ym):
        gate.wait(10)  # a stuck network drive, until the test lets go
        raise ap.EarningsUnavailable("too late")

    monkeypatch.setattr(ap.ExportFile, "read_month", stuck)
    with pytest.raises(ap.EarningsUnavailable, match="too long"):
        await ap.ExportFile(tmp_path, timeout=0.01).month("2026-10")
    gate.set()


async def test_a_bad_month_is_a_programming_error(tmp_path):
    with pytest.raises(ValueError):
        await reader(tmp_path).month("2026-1")
