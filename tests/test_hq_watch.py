"""HQ's WATCH tab and the standalone bug watch page (#1372): one renderer, so the same sections and numbers on both."""

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.hq_files import hq_js

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"

SECTIONS = ["state", "health", "vitals", "money", "speed", "hearing", "deep", "problems"]
# every tile and chart of the hand-made /office/bugs/ page this replaced: none may go missing from either page
TILES = {"ARVEX", "Face", "Phone app", "Echo cancelling", "Memory free", "CPU", "Credit left", "Spent today",
         "Spent this month", "Per answer", "Usual wait", "Hearing your words", "Thinking", "Longest wait today",
         "Answers today", "&quot;Did you mean…?&quot; rate", "Sureness when it asked", "Your answers",
         "Room noise (mic)", "Speech model"}
CHARTS = {"c-vitals", "c-money", "c-turns", "c-cache", "c-conf", "c-barge", "c-voice", "d-hist", "d-hour", "d-wait",
          "d-cost", "d-conf", "d-prob", "kinds", "tickets", "events"}


@functools.cache  # the harness output is the same for every test: run it once
def _pages() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("hq_watch_harness.js")
    done = subprocess.run([node, str(harness), str(HQ)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def _parts(html: str) -> dict:
    """What a page is made of: its sections, tiles and charts, in order."""
    return {name: re.findall(rf'data-{name}="([^"]*)"', html) for name in ("section", "tile", "chart")}


def _drift(hq: str, page: str) -> list[str]:
    """Each section, tile or chart that exists on one page and not the other, then any difference left in the text."""
    a, b = _parts(hq), _parts(page)
    gaps = [f"{name} {item}: {where}" for name in a for item, where in
            [(i, "not on the standalone page") for i in a[name] if i not in b[name]]
            + [(i, "not on WATCH") for i in b[name] if i not in a[name]]]
    return gaps or ([] if hq == page else ["same parts, different text or numbers"])


@pytest.mark.parametrize("case", ["live", "oldTickets", "noFeed", "empty", "noTextTime", "noTextTimeAll",
                                  "noStateToday"])
def test_watch_and_the_standalone_page_are_the_same(case):
    both = _pages()[case]
    assert _drift(both["hq"], both["page"]) == []


def test_nothing_from_the_old_standalone_page_went_missing():
    for side in ("hq", "page"):
        parts = _parts(_pages()["live"][side])
        assert parts["section"] == SECTIONS, side
        assert set(parts["tile"]) == TILES, side
        assert set(parts["chart"]) == CHARTS, side


def test_the_guard_sees_a_section_missing_from_either_page():
    html = _pages()["live"]["hq"]
    money = re.search(r'<section data-section="money">.*?</section>', html, re.S).group(0)
    assert "section money: not on the standalone page" in _drift(html, html.replace(money, ""))
    assert "section money: not on WATCH" in _drift(html.replace(money, ""), html)
    assert "tile Spent today: not on WATCH" in _drift(html.replace('data-tile="Spent today"', ""), html)
    assert _drift(html, html.replace("US$0.120", "US$0.12")) == ["same parts, different text or numbers"]


def test_neither_page_has_a_section_of_its_own():
    # a section written straight into a page, outside hq-watch.js, wouldn't reach the other one
    page = (HQ / "bug-watch-full.html").read_text(encoding="utf-8")
    hq = hq_js()
    for text in (page, hq):
        for own in ("data-section", "data-tile", "data-chart", 'class="bw-'):
            assert own not in text, own
    index = (HQ / "index.html").read_text(encoding="utf-8")
    for html in (page, index):
        assert 'src="hq-watch.js"' in html and 'href="hq-watch.css"' in html
    assert index.index('src="hq-watch.js"') < index.index('src="hq.js"')


def test_both_pages_show_the_bug_watch_first_and_the_office_health_check_under_it():
    # #1527 put the health check on WATCH. 12 Nov: on a phone its tall frame filled the screen and caught the scroll,
    # so Dilshan couldn't reach the bug watch under it. The bug watch comes first now, the health check after it.
    for side in ("hq", "page"):
        html = _pages()["live"][side]
        frame = re.search(r"<iframe [^>]*>", html).group(0)
        assert 'src="../office/guards.html"' in frame and 'title="Office health check"' in frame, side
        assert 'loading="lazy"' in frame, side  # the browser can wait until WATCH is open
        assert html.index("<h2>ARVEX bug watch</h2>") < html.index("<h2>Office health check</h2>") < html.index(frame)
        assert html.startswith('<div class="bw"><div class="bw-main"><h2>ARVEX bug watch</h2>'), side


def test_the_health_frame_is_shorter_on_a_phone():
    css = (Path(__file__).parents[1] / "dashboard" / "hq" / "hq-watch.css").read_text(encoding="utf-8")
    phone = re.search(r"@media \(max-width:(\d+)px\)\{\.bw-health\{height:(\d+)px\}\}", css)
    assert phone and int(phone.group(1)) >= 600 and int(phone.group(2)) <= 480  # room left to scroll the page


def test_a_second_render_keeps_the_health_frame():
    # HQ renders WATCH every minute: a new frame loaded the page again and lost the 7 days Dilshan picked in it
    kept = _pages()["keep"]
    assert kept == {"writes": 1, "sameFrame": True, "rebuilt": True}


def test_both_pages_read_the_same_feed_files():
    page = (HQ / "bug-watch-full.html").read_text(encoding="utf-8")
    hq = hq_js()
    for url in ("../office/bugs/events.json", "../office/bugs/tickets.json"):
        assert f'"{url}"' in page and f'"{url}"' in hq
    assert '"../office/data.json"' in page and '"../office/data.json"' in hq  # the open bug tickets


def test_the_retire_step_names_the_real_old_page():
    # the one step that retires /office/bugs/: a stray control byte there once made it point at "officeugs"
    doc = (ROOT / "docs" / "gitea.md").read_text(encoding="utf-8")
    assert r"`C:\gitea\www\office\bugs\index.html`" in doc
    assert not re.search(r"[\x00-\x08\x0b-\x1f]", doc)


def test_live_page_numbers_come_from_the_feed():
    html = _pages()["live"]["page"]
    assert ">72%<" in html and ">3.5 GB<" in html and ">US$3.50<" in html and ">6.0 s<" in html
    assert 'class="warn">3.5 GB<' in html and 'class="warn">72%<' in html and 'class="bad">US$3.50<' not in html
    assert 'href="https://gitea.example.ts.net/a/b/issues/9"' in html and "open bug tickets on Gitea" in html
    assert "Old list" in _pages()["oldTickets"]["page"]


def test_no_state_logged_today_isnt_shown_as_awake():
    # after midnight the feed has no state until ARVEX wakes, sleeps or answers: the bar said "Awake, face open" then
    banner = re.search(r'<div id="bw-state"[^>]*>(.*?)</div>', _pages()["noStateToday"]["page"]).group(1)
    assert ">Running<" in banner and "no wake, sleep or answer in the current log yet" in banner
    assert "Awake" not in banner and "face open" not in banner
    # the log rotates at 1 MB, so the bar mustn't claim nothing happened all day
    assert "today" not in banner


def _hearing_and_thinking(html: str) -> tuple[str, ...]:
    """The values on the "Hearing your words" and "Thinking" tiles."""
    return tuple(re.search(rf'data-tile="{name}"><span>[^<]*</span><b[^>]*>([^<]*)<', html).group(1)
                 for name in ("Hearing your words", "Thinking"))


def test_a_missing_text_time_is_left_out_not_counted_as_zero():
    # bug_watch_feed.py writes None for "text -"; only the second answer (1.0 s hearing, 1.0 s thinking) has one
    assert _hearing_and_thinking(_pages()["noTextTime"]["page"]) == ("1.0 s", "1.0 s")
    assert _hearing_and_thinking(_pages()["noTextTimeAll"]["page"]) == ("–", "–")  # none has one: a dash, not 0.0 s


CANVASES = {"c-vitals", "c-money", "c-turns", "c-cache", "c-conf", "c-barge", "c-voice",
            "d-hist", "d-hour", "d-wait", "d-cost", "d-conf", "d-prob"}


@pytest.mark.parametrize("case", ["live", "empty", "noFeed", "odd", "sureness", "crash"])
def test_every_chart_is_drawn_without_an_error(case):
    # a throw in the chart code would leave every chart blank on both pages; NaN draws nothing, silently
    painted = _pages()["paint"][case]
    assert "error" not in painted, painted.get("error")
    assert set(painted["canvases"]) == CANVASES
    for name, canvas in painted["canvases"].items():
        assert canvas["calls"] > 2, name  # more than the size setup and the clear
        assert canvas["bad"] == [], name


def _bar_counts(case: str, chart: str) -> list[str]:
    """The count written on top of each bar that has one, left to right (the axis labels aren't plain digits)."""
    return [t for t in _pages()["paint"][case]["canvases"][chart]["texts"] if t.isdigit()]


def test_each_did_you_mean_check_is_in_one_sureness_bar():
    # the log writes sureness to 2 decimals, so exactly 0.30 happens: it sat in both the 0.2-0.3 and 0.3-0.4 bars
    assert _bar_counts("live", "d-conf") == ["1"]
    # the bars follow the threshold up, and the last takes the rest: 0.62 was in no bar when they stopped at 0.5
    assert _bar_counts("sureness", "d-conf") == ["1"] * 6


RED, AMBER = "#ff5a6a", "#ffb86b"  # COL.red and COL.amber in hq-watch.js


def test_a_crash_is_red_in_problems_through_the_day():
    # the problem list shows a crash in red; this chart drew it amber, as a glitch, as its line has no "ERROR".
    # Before it, one part each, oldest first: a start stays amber, and a phone drop stays red
    assert _pages()["paint"]["crash"]["canvases"]["d-prob"]["fills"] == [AMBER, RED, RED]
    # the live feed's error and warning, in the same 15 minutes: one red part, then one amber
    assert _pages()["paint"]["live"]["canvases"]["d-prob"]["fills"] == [RED, AMBER]
