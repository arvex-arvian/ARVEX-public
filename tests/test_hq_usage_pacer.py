"""HQ USAGE tab's pacer card (#2289): reading, target, gap, source, time and step, or why the pacer is off."""

from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

HQ = Path(__file__).resolve().parents[1] / "dashboard" / "hq"


@lru_cache(maxsize=1)
def _cards() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("hq_usage_pacer_harness.js")
    done = subprocess.run([node, str(harness), str(HQ)], capture_output=True, text=True, encoding="utf-8",
                          timeout=30, check=True)
    return json.loads(done.stdout)


def test_the_card_shows_reading_target_gap_source_time_and_step():
    html = _cards()["on"]
    assert "Usage pacer" in html and "ON · step 0 · plan reading, Thu 3 Dec, 11:11 am" in html
    assert "<b>35.5%</b><span>READING</span>" in html and "<b>40.1%</b><span>TARGET NOW</span>" in html
    assert "<b>4.6 behind</b><span>GAP (POINTS)</span>" in html
    assert "Straight line to 98% at Mon 7 Dec, 10:00 am Melbourne time, from 18.0% at Wed 2 Dec, 12:00 am." in html
    assert "<b>2.5 ahead</b>" in _cards()["ahead"]


def test_the_card_says_why_the_pacer_is_off_and_shows_no_reading_or_gap():
    html = _cards()["off"]
    assert "OFF · step 0" in html and "pacer off: no real reading since 03 Dec 09:59" in html
    assert "<b>—</b><span>READING</span>" in html and "<b>40.1%</b><span>TARGET NOW</span>" in html
    assert "<b>—</b><span>GAP</span>" in html and "behind" not in html
    assert "OFF · step 0" in _cards()["odd"]  # a reading that isn't a plain number is never shown as on


def test_no_pacer_block_says_so_and_never_blanks_the_tab():
    assert "No pacer data yet" in _cards()["missing"] and "No pacer data yet" in _cards()["noBlock"]


def test_the_card_never_lets_data_into_the_page_as_markup():
    for name in ("hostile", "hostileOn"):
        html = _cards()[name]
        for bad in ("<img", "<script", "<b>&", "<i>", "<u>", "<s>"):
            assert bad not in html, (name, bad)
    assert "&lt;img src=x onerror=alert(1)&gt;" in _cards()["hostile"]
    assert "OFF · step ?" in _cards()["hostile"] and "ON · step 0 · ? reading, —" in _cards()["hostileOn"]


def test_the_card_shows_the_ladder_step_and_the_guard_holding_it():
    # step 2 is honest: PRIVATE's runners can't be reached, so it changes nothing (#2289, PR 2b)
    assert "ON · step 2 (PRIVATE not wired) · plan reading" in _cards()["step2"]
    assert "ON · step 3 · plan reading" in _cards()["step3"]  # step 3 opens DILSHAN's runners: no "comes later"
    assert "ON · step 1 · held by disk watch (the boost isn't held by it yet) · plan reading" in _cards()["held"]
    assert all("PR 2b" not in html for html in _cards().values())
    assert "ON · step ? · plan reading" in _cards()["noStep"]  # the round hasn't written its step lately
    odd = _cards()["oddGuard"]  # only known guard names, never data from the file
    assert "held by" not in odd and "&lt;img" not in odd and "<img" not in odd
