"""ARVEX HQ page (dashboard/hq/): the frozen v13 design, real office data where it exists, EXAMPLE DATA elsewhere."""

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.hq_files import HQ_CSS, STANDALONE, hq_css, hq_js, hq_js_files

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"
PAGE_FILES = ("index.html", *(p.name for p in hq_js_files()), *HQ_CSS, "hq-watch.js", "hq-watch.css", "hq-gallery.css",
              "hq-watch-base.js", "hq-watch-sections.js", "hq-watch-charts.js",
              "hq-range.js", "hq-range-base.js", "hq-range-plots.js", "bug-watch-full.html")
AGENTS = sorted(p.stem for p in (ROOT / ".claude" / "agents").glob("*.md"))


@functools.cache  # the harness output is the same for every test: run it once
def _rules() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("hq_harness.js")
    done = subprocess.run([node, str(harness), str(HQ / "hq.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_the_frozen_designs_are_kept_next_to_the_page():
    v13 = (HQ / "prototype-v13.html").read_text(encoding="utf-8")
    assert "ARVEX HQ" in v13 and 'data-t="sum">SUMMARY' in v13
    assert "HQ Cards Ring" in (HQ / "prototype-cards-ring.html").read_text(encoding="utf-8")


def test_hq_css_split_loads_in_its_old_order_before_the_watch_styles():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    at = [html.index(f'<link rel="stylesheet" href="{name}">') for name in (*HQ_CSS, "hq-watch.css")]
    assert at == sorted(at)  # same cascade as when it was all one hq.css (#1771)


def test_every_local_style_and_script_an_hq_page_links_is_there():
    pages = [*HQ.glob("*.html"), *HQ.glob("mockups/*.html")]
    for page in pages:
        refs = re.findall(r'(?:src|href)="([^":?#]+\.(?:css|js))"', page.read_text(encoding="utf-8"))
        assert all((page.parent / ref).is_file() for ref in refs), (page.name, refs)
    assert len(pages) >= 7


def test_page_has_v13s_eleven_tabs_plus_jobs_cards_and_gallery_in_order():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    tabs = re.findall(r'<button[^>]*data-t="(\w+)"[^>]*>([A-Z]+)', html)
    assert tabs == [("todo", "INBOX"), ("map", "MAP"), ("live", "LIVE"), ("jobs", "JOBS"), ("charts", "CHARTS"),
                    ("usage", "USAGE"), ("earn", "EARN"), ("videos", "VIDEOS"), ("team", "TEAM"),
                    ("tickets", "TICKETS"), ("watch", "WATCH"), ("tree", "TREE"), ("sum", "SUMMARY"),
                    ("cards", "CARDS"), ("gallery", "GALLERY"), ("drums", "DRUMS")]  # GALLERY after CARDS (#2013)
    assert '<script src="hq.js" defer>' in html and 'href="hq.css"' in html


def test_page_makes_no_outside_requests_and_reads_the_office_data_next_door():
    # #1125: the only outside addresses are the two claude.ai pages /office/ linked to; clicked, never fetched
    links = ("https://claude.ai/settings/usage", "https://claude.ai/artifact/6RNfg32x9PXWhfhaLyoeWJ")
    for name in PAGE_FILES:
        text = (HQ / name).read_text(encoding="utf-8")
        if name == "hq-core.js":
            assert all(text.count(f'"{u}"') == 1 for u in links)
            text = functools.reduce(lambda t, u: t.replace(f'"{u}"', ""), links, text)
        assert not re.search(r"https?://(?!www\.w3\.org)", text), name
        assert "ts.net" not in text.replace("gitea.example.ts.net", ""), name
    js = hq_js()
    assert 'dataUrl:"../office/data.json"' in js and 'historyUrl:"../office/history.json"' in js
    assert "anthropic" not in js.lower() and "WebSocket" not in js
    assert not re.search(r"(fetch|import)\([^)\n]*USAGE_LINKS", js)


def test_deep_links_cover_the_voice_skills_tabs():
    from arvex.skills.hq import HQ_TABS

    out = _rules()
    assert out["tabs"] == ["map", "live", "tickets", "todo", "todo", "charts", "earn", "videos", "team", "tickets",
                           "watch", "tree", "sum", "sum", "cards", "map", None, None, "usage", "jobs",
                           "gallery", "drums"]
    # every tab the skill can open is one of the links above
    assert set(HQ_TABS) <= {"map", "live", "work", "inbox", "charts", "earn", "videos", "team", "tickets", "watch",
                            "tree", "summary", "cards", "usage", "jobs", "gallery", "drums"}


def test_usage_day_and_line_switch_at_10am_melbourne():
    out = _rules()
    assert out["usageDays"] == [[7, 99, "Mon 10 am"],  # Mon 9:59 am: the last day of the old week
                                [1, 13, "Tue 10 am"],  # Mon 10:00 am: a new week
                                [1, 13, "Tue 10 am"],  # Tue 9:59 am
                                [2, 26, "Wed 10 am"],  # Tue 10:00 am
                                [6, 81, "Sun 10 am"],  # Sat 10:30 am
                                [7, 99, "Mon 10 am"]]  # Sun 7 pm
    assert out["usageEnds"] == "Thu 5 Nov, 10:00 am"  # asked on Wed 4 Nov, noon: day 3 ends Thu 10 am


def test_usage_light_edges_at_3_and_6_points_over_the_line():
    out = _rules()
    assert out["usageDrift"] == [["green", 0], ["green", 3], ["amber", 3.1], ["amber", 6], ["red", 6.1],
                                 ["green", -10], ["green", -1.1]]


def test_usage_light_is_red_when_100_percent_lands_before_the_reset():
    out = _rules()  # on the line, so only the forecast can turn it red
    # before reset, after, none, no reset, already past
    assert out["usageForecast"] == ["red", "green", "green", "green", "green"]
    assert out["usageNoReading"]["level"] == "none" and out["usageNoReading"]["gap"] is None


def test_usage_tab_shows_both_pools_the_gap_and_the_day_job_share():
    html = _rules()["usageFull"]
    assert "55.4%" in html and "12.3%" in html and "+3.4 over" in html and "52%" in html  # day 4: line 52
    assert "AMBER" in html and "from screenshot, 3 h 0 min ago" in html and "from the plan" in html
    assert "Mon 9 Nov, 10:00 am Melbourne time" in html  # reset 2026-11-08 23:00Z
    assert "2%" in html and "8%" in html and "4 of 5 WEEKDAYS" in html and "Reserved, not for the office" in html
    assert "11% a weekday, 16% Sat, 15% Sun" in html
    assert "EXAMPLE DATA" not in html


def test_usage_tab_after_the_weekend_starts_has_all_five_weekdays_reserved():
    html = _rules()["usageWeekend"]
    assert "10%" in html and "5 of 5 WEEKDAYS" in html and "Day 6 of 7" in html


def test_usage_estimate_is_labelled_and_missing_or_odd_pools_say_no_reading_yet():
    out = _rules()
    assert "ESTIMATE" in out["usageEstimate"] and "ESTIMATE" not in out["usageFull"]
    for key in ("usageNone", "usageEmptyPools"):
        html = out[key]
        assert html.count("no reading yet") == 2 and "0.0%" not in html and "NO LIGHT" in html
        assert "EXAMPLE DATA" not in html and "2%" in html  # the tab still renders
    assert out["usageJunk"] == [True] * 8  # a string, a negative, over 100, NaN, an unknown source, a list, a number
    assert out["usageJunkBlock"] == [True] * 4


def test_usage_tab_shows_the_plan_rules_mode_actual_line_and_drift():
    html = _rules()["usageRules"]
    assert "PULLING MORE WORK, FABLE OVERFLOW ON" in html and "40.0%" in html and "52.0%" in html
    assert "12.0 under" in html and "2026-11-12T10:05" in html


def test_usage_tab_says_why_the_rules_are_off_and_ignores_odd_rules_data():
    out = _rules()
    assert "OFF, DOING NOTHING" in out["usageRulesOff"] and "Why: no plan figure" in out["usageRulesOff"]
    assert out["usageRulesNone"] == [True] * 6
    hostile = out["usageRulesHostile"]
    assert "<img" not in hostile and "&lt;img" in hostile and "&lt;i&gt;" in hostile
    assert hostile.count("—") >= 3  # the odd actual shows as a dash, not as text


def test_usage_tab_never_lets_data_into_the_page_as_markup():
    html = _rules()["usageHostile"]
    assert "<img" not in html and "<b>" not in html.split("Resets")[1] and "unknown" in html


def test_jobs_tab_reads_only_its_own_server_and_never_holds_a_token():
    js = hq_js()
    assert 'jobsUrl:"api/jobs"' in js  # relative, so it works at /hq/ on the tailnet and on a local copy
    assert "Authorization" not in js and "bot-token" not in js and "GITEA_TOKEN" not in js


def test_jobs_rows_show_each_field_and_escape_what_the_server_sends():
    out = _rules()
    assert "PR #1309" in out["jobRow"] and "fix" in out["jobRow"] and "office-revise" in out["jobRow"]
    assert "DILSHAN-2" in out["jobRow"] and "1 h 5 min" in out["jobRow"] and "RUNNING" in out["jobRow"]
    assert 'data-job="41" aria-pressed="true"' in out["jobRow"] and "jb-row on" in out["jobRow"]
    assert "<img" not in out["jobRowHostile"] and "&lt;img" in out["jobRowHostile"]
    assert 'data-job="0"' in out["jobRowHostile"]  # an id that isn't a number never reaches the attribute
    assert out["jobRefs"] == ["PR #5", "Ticket #6", "No ticket"]
    assert out["jobAges"] == ["0 min", "59 min", "1 h 0 min", "5 h 49 min"]
    assert out["jobWhere"] == ["PRIVATE", "waits for macos-latest", "no runner yet", "not picked yet"]


def test_jobs_list_counts_and_empty_lists():
    out = _rules()
    assert "RUNNING NOW (70)" in out["jobsList"] and "The first 1 of 70" in out["jobsList"]
    assert "WAITING (0)" in out["jobsList"] and "Nothing is waiting." in out["jobsList"]
    assert "Nothing is running." in out["jobsEmpty"] and "Nothing is waiting." in out["jobsEmpty"]


def test_jobs_cant_reach_state_is_clear():
    out = _rules()
    assert out["jobsBannerOk"] == ""
    assert "Can't reach the jobs" in out["jobsBannerFirst"] and "No list yet" in out["jobsBannerFirst"]
    assert "The list below is from" in out["jobsBannerLater"]


def test_jobs_log_note_says_what_is_going_on():
    notes = _rules()["jobNotes"]
    assert notes["none"] == "Pick a job to see its latest log lines."
    assert notes["loading"] == "Loading the log..."
    assert notes["waiting"] == "No log yet: this job hasn't started."
    assert notes["live"] == "The last 2 lines, token-like text hidden. Updates every 2 seconds."  # #1367
    assert notes["ended"] == "This job has finished. These are its last lines."
    assert notes["endedEmpty"] == "This job ended without a log."
    assert notes["failed"] == "Can't reach this log. Trying again."
    assert notes["failedLines"].startswith("Can't reach this log. Trying again. These lines are from ")


def test_a_picked_job_missing_from_the_capped_list_isnt_called_finished():
    flow = _rules()["jobFlow"]
    assert flow["pushedOut"]["ended"] is False
    assert flow["pushedOut"]["note"] == "The last 1 lines, token-like text hidden. Updates every 2 seconds."
    assert flow["reallyDone"] == {"ended": True, "note": "This job has finished. These are its last lines."}
    assert flow["reads"] == 2  # and a finished job isn't read again


def test_every_agent_role_is_in_exactly_one_of_the_five_map_departments():
    out = _rules()
    assert out["groupCount"] == 5
    assert sorted(out["groupRoles"]) == AGENTS  # none missing, none twice, none made up


def test_office_state_paused_running_busy():
    out = _rules()
    assert (out["paused"], out["runningIdle"]) == ("paused", "running")
    assert out["busy"] == "busy"
    assert out["busyFromTicket"] == "running"  # a "Working now" ticket without a running job (#1192)
    assert out["pausedWins"] == "paused"  # a paused office is calm even if a run is still finishing
    assert (out["offline"], out["loading"]) == ("offline", "loading")


def test_working_roles_light_up_idle_ones_stay_and_unknown_names_light_nothing():
    out = _rules()
    assert out["litRoles"] == ["ai-engineer", "ios-developer", "qa-tester"]
    assert out["litExtra"] == {"ENGINEERING": 1, "QUALITY": 1}  # "Developer" and "Reviewer" light their department
    assert out["qaWork"] == [[2, "Office pipeline · in progress"]]
    assert out["idleWork"] == 0
    assert out["teamEngineering"] == "on tickets: ios developer, ai engineer, Developer"  # #1196: no jobs
    assert out["teamOps"] == "nobody is working"


def test_links_only_go_to_github_or_the_named_host():
    out = _rules()
    assert out["links"] == ["https://github.com/a/b", "https://gitea.example.ts.net/a/b/issues/1",
                            None, None, None, None, None]


def test_old_data_turns_amber_then_red():
    out = _rules()
    assert out["ages"] == ["", "", "amber", "amber", "red", "red"]
    assert out["agoText"] == ["unknown", "just now", "5 min ago", "1 h 15 min ago"]


def test_slash_redirect_only_fires_for_exactly_hq():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert 'if (location.pathname === "/hq")' in html
    assert "/hq$/" not in html  # a regex ending in hq would also redirect /foo/hq


def test_data_is_always_written_as_text_never_as_html():
    out = _rules()
    html = out["rendered"]
    assert "<img" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html
    assert not out["linkToEvil"]


def test_history_turns_into_per_day_counts():
    s = _rules()["series"]
    assert s["labels"] == ["31", "1", "2"]
    assert s["mg"] == [1, 0, 2]  # the merge 40 days ago is outside the range
    assert s["cl"] == [0, 1, 0]
    assert s["op"] == [0, 55, 60]  # the last reading of each day; none yet on the first
    assert s["jb"] == [0, 0, 5]


def test_cards_tab_shows_office_data_on_four_cards_and_example_data_on_the_rest():
    out = _rules()
    assert out["cardTitles"] == ["EARNINGS", "VIDEOS", "TICKETS", "USAGE", "CALENDAR", "RUNNERS", "REPORTS", "ACCOUNTS",
                                 "OFFICE"]
    assert out["cardsNoData"] == [None] * 9  # before any data: the design exactly as frozen
    cards = {c[0]: c[1:] for c in out["cards"]}
    assert cards["TICKETS"] == [True, "02", "1 PRS"]
    assert cards["RUNNERS"] == [True, "2/4", "1 RUNS"]
    assert cards["USAGE"] == [True, "NOT CHECKED", "US$1.5"]
    assert cards["OFFICE"][:2] == [True, str(len(AGENTS))]
    assert [k for k, v in cards.items() if not v[0]] == ["EARNINGS", "VIDEOS", "CALENDAR", "REPORTS", "ACCOUNTS"]
    assert out["cardsHtmlExample"] == 5
    assert out["spark"] == ["M0,54 L50,30 L100,6", "M0,40 L100,40"]



def test_page_reads_the_cards_and_inbox_extras_next_to_the_office_data():
    js = hq_js()
    assert 'EXTRA_URL="../office/hq-extra.json"' in js


def test_cards_show_the_five_extra_cards_from_hq_extra_json():
    out = _rules()
    cards = {c[0]: c[1:] for c in out["extraCards"]}
    assert all(v[0] for v in cards.values())  # all 9 real with both files
    assert cards["EARNINGS"] == [True, "MEASURED", "$0", "3 TRACKS"]
    assert cards["VIDEOS"] == [True, "NO STATS", "6/WK", "NOVA TUE"]
    assert cards["CALENDAR"] == [True, "SCHEDULED", "13%", "19H 36M"]
    assert cards["REPORTS"] == [True, "SYNC", "06", "29 OCT"]
    assert cards["ACCOUNTS"] == [True, "ONLINE", "3", "1 LIVE"]
    text = out["extraText"]
    assert all(t.endswith("Updated 5 min ago.") for t in text.values())  # every card says how old it is
    assert "Stats not connected" in text["VIDEOS"]
    assert "Usage line 13% by Tue 10 am, now not checked" in text["CALENDAR"]
    # the report link is built from data.json's own web address and repo, never a fixed host
    assert out["extraLinks"] == ["https://gitea.example.ts.net/arvex/ARVEX/src/branch/main/"
                                 "dilshans-requests/daily-reports/2026-10-29-arvex-report.html"]
    assert "<img" not in out["extraHtml"] and "&lt;img" in out["extraHtml"]
    assert "EXAMPLE DATA" not in out["extraHtml"]


def test_cards_without_one_of_the_files_keep_the_example_tag_on_the_missing_ones():
    out = _rules()
    # hq-extra.json only: the five extra cards are real, the office ones say EXAMPLE DATA
    assert out["extraNoOffice"] == [True, True, False, False, True, False, True, True, False]
    # an hq-extra.json without cards changes nothing
    assert out["extraEmpty"] == [False, False, True, True, False, True, False, False, True]


def test_weekly_plan_usage_says_not_checked_without_a_measured_figure():
    v = _rules()["planNotChecked"]  # US$272 of a US$400 budget: the bug showed 68% here
    every = " ".join(str(x) for x in v.values())
    assert "68%" not in every and "75%" not in every
    assert "Weekly plan usage is not checked; the office's own estimate is about US$272 this week." in v["live"]
    assert "Weekly usage is at" not in v["live"]
    assert "<b>not checked</b><span>OF WEEKLY PLAN USED</span>" in v["summary"]
    assert "ESTIMATE" in v["summary"] and "MEASURED" not in v["summary"] and "% of weekly plan" not in v["summary"]
    assert v["card"][1:4] == ["NOT CHECKED", "US$12", "PLAN USED"] and "Estimated" in v["card"][0]
    assert "now not checked" in v["calendar"] and "<i>NOW</i>not checked" in v["calendarDetail"]
    assert "<i>PLAN USED</i>not checked" in v["detail"] and "<i>EST. THIS WEEK</i>US$272" in v["detail"]
    assert "<i>EST. STOPS AT</i>US$340" in v["detail"] and "own estimate" in v["detail"]


def test_weekly_plan_usage_shows_the_measured_figure_when_there_is_one():
    v = _rules()["planMeasured"]
    assert "Weekly usage is at 45% (checked Fri 6 Nov, 4:54pm)." in v["live"]
    assert "<b>45%</b><span>OF WEEKLY PLAN USED · CHECKED FRI 6 NOV, 4:54PM</span>" in v["summary"]
    assert v["card"][1] == "45%" and "now 45%" in v["calendar"] and "<i>NOW</i>45%" in v["calendarDetail"]
    assert "<i>PLAN USED</i>45%" in v["detail"] and "checked Fri 6 Nov, 4:54pm" in v["detail"]


def test_a_broken_plan_figure_counts_as_not_checked():
    v = _rules()["planBad"]
    assert "<i>PLAN USED</i>not checked" in v["detail"] and "<b>45" not in " ".join(str(x) for x in v.values())
    # a good percent with a hostile "checked" shows the percent, and "checked" only ever escaped
    v = _rules()["planBadChecked"]
    every = " ".join(str(x) for x in v.values())
    assert "<img" not in every.lower()
    assert "Weekly usage is at 45% (checked &lt;img src=x onerror=alert(1)&gt;)." in v["live"]
    assert "CHECKED &lt;IMG SRC=X ONERROR=ALERT(1)&gt;" in v["summary"]
    assert "<i>PLAN USED</i>45%" in v["detail"] and "checked &lt;img src=x onerror=alert(1)&gt;." in v["detail"]


def test_no_page_or_voice_code_turns_the_dollars_into_a_plan_percent():
    """Source guard: the office page has no harness, and voice must never start reading these dollars."""
    root = HQ.parents[1]
    dollars = re.compile(r"100\s*\*[^;\n]{0,60}(?:since_reset|rolling_7d)"
                         r"|(?:since_reset|rolling_7d)[^;\n]{0,30}/[^;\n]{0,20}(?:budget_week|\bbw\b)")
    office_files = [root / "dashboard" / "index.html", *sorted((root / "dashboard").glob("office*.js"))]
    pages = [*hq_js_files(), *office_files]
    assert [p.name for p in pages if dollars.search(p.read_text(encoding="utf-8"))] == []
    office = "".join(p.read_text(encoding="utf-8") for p in office_files)
    assert "Weekly plan usage is not checked." in office and "s.plan_used" in office
    assert "% of its weekly budget" not in office and "pauses at ${Math.round" not in office
    voice = [p.name for p in (root / "arvex").rglob("*.py")
             if re.search(r"since_reset|rolling_7d|budget_week", p.read_text(encoding="utf-8"))]
    assert voice == []


def test_cards_ring_has_drag_click_key_and_button_handlers():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    for part in ('id="cr-prev"', 'id="cr-next"', 'id="cr-rp"', 'id="cr-x"',
                 'id="cr-panel" role="dialog" aria-modal="true"'):
        assert part in html
    css = hq_css()
    assert "#cr-stage{touch-action:pan-y" in css  # sideways drags turn the ring, up/down stays with the page
    assert "@media (prefers-reduced-motion:reduce){#cr-panel.open{animation:none}}" in css
    ui = _rules()["cardsUi"]
    assert ui["errors"] == []
    assert ui["handlers"] == {"stage": ["pointercancel", "pointerdown", "pointermove", "pointerup"], "ring": ["click"],
                              "keys": 1, "buttons": ["cr-prev", "cr-next", "cr-rp", "cr-x", "cr-scrim"]}


def test_cards_ring_turns_by_drag_flick_keys_and_buttons_and_snaps_to_a_card():
    ui = _rules()["cardsUi"]
    assert ui["frontAfterIntro"] == 2  # the frozen intro still ends on TICKETS
    assert ui["frontAfterDrag"] == 1  # 200 px to the left: the right-hand card comes to the front
    assert ui["panelAfterDrag"] == -1  # the click that ends a drag opens nothing
    assert ui["frontAfterFlick"] == 7  # a fast flick carries on past the drag (1 -> 0.3 -> -2), speed capped
    assert ui["verticalKeepsFront"]
    assert [ui["afterRight"], ui["afterLeft"], ui["afterPrev"], ui["afterNext"]] == [6, 7, 8, 7]  # right: -1, left: +1


def test_cards_text_is_sharp_once_the_ring_rests():
    ui = _rules()["cardsUi"]
    assert ui["loopStopped"]  # nothing moves at rest, so nothing gets redrawn soft
    assert ui["frontFilter"] == "none" and ui["frontSel"]
    assert all(0 < b <= 1 for b in ui["sideBlur"])  # side cards at most 1px at rest
    assert ui["blurWhileDragging"]  # motion blur only while moving


def test_cards_click_a_side_card_then_the_front_card_opens_its_details():
    ui = _rules()["cardsUi"]
    assert ui["panelAfterSideClick"] == -1 and ui["frontAfterSideClick"]  # first click: it flicks to the front
    assert ui["panelOpen"] and ui["focusOnOpen"]  # second click: the panel, with the close button focused
    assert ui["keysIgnoredWhileOpen"]
    assert ui["escCloses"] and ui["enterOpens"] and ui["xCloses"] and ui["insideClickKeeps"] and ui["outsideCloses"]
    assert ui["leavingTheTabCloses"]
    every = "".join(ui["panels"]) + ui["panelHtml"]
    assert "<img" not in every and "&lt;img src=x onerror=alert(1)&gt;" in every
    assert "javascript:" not in every and "etc/passwd\"" not in every and 'href="../' not in every


def test_cards_details_show_each_cards_real_data_with_links():
    p = dict(zip(["EARNINGS", "VIDEOS", "TICKETS", "USAGE", "CALENDAR", "RUNNERS", "REPORTS", "ACCOUNTS", "OFFICE"],
                 _rules()["cardsUiReal"], strict=True))
    assert "EXAMPLE DATA" not in "".join(p.values())
    assert all(k in p["TICKETS"] for k in ("<i>OPEN</i>3", "<i>IN PROGRESS</i>2", "<i>DONE TODAY</i>1"))
    assert '<a href="https://github.com/a/b/issues/21" target="_blank" rel="noopener">Fix the ring</a>' in p["TICKETS"]
    assert p["TICKETS"].index("#21") < p["TICKETS"].index("#22")  # priority and working tickets first
    assert "<i>PLAN USED</i>not checked" in p["USAGE"] and "SPEND BY DAY" in p["USAGE"]
    assert "WHO IS RUNNING" in p["RUNNERS"] and "<i>RUNNERS UP</i>2 of 4" in p["RUNNERS"]
    assert "<i>STATE</i>WORKING" in p["OFFICE"] and "ENGINEERING" in p["OFFICE"]
    assert "<i>EARNED</i>US$0" in p["EARNINGS"] and "Freelance worker" in p["EARNINGS"]
    assert "<b>Revo</b><small>Mon / Thu</small>" in p["VIDEOS"] and "<b>Nova</b> · Tue" in p["VIDEOS"]
    assert "<i>USAGE LINE</i>13%" in p["CALENDAR"] and "Day 1 (today)" in p["CALENDAR"]
    assert ('href="https://gitea.example.ts.net/arvex/ARVEX/src/branch/main/dilshans-requests/daily-reports/'
            '2026-10-29-arvex-report.html"') in p["REPORTS"]
    assert '<b>Fiverr</b></div><span class="cr-pill">LIVE</span>' in p["ACCOUNTS"]


def test_cards_details_without_data_show_the_labelled_example_and_reduced_motion_is_instant():
    ui = _rules()["cardsUiReduced"]
    assert ui["errors"] == []
    assert all("EXAMPLE DATA" in h for h in ui["panels"])
    assert ui["stepDoneInOneFrame"] and ui["loopStopped"]
    assert ui["frontAfterFlick"] == ui["frontAfterDrag"] - 1  # no momentum: a flick moves by the drag only


def test_inbox_shows_the_gitea_tickets_grouped_with_links_and_a_badge():
    out = _rules()
    assert out["inboxGroups"] == [["g12", "APPROVE LOOKS"], ["g11", "DECIDE"], ["g10", "DECIDE"],
                                  ["g9", "PRESS SUBMIT"], ["g8", "DISCUSS LATER"]]  # unknown group -> DECIDE
    inbox = out["inbox"]
    assert inbox["open"] == 4  # #9 is ticked on this device
    html = inbox["html"]
    assert "EXAMPLE DATA" not in html and "4 waiting on you" in html
    assert [g for g in re.findall(r"<h3>([^<]+)</h3>", html)] == ["PRESS SUBMIT", "APPROVE LOOKS", "DECIDE",
                                                                  "DISCUSS LATER"]
    assert '<a href="https://gitea.example.ts.net/arvex/ARVEX/issues/12"' in html
    assert "<img" not in html and "#11 &lt;img src=x onerror=alert(1)&gt;" in html
    assert 'class="td done"><input type="checkbox" data-k="g9" checked>' in html
    assert "<a " not in out["inboxNoData"] and "#12 Pick the storyboard" in out["inboxNoData"]  # no web address yet


def test_inbox_forgets_the_tick_of_a_ticket_that_left_the_real_inbox():
    prune = _rules()["prune"]
    # g99 left the inbox, so its tick goes; g9 and g8 are still there; example items and other keys stay
    assert prune["real"] == [True, {"g9": True, "g8": False, "i1": True, "other": True}]
    assert prune["empty"] == [True, {"i0": True}]  # a real, empty inbox clears every g<n> tick
    # no real fresh list (Gitea down, never had one, no file): nothing is cleared
    assert prune["down"] == [False, {"g99": True}]
    assert prune["never"] == [False, {"g99": True}]
    assert prune["none"] == [False, {"g99": True}]


def test_inbox_shows_the_last_real_rows_when_gitea_is_down():
    html = _rules()["inboxLastSeen"]["html"]
    assert "Can't reach Gitea · last seen 30 min ago" in html and "#5 Old one" in html
    assert "EXAMPLE DATA" not in html


def test_inbox_falls_back_to_v13s_examples_with_the_tag():
    out = _rules()
    assert out["inboxExample"]["open"] == 7 and "EXAMPLE DATA" in out["inboxExample"]["html"]
    assert "Can't reach Gitea" in out["inboxDown"]["html"] and "EXAMPLE DATA" in out["inboxDown"]["html"]
    assert out["inboxEmpty"]["open"] == 0 and "Nothing is waiting on you." in out["inboxEmpty"]["html"]


def test_inbox_lists_answered_tickets_under_their_own_heading_and_not_in_the_count():
    out = _rules()
    view = out["inboxAnswered"]
    assert view["open"] == 1 and "1 waiting on you" in view["html"]  # #6 is answered, so only #7 waits
    assert re.findall(r"<h3>([^<]+)</h3>", view["html"]) == ["DECIDE", "ANSWERED – NOT PASSED ON"]
    answered = view["html"].split("ANSWERED – NOT PASSED ON", 1)[1]
    assert '<a href="https://gitea.example.ts.net/arvex/ARVEX/issues/6"' in answered
    assert "<img" not in answered and "#6 &lt;img src=x onerror=alert(1)&gt;" in answered
    assert "You answered 1 h 30 min ago · not passed to its thread yet" in answered
    assert "no number" not in answered and 'type="checkbox"' not in answered
    only = out["inboxAnsweredOnly"]
    assert only["open"] == 0 and "Nothing is waiting on you." in only["html"] and "#6 Engine video" in only["html"]
    assert "ANSWERED" not in out["inboxAnsweredExample"]["html"]  # no real inbox: examples only
    assert "ANSWERED" not in out["inbox"]["html"]  # an older hq-extra.json without the list looks as before


def _earn_section(html: str, head: str) -> str:
    """One EARN section: from its heading to the next one."""
    start = re.search(r"<h3[^>]*>" + re.escape(head), html).start()
    end = html.find("<h3", start + 1)
    return html[start:end if end >= 0 else len(html)]


def test_earn_shows_the_real_tracks_platforms_and_inbox_from_hq_extra():
    html = _rules()["earnReal"]
    assert "EXAMPLE DATA" not in html and "YouTube Shorts" not in html.split("EACH PATH")[0]  # no example channels
    tracks = _earn_section(html, "YOUR EARNING TRACKS")
    assert "<b>Freelance worker</b>" in tracks and "updated 5 min ago" in tracks
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in tracks and "<script" not in html
    assert ">7<" not in tracks  # a track that isn't text is left out
    accounts = _earn_section(html, "ACCOUNT PROGRESS")
    assert "1 of 3 live" in accounts and "updated 5 min ago" in accounts
    assert "<b>Fiverr</b>" + '<span class="pill p-active">LIVE</span>' in accounts.replace("</div>", "")
    assert "<b>Etsy</b>" + '<span class="pill p-wait">IN PLAN</span>' in accounts.replace("</div>", "")
    assert "&lt;img src=x onerror=alert(1)&gt;" in accounts and "<img" not in html
    waiting = _earn_section(html, "WAITING ON YOU")
    assert '<a href="https://gitea.example.ts.net/arvex/ARVEX/issues/12"' in waiting
    assert "#12 Pick the storyboard" in waiting
    assert "#9 " not in waiting  # ticked on INBOX on this device
    assert "ARE WE DOING THIS ALREADY" not in html and "updated 5 min ago" in waiting
    assert "<b>2</b><span>EARNING TRACKS</span>" in html and "<b>1 of 3</b><span>PLATFORMS LIVE</span>" in html
    assert "<b>4</b><span>WAITING ON YOU</span>" in html


def test_earn_says_whether_money_is_measured_not_connected_or_an_estimate():
    out = _rules()

    def tile(html):
        return re.search(r"<div><b>(US\$[^<]*)</b><span>EARNED SO FAR</span>(.*?)</div>", html).groups()

    usd, tag = tile(out["earnReal"])
    assert usd == "US$12.5" and "NOT CONNECTED" in tag
    usd, tag = tile(out["earnMeasured"])
    assert usd == "US$40" and "MEASURED" in tag
    usd, tag = tile(out["earnOdd"])  # odd values: $0, not NaN or blank, and never MEASURED
    assert usd == "US$0" and "NOT CONNECTED" in tag and "NaN" not in out["earnOdd"]
    for html in (out["earnReal"], out["earnMissing"]):
        assert html.count("<span>WORST TO 31 DEC</span>" + '<span class="ex" style="background:#ffd27a') == 1
        for head in ("EACH PATH", "WHERE THE LIKELY", "WHAT MOVES YOU"):
            assert "ESTIMATE" in _earn_section(html, head)
        assert html.count('<div class="m"><span class="ex" style="background:#ffd27a;margin-left:6px">ESTIMATE') == 3
        assert "about June 2027" in html and "May 2027" not in html
    assert "No earning tracks in the earning docs." in out["earnOdd"] and "0 of 0 live" in out["earnOdd"]


def test_earn_falls_back_to_v13s_examples_tagged_when_hq_extra_is_missing():
    out = _rules()
    for html in (out["earnMissing"], out["earnNoData"]):
        assert html.startswith('<span class="ex">EXAMPLE DATA</span>')
        assert "EXAMPLE DATA" in html[html.index("EARNING CHANNELS"):html.index("EACH PATH")]
        assert "EXAMPLE DATA" in _earn_section(html, "ACCOUNT PROGRESS") and "Revo Engine in 30" in html
        assert "YOUR EARNING TRACKS" not in html and "updated" not in html
        waiting = _earn_section(html, "WAITING ON YOU")
        assert "NOT CONNECTED" in waiting and "isn't connected yet" in waiting
    assert "Can't reach Gitea: these are the last ones seen." in out["earnGiteaDown"]


def test_earn_turns_its_age_amber_after_three_hours():
    out = _rules()
    assert "#ffb86b\">updated 3 h 1 min ago · old data" in out["earnOld"]
    assert "old data" not in out["earnReal"] and "var(--dim)\">updated 5 min ago" in out["earnReal"]
    assert out["earnMs"] < 100  # EARN draws well inside 100 ms

@pytest.mark.parametrize("width", [1920, 390])
def test_map_draws_200_frames_with_office_data_and_no_bad_numbers(width):
    m = _rules()[f"map{width}"]
    assert m["errors"] == [] and m["badCount"] == 0
    assert m["rafs"] > 100 and m["calls"] > 1000  # it kept animating and drew something every frame
    assert m["zoom"] == 2.3 and m["view"] == "ENGINEERING · 9 ROLES"  # the zoom into a group eased all the way in


def test_map_spreads_out_on_wide_screens_and_keeps_v13s_shape_on_phones():
    out = _rules()
    assert 1.9 < out["map1920"]["kx"] <= 2.4
    assert out["map390"]["kx"] == 1


def test_map_states_come_from_the_office_data():
    m = _rules()["map1920"]
    # a run in progress = working; a queued run or a role named on a ticket = waiting; the rest idle (dimmed)
    assert m["states"] == {"frontend-developer": "q", "qa-tester": "w", "code-reviewer": "q", "approver": "q"}
    assert m["counts"] == {"w": 1, "q": 1, "d": len(AGENTS) - 4}  # working and waiting are jobs, idle is roles
    assert "● 1 WORKING" in m["hud"] and "● 1 WAITING" in m["hud"] and "EXAMPLE DATA" not in m["hud"]
    assert m["core"] == "ARVEX · AT WORK"
    assert "RIGHT NOW" in m["panel"] and "Office pipeline · in progress" in m["panel"]
    assert "EXAMPLE DATA" not in m["panel"]
    assert "<img" not in m["panelQueued"] and "&lt;img" in m["panelQueued"]
    assert "<i>WORKING</i>1<" in m["brain"] and "EXAMPLE DATA" not in m["brain"]


def test_map_without_data_shows_the_mockups_example_state_with_the_tag():
    m = _rules()["mapExample"]
    assert m["errors"] == [] and m["badCount"] == 0
    assert m["counts"] == {"w": 6, "q": 4, "d": len(AGENTS) - 10}
    assert "EXAMPLE DATA" in m["hud"] and "EXAMPLE DATA" in m["panel"]


@pytest.mark.parametrize("key", ["map1920", "map390"])
def test_map_shows_off_on_a_group_with_nothing_working_and_a_timer_off(key):
    m = _rules()[key]
    assert m["errors"] == [] and m["badCount"] == 0
    # only entries with a good file name and a known group count
    assert m["off"] == {"OPERATIONS": ["office-coo.yml", "office-release.yml"], "GROWTH": ["office-ideas.yml"]}
    assert m["offTags"] == 2  # drawn at every size, narrow included
    assert m["offHelp"] == 0  # the explanation shows only on hover or focus
    assert m["offHelpHover"] == 1 and m["offFiles"] == ["office-coo.yml, office-release.yml"]


def test_map_has_no_off_tag_for_old_data_or_a_group_that_is_busy():
    out = _rules()
    assert out["mapOld"]["off"] == {} and out["mapOld"]["offTags"] == 0 and out["mapOld"]["errors"] == []
    # a working Release manager keeps OPERATIONS at normal counts, but GROWTH is still off
    assert out["mapBusy"]["off"] == {"GROWTH": ["office-ideas.yml"]} and out["mapBusy"]["offTags"] == 1


# ---- #1187: VIDEOS, WATCH, TREE and SUMMARY on real data ------------------------------------------------------------

def test_the_four_tabs_read_the_pcs_feed_files_next_door_and_nothing_else():
    js = hq_js()
    assert 'eventsUrl:"../office/bugs/events.json"' in js and 'ticketsUrl:"../office/bugs/tickets.json"' in js
    assert 'videosUrl:"../office/videos.json"' in js
    assert "WS.cpu" not in js and "(Math.random()-.48)" not in js  # the old WATCH tab made its numbers up every second
    for gone in ("US$38.20", "1,143", "#1097", "38 dB"):  # v13's example numbers are no longer on these tabs
        assert gone not in js, gone


def test_watch_without_a_feed_says_so_and_shows_no_numbers():
    out = _rules()
    for key in ("watchLoading", "watchMissing"):
        html = out[key]
        assert "EXAMPLE DATA" not in html and "US$" not in html
        assert "no feed" in html
    assert "Loading the bug watch feed" in out["watchLoading"]
    assert "Can't read the bug watch feed" in out["watchMissing"] and "bug_watch_feed.py" in out["watchMissing"]


def test_watch_shows_the_eight_sections_from_the_feed():
    out = _rules()
    html = out["watchLive"]
    for section in ("Live vitals", "Claude API money", "How fast ARVEX answers", "Hearing you", "Deep dive",
                    "Problems"):
        assert section in html, section
    assert "EXAMPLE DATA" not in html
    assert ">Running<" in html and "up 60 min · 1 starts today" in html and "3 wakes, 2 sleeps today" in html
    assert ">Off<" in html and ">Connected<" in html and "0.6 GB" in html and ">91%<" in html
    assert "US$0.120" in html and "US$0.940" in html and "US$0.020" in html
    assert "Tell me your balance" in html  # no credit file
    # usual wait, hearing and thinking: the last 10 spoken answers, so the typed one doesn't count; 2 by voice + 1 typed
    assert ">6.0 s<" in html and ">0.7 s<" in html and ">1.7 s<" in html and ">9.5 s<" in html and ">3<" in html
    assert ">100%<" in html and ">0.70<" in html and ">1 / 0<" in html and ">0.0123<" in html and "small.en" in html
    assert "Lost the PC&#39;s sound" in html and "Warning" in html and "2026-11-02 10:00" not in html  # no timestamp
    assert "#919" in html and "Did you mean asks too often" in html
    assert out["bannerLive"]["cls"] == "bw-state ok" and ">Awake<" in out["bannerLive"]["html"]
    assert "ready for you" in out["bannerLive"]["html"]
    assert out["bannerClosed"]["cls"] == "bw-state" and "isn&#39;t running" in out["bannerClosed"]["html"]
    assert "No readings yet" in out["watchEmpty"] and "no usage ledger" in out["watchEmpty"]


def test_watch_charts_your_voice_per_turn():  # #922: peak and average against the room, plus sureness, 0 to 1
    out = _rules()
    live = out["watchLive"]
    chart = live.split("Your voice per turn", 1)[1].split('<div class="bw-card', 1)[0]
    assert "last 2 spoken turns" in chart  # the broken row is left out
    assert 'id="c-voice"' in chart  # drawn on a canvas by hq-watch.js, 0 to 1
    for name in ("Mic peak", "Mic average", "Room", "Sureness"):
        assert name in chart, name
    empty = out["watchEmpty"]
    assert "Your voice per turn" in empty and "last 0 spoken turns" in empty
    assert "Your voice per turn" in out["watchHostile"] and "NaN" not in out["watchHostile"]


def test_watch_says_when_the_feed_stopped():
    out = _rules()
    b = out["bannerStale"]
    assert b["cls"] == "bw-state" and "Feed stopped at " in b["html"] and "6 min ago" in b["html"]
    assert not out["bannerFresh5"]  # five minutes old is still live; older than that is stopped


def test_videos_show_the_schedule_in_melbourne_time_and_the_feeds_counts():
    out = _rules()
    # Mon 2 Nov 11:00 Melbourne: Revo's 11 am slot is now, so its next is 6 pm; Nova Tuesday; Byte Wednesday noon
    assert out["slots"] == ["2026-11-02T07:00:00.000Z", "2026-11-03T00:00:00.000Z", "2026-11-04T01:00:00.000Z", None]
    # Sat 3 Apr 2027: Byte at noon daylight time, then Revo on Monday after the clocks go back (UTC+10)
    assert out["slotsDst"] == ["2027-04-03T01:00:00.000Z", "2027-04-05T01:00:00.000Z"]
    assert out["melText"] == "Mon 2 Nov, 6:00 pm"
    assert out["videoChannels"] == [["revo", 2, "11:00 am or 6:00 pm", "Mon 2 Nov, 6:00 pm", 1143],
                                    ["nova", 0, "1:00 pm", "Tue 3 Nov, 1:00 pm", None],  # a slot moved by voice
                                    ["byte", None, "12:00 pm", "Wed 4 Nov, 12:00 pm", None]]
    assert [c[1] for c in out["videoChannelsNone"]] == [None, None, None]
    live = out["videosLive"]
    assert "EXAMPLE DATA" not in live and "2 LIVE" in live and "1,143" in live and "1 scheduled" in live
    assert "stats not connected" in live and "not tracked yet" in live  # pinned comments: nothing records them
    none = out["videosNone"]
    assert "posting schedule only" in none and "Mon / Thu" in none and "Tue / Fri" in none and "Wed / Sat" in none
    assert "NO FEED" in none and "EXAMPLE DATA" not in none


def test_tree_steps_come_from_the_latest_shorts_folder():
    out = _rules()
    assert out["treeKeys"]
    assert out["treeNone"] == ["unknown"] * 11
    assert out["treeNoShort"] == ["todo"] * 5 + ["untracked"] * 6
    assert out["treeLive"] == ["done", "done", "done", "waiting", "todo"] + ["untracked"] * 6  # a bad state is ignored
    assert out["treeTitles"] == ["Video feed not loaded: every step shows NO DATA", "No Short made on this PC yet",
                                 "Latest Short: 2026-11-01-engine · revo"]


def test_summary_counts_come_from_the_office_tickets_and_runs():
    out = _rules()
    c = out["sumCounts"]
    # working and waiting are jobs, as on MAP (#1192): a "Working now" ticket without a running job counts as neither
    assert c["ENGINEERING"] == {"roles": 9, "w": 0, "q": 0, "runs": 0, "active": 0, "tickets": 1}
    assert c["QUALITY"] == {"roles": 7, "w": 1, "q": 1, "runs": 2, "active": 1, "tickets": 2}
    # "Ideas scout" is Growth; unknown names count nowhere
    assert c["GROWTH"]["runs"] == 1 and c["GROWTH"]["q"] == 1 and c["OPERATIONS"]["tickets"] == 0
    assert "3 open tickets" in out["sumLive"] and "4 runs (1 in progress)" in out["sumLive"]
    assert "Loading the office data" in out["sumNone"] and "Can't reach the office data" in out["sumOffline"]
    assert "EXAMPLE DATA" not in out["sumNone"] + out["sumLive"]


def test_feed_values_are_written_as_text_never_as_html():
    out = _rules()
    for key in ("watchHostile", "videosHostile", "sumLive"):
        assert "<img" not in out[key], key
    assert "&lt;img src=x onerror=alert(1)&gt;" in out["watchHostile"] + out["videosHostile"]


def test_every_tab_counts_working_and_waiting_the_same_way():
    # #1192: one data.json with in_progress, queued, requested, pending, waiting and finished rows, generic role names,
    # a name no group knows and "Working now" tickets: LIVE, MAP, TEAM and CARDS all say 4 working and 7 waiting
    t = _rules()["mixed"]
    assert (t["counts"]["working"], t["counts"]["waiting"]) == (4, 7)  # completed and cancelled rows are left out
    for tab in ("live", "map", "team", "cards"):
        assert (t[tab]["working"], t[tab]["waiting"]) == (4, 7), tab
    assert t["live"]["who"] == "4 working, 7 waiting for a free runner"
    assert t["cards"]["value"] == "4 WORKING"
    # generic names land in their group: Developer (fix round) -> ENGINEERING; Reviewer, Re-checker... -> QUALITY
    assert t["map"]["groups"] == {"ENGINEERING": [1, 1], "QUALITY": [2, 4], "OPERATIONS": [0, 0],
                                  "PRODUCT & DESIGN": [0, 1], "GROWTH": [0, 0]}
    assert t["counts"]["other"] == {"w": 1, "q": 1}  # "Mystery bot" is counted in the totals, not dropped
    assert t["team"]["groups"] == [[1, 1], [2, 4], [0, 1]]  # the TEAM "Now:" lines of the groups with jobs
    assert t["sum"] == t["map"]["groups"]  # SUMMARY shows the same per-group numbers as MAP
    assert t["map"]["errors"] == [] and t["state"] == "busy"
    # without Gitea's job counts the totals are the rows' own, and say they are an estimate
    assert t["sumLine"] == [11, 4] and t["map"]["brain"] == [4, 7]
    assert t["estimate"] == {"live": 3, "hud": 1, "brain": 1, "team": 1, "sum": 1, "card": True}


def test_every_tab_shows_gitea_job_counts_like_the_jobs_tab():
    # #1438: LIVE and MAP said 4 working while JOBS said 16. With data.json's job_counts every total is JOBS's number,
    # with no estimate tag; the per-group numbers still come from the rows.
    out = _rules()
    t = out["dbCounts"]
    for tab in ("live", "map", "team", "cards"):
        assert (t[tab]["working"], t[tab]["waiting"]) == (16, 3), tab
    assert t["live"]["who"] == "16 working, 3 waiting for a free runner"
    assert t["map"]["brain"] == [16, 3] and t["sumLine"] == [19, 16] and t["cards"]["value"] == "16 WORKING"
    assert t["estimate"] == {"live": 0, "hud": 0, "brain": 0, "team": 0, "sum": 0, "card": False}
    assert t["sum"] == out["mixed"]["sum"] and t["state"] == "busy" and t["map"]["errors"] == []
    idle = out["dbIdle"]  # Gitea says nothing runs: the office isn't busy, whatever the rows say
    assert (idle["live"]["working"], idle["live"]["waiting"]) == (0, 0) and idle["state"] == "running"


def test_a_missing_or_odd_job_count_falls_back_to_the_rows_as_an_estimate():
    assert _rules()["dbBad"] == [[4, 7, 3]] * 7


def test_a_row_with_no_status_is_waiting_everywhere_and_sits_on_an_orb():
    # #1196: "no status" and "" are not finished, so they are queued by design
    out = _rules()
    assert out["runStateNoStatus"] == ["q", "q", "q"]
    t = out["noStatus"]
    for tab in ("live", "map", "team", "cards"):
        assert (t[tab]["working"], t[tab]["waiting"]) == (0, 2), tab
    assert "2 runs (0 in progress)" in t["sumText"]
    assert t["placed"] == {"expected": 2, "placed": 2, "onOrbs": 2, "errors": []}


def test_summary_runs_count_only_unfinished_rows():
    out = _rules()["sumRuns"]
    assert "2 runs (1 in progress)" in out["text"]  # one finished, one queued, one running
    assert out["counts"]["QUALITY"]["runs"] == 2 and out["counts"]["QUALITY"]["active"] == 1  # not the finished QA row


def test_team_group_lit_only_by_ticket_names_says_on_tickets():
    out = _rules()
    now = out["teamOnTicketsNow"]
    assert now["text"].startswith("on tickets: ") and "ios developer" in now["text"] and "working" not in now["text"]
    assert "ON TICKETS" in now["pill"] and "WAITING" not in now["pill"]
    assert "Now: on tickets: " in out["teamOnTickets"]
    # one job in the group keeps today's wording and pill
    job = out["teamTicketsAndJob"]
    assert job["text"].startswith("0 working, 1 waiting · ") and "WAITING" in job["pill"]


def test_map_hud_says_idle_counts_roles():
    hud = _rules()["mapHudIdle"]
    assert re.search(r"● \d+ IDLE ROLES", hud) and "WORKING and WAITING count jobs" in hud


# ---- #1193: MAP deep dive, every worker as a swarm particle, the group drawer and the worker panel ------------------

@pytest.mark.parametrize("key", ["deep1920", "deep390", "deepReduced", "deepExample"])
def test_map_places_every_unfinished_row_as_a_particle_and_a_drawer_row(key):
    d = _rules()[key]
    assert d["errors"] == []
    # 9 rows, one finished: 8 placed (the example map has its 10 example roles)
    assert d["expected"] == (10 if key == "deepExample" else 8)
    assert d["placed"] == d["onOrbs"] == d["particles"] == sum(d["drawerRows"]) == d["expected"]
    assert d["particleKeys"] and d["drawerKeysOnce"]  # each row exactly once, as a particle and in one drawer


def test_map_workers_go_to_the_orb_that_does_the_job():
    out = _rules()
    assert out["orbAliases"]  # every office name has an orb in the group officeCounts puts it in
    d = out["deep1920"]
    assert d["workers"] == [
        ["Reviewer", "code-reviewer", "q", "Opus", None],  # unstarted: its huge "minutes" is dropped
        ["Approver", "approver", "q", "Opus", 12],
        ["Developer (fix round)", "bug-fix-engineer", "w", "Sonnet", 35],
        ["Code reviewer", "code-reviewer", "w", "Opus", 125],
        ["Mystery bot", "delivery-lead", "q", "Sonnet", None],
        ["<img src=x onerror=alert(1)>", "delivery-lead", "q", "Sonnet", None],
        ["Re-checker", "qa-tester", "q", "Opus", None],
        ["Builder", "backend-developer", "w", "Sonnet", None],  # "running" counts as working
    ]
    assert d["unmatched"] == [["Mystery bot", "delivery-lead"], ["<img src=x onerror=alert(1)>", "delivery-lead"]]
    assert d["byDept"] == {"ENGINEERING": 2, "QUALITY": 4, "OPERATIONS": 2, "PRODUCT & DESIGN": 0, "GROWTH": 0}


def test_map_drawer_lists_working_first_then_by_ticket():
    order = _rules()["deep1920"]["drawerOrder"]
    assert order[0] == [["w", "24"], ["w", "29"]]
    assert order[1] == [["w", "28"], ["q", "25"], ["q", "30"], ["q", "31"]]
    for rows in order:
        states = [r[0] for r in rows]
        assert states == sorted(states, key=lambda s: s != "w")


def test_map_worker_panel_shows_the_job_with_links_and_escapes_everything():
    d = _rules()["deep1920"]
    p = dict(zip([w[0] for w in d["workers"]], d["panels"], strict=True))
    reviewer = p["Reviewer"]
    # no ticket entry: the issue on data.json's own web host; the run links to its job page
    assert ('<a href="https://gitea.example.ts.net/arvex/ARVEX/issues/31" target="_blank" rel="noopener">#31</a>'
            in reviewer)
    assert 'href="https://gitea.example.ts.net/arvex/ARVEX/actions/runs/531/jobs/1"' in reviewer
    assert 'Opus<span class="est">ESTIMATE</span>' in reviewer and "Office pipeline" in reviewer
    assert "OTHER JOBS ON THIS ROLE · 1" in reviewer and 'data-k="3"' in reviewer  # the code reviewer's other job
    # a ticket in data.json gives its own link and title
    assert 'href="https://github.com/a/b/issues/30"' in p["Approver"] and "Ticket thirty" in p["Approver"]
    assert "● WAITING" in p["Approver"] and "● WORKING" in p["Code reviewer"]
    assert "no matching role" in p["Mystery bot"]
    hostile = p["<img src=x onerror=alert(1)>"]
    assert "<img" not in "".join(d["panels"]) and "&lt;img src=x onerror=alert(1)&gt;" in hostile
    assert "javascript:" not in "".join(d["panels"]) and "issues/%3C" not in hostile and "issues/<" not in hostile
    assert "not a known status, counted as waiting" in hostile
    assert "<img" not in d["tip"] and "#24 · Office #24" in d["tip"] and d["tipOn"]


def test_map_bogus_minutes_show_as_a_dash():
    out = _rules()
    assert out["minutes"] == ["0 min", "35 min", "2 h 5 min", "166 h 40 min"] + ["—"] * 8
    p = dict(zip([w[0] for w in out["deep1920"]["workers"]], out["deep1920"]["panels"], strict=True))
    assert "TIME ON JOB</td><td>—" in p["Reviewer"]  # 29893303 minutes: not started
    assert "TIME ON JOB</td><td>—" in p["Builder"]  # 10001
    assert "TIME ON JOB</td><td>12 min" in p["Approver"] and "TIME ON JOB</td><td>2 h 5 min" in p["Code reviewer"]


@pytest.mark.parametrize("key", ["deep1920", "deep390"])
def test_map_steps_back_one_level_at_a_time(key):
    d = _rules()[key]
    # click a particle: its group flies in with the drawer and the worker panel opens out of the particle
    assert d["clickedDept"] == d["focusDept"] == "ENGINEERING"
    assert all(o.endswith("px") and o != "0px" for o in d["origin"])
    assert d["back"] == "‹ ENGINEERING" and d["backAfterOne"] == "‹ ALL GROUPS"
    # [panel open, drawer open, group]: Esc closes the panel, then the group, then nothing is left
    assert d["steps"] == [[True, True, 0], [False, True, 0], [False, False, -1], [False, False, -1]]
    assert d["zoomBack"] == 1
    assert d["linkClickKeepsPanelShut"] and d["rowOpens"] and d["hoverRing"]
    assert d["backBtn"] == [False, True, 1]  # the back button closes the panel only
    assert d["emptyClick"] == [False, False, -1] and d["drawerX"] == [False, False, -1]


@pytest.mark.parametrize("key", ["deep1920", "deep390", "deepReduced"])
def test_map_hand_highlight_follows_its_group_through_a_resize(key):
    # #1216: two swipes light group 1; a resize rebuilds the hubs, and the light must sit on the new hub
    d = _rules()[key]
    assert not d["errors"]
    assert d["handLit"] == [True, 1]
    assert d["handLitAfterResize"] == [True, 1]
    assert d["handStepAfterResize"] == [True, 2]


def test_map_reduced_motion_flies_and_spreads_at_once():
    assert _rules()["deepReduced"]["afterOneFrame"] == [2.3, True, 1, 1]
    assert _rules()["deep1920"]["afterOneFrame"][1] is False  # with motion the camera eases in
    css = hq_css()
    assert "#panel,#panel.open,#mp-drawer,#mp-drawer.open{transition:none}" in css
    assert "#pc .rv,#mp-drawer.open .mw,#mp-drawer.open .dr{animation:none}" in css


def test_map_drawer_is_a_bottom_sheet_on_phones_and_the_mockup_is_kept():
    css = hq_css()
    assert "#mp-drawer{top:auto;height:58vh;width:100%" in css
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert '<aside id="mp-drawer" class="mp" aria-hidden="true"' in html and 'id="mp-tip" class="mp"' in html
    assert "map-deepdive-options.html" in css
    assert (HQ / "mockups" / "map-deepdive-options.html").is_file()


def test_map_deep_dive_places_every_row_of_a_data_json():
    # the same check the harness runs on the PC's real data.json: every unfinished row, both widths
    placed = _rules()["deepPlacedReal"]
    for width in ("1920", "390"):
        p = placed[width]
        assert p["errors"] == []
        assert p["expected"] == p["placed"] == p["onOrbs"] == p["particles"] == p["drawerRows"] == 8
        assert p["bogusMinutesShownAsDash"] == 5


def test_charts_share_one_time_range_like_the_old_live_page():
    # #1233: presets, From / To, drag to zoom on every chart and the whole-history strip, Reset, release markers
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert html.index('src="hq-range.js"') < html.index('src="hq.js"')
    rng = (HQ / "hq-range.js").read_text(encoding="utf-8")
    for part in ('["6h", "6 hours"', '["30d", "30 days"', 'id="hr-from"', 'id="hr-to"', "hr-overview", "wireBrush",
                 "hr-reset", "hr-rel", "In plain words", "dblclick"):
        assert part in rng, part
    assert '<div id="hr-root"></div>' in hq_js()



def test_office_data_cards_say_how_old_the_data_is():
    out = _rules()
    assert all("Updated 5 min ago." in c[2] for c in out["officeCards"] if c[0] == "TICKETS")


def test_without_hq_extra_json_only_the_office_cards_are_live():
    out = _rules()
    assert [c[1] for c in out["officeCards"]] == [False, False, True, True, False, True, False, False, True]
    assert out["hudCount"] == 4


def test_page_never_asks_for_cards_json_so_a_fresh_load_has_no_404():
    # #1446: nothing on the PC writes office/cards.json, so asking for it logged a 404 on every load
    js = hq_js()
    assert "cards.json" not in js.replace("no longer asks for ../office/cards.json", "")
    assert "cardsUrl" not in js and "REAL_CARDS" not in js


def test_live_shows_the_warnings_on_live_and_on_charts_usage_and_none_without_them():
    out = _rules()
    for html in (out["live"]["closed"], out["live"]["usage"]):
        assert "<b>Some numbers may be low:</b> Cost scan stopped early" in html
    assert "Some numbers may be low" not in out["liveQuiet"]["live"] + out["liveQuiet"]["usage"]


def test_live_problems_are_two_lists_and_failed_runs_never_hide_stuck_tickets():
    live = _rules()["live"]
    closed, opened = live["closed"], live["open"]
    tickets = closed[closed.index("Failed, blocked or late tickets"):]
    assert "Failed runs · 15" in closed and "Failed, blocked or late tickets · 15" in closed
    # 15 failed runs used to fill all 12 rows; now the tickets have their own list, late ones included
    # each row reads "#200 <title>" as one link, like the old page (#1125)
    for n in (200, 201, 202, 203, 300):
        assert f'">#{n} ' in tickets
    assert "late, ETA Fri 6 Nov" in tickets and "LATE" in tickets and "BLOCKED" in tickets
    assert '">#100 ' not in tickets  # a waiting ticket on time isn't stuck
    assert closed.count('data-more="fail"') == 1 and closed.count('data-more="stuck"') == 1
    assert "and 3 more failed runs" in closed and "and 3 more tickets" in closed
    assert '">#310 ' not in tickets and '">#310 ' in opened
    assert opened.count("Failed run<") == 15 and "data-more" not in opened
    assert "No failed runs." in _rules()["liveQuiet"]["live"]


def test_live_tiles_add_spend_week_and_baseline_with_sub_lines():
    closed = _rules()["live"]["closed"]
    for tile in ("<b>US$1.23</b><span>SPENT TODAY (EST.)</span><small>US$309 in the last 5 h</small>",
                 "<b>US$794.66</b><span>WEEK SO FAR (EST.)</span><small>since Mon 2 Nov</small>",  # to the cent (#1125)
                 "<b>84 / 78</b><span>GITHUB BASELINE</span><small>PRs merged / tickets done, 27 Oct, 10am to 12:40am; "
                 "about 100 tickets a day around 28 Oct. Today: 1 merged, 6 done</small>",
                 "<span>OPEN TICKETS</span><small>98 waiting</small>",
                 "<span>PRS WAITING</span><small>8 waiting for review</small>"):
        assert tile in closed, tile
    quiet = _rules()["liveQuiet"]["live"]
    assert "GITHUB BASELINE" not in quiet and "<b>US$0.00</b><span>SPENT TODAY (EST.)</span>" in quiet


def test_live_baseline_names_the_day_when_the_last_closed_count_is_not_today():
    stale = _rules()["liveStale"]
    # data.json built before midnight: yesterday's count is never called today's
    assert f"Today: 1 merged, 6 done on {stale['yesterday']}</small>" in stale["live"]


def test_live_plain_words_add_claude_today_the_7_day_budget_and_late_tickets():
    closed = _rules()["live"]["closed"]
    assert ("The office estimates about US$1.23 of Claude today, and US$300 of its US$400 budget in the last 7 days "
            "(an estimate, not your plan usage). 13 tickets are past the ETA.") in closed
    assert "75%" not in closed  # #1411: the dollar estimate never becomes a percent
    assert "of Claude today." in _rules()["liveQuiet"]["live"]
    # a missing 7-day figure is left out, not shown as "US$0.00 of its budget"
    assert "of Claude today. 13 tickets are past the ETA." in _rules()["liveStale"]["live"]


def test_live_who_and_review_queue_open_in_full_with_show_more():
    live = _rules()["live"]
    closed, opened = live["closed"], live["open"]
    assert "and 3 more runs going or waiting for a free runner" in closed and 'data-more="who"' in closed
    assert "and 3 more pull requests" in closed and 'data-more="pr"' in closed
    assert closed.count("<b>Developer</b>") == 8 and opened.count("<b>Developer</b>") == 11
    assert closed.count("<b>#40") == 6 and opened.count("<b>#40") == 9


def test_live_activity_chart_stacks_building_checking_and_planning():
    closed = _rules()["live"]["closed"]
    chart = closed[closed.index("Jobs per hour"):]
    assert 'data-tip="9:00 · Building 2, Checking 1, Planning 3 · 6 jobs"' in chart  # hover or tap (#1125)
    for part in ("flex:2;background:#b79cff", "flex:1;background:#7cc4ff", "flex:3;background:#ffd27a"):
        assert part in chart, part
    assert "Building 2</span>" in chart and "Planning 3</span>" in chart


def test_live_footer_links_all_prs_and_actions():
    closed = _rules()["live"]["closed"]
    repo = "https://gitea.example.ts.net/arvex/ARVEX"
    assert f'href="{repo}/pulls" target="_blank" rel="noopener">All PRs</a>' in closed
    assert f'href="{repo}/actions" target="_blank" rel="noopener">Actions</a>' in closed


def test_live_reloads_every_2_minutes_with_a_refresh_button_and_countdown():
    out = _rules()
    assert out["live"]["poll"] == 120000 and out["live"]["extraPoll"] == 300000
    assert 'id="hq-refresh"' in out["live"]["closed"] and 'id="live-next"' in out["live"]["closed"]
    assert out["live"]["next"] == ["next refresh in 2 min", "next refresh in 1 min 40 s", "next refresh in 1 min",
                                   "next refresh in 0 s", "refreshing…"]
    # two loads at once share one fetch of data.json and history.json (each with its 20 s cut-off), then one timer
    # for 2 minutes later
    reload = out["reload"]
    assert reload["fetches"] == 2 and reload["timers"] == [20000, 20000, 120000] and reload["idle"]
    assert 119000 < reload["wait"] <= 120000 and reload["next"] == "next refresh in 2 min"
    js = hq_js()
    assert "setInterval(loadData" not in js  # one chain, so Refresh restarts the wait instead of adding a second one


def test_live_reload_goes_on_after_a_stalled_or_failed_load():
    out = _rules()
    timeout = 20000
    fails = out["reloadFails"]
    # a data.json request that never answers is cut off, so one dropped connection can't stop every later reload
    assert timeout in fails["stalled"]["timers"]
    for case in ("stalled", "refused", "renderThrows"):
        assert fails[case]["idle"] and fails[case]["timers"][-1] == 120000, case
    assert fails["stalled"]["failed"] and fails["refused"]["failed"]


def test_a_hostile_runner_name_is_escaped_on_team():
    html = _rules()["teamHostile"]
    assert "<img" not in html and "&lt;img" in html


def test_tickets_show_gitea_milestones_and_watch_shows_open_bugs():
    out = _rules()
    assert "76" in out["milestonesReal"] and "60%" in out["milestonesReal"] and "MEASURED" in out["milestonesReal"]
    assert "v0.1.0 Phase 2" in out["milestonesExample"]
    bugs = out["watchBugs"]
    assert "open bug tickets on Gitea" in bugs and bugs.index("New bug") < bugs.index("Old bug")
    assert "A feature" not in bugs
    # #1125: the list is named for what it is; without office data it says it is the old, stopped list
    assert 'data-chart="tickets"><h4><span>Open bug tickets</span>' in bugs and "Old bug watch list" not in bugs
    old = out["watchOldList"]
    assert "<span>Old bug watch list (stopped 28 Oct)</span>" in old and "Open bug tickets" not in old
    assert "Did you mean asks too often" in old


def test_earn_lists_every_big_goal_after_the_earning_tracks():
    # #1125: /office/ listed every epic; EARN used to keep only the earning ones
    out = _rules()
    goals = _earn_section(out["earnGoals"], "EARNING TRACKS AND BIG GOALS")
    names = re.findall(r"<b>([^<]*)</b><span[^>]*>([^<]*)</span>", goals)
    assert names == [("Shorts", "9 of 13"), ("Shop", "0 of 0"), ("ARVEX stability", "4 of 7 · Sun 8 Nov"),
                     ("&lt;img src=x onerror=alert(1)&gt;", "1 of 2")]
    assert "<img" not in out["earnGoals"] and "NaN" not in goals
    for html in out["earnNoGoals"]:
        assert "No tracks or goals in the office data." in _earn_section(html, "EARNING TRACKS AND BIG GOALS")


def test_charts_usage_links_to_the_claude_plan_meter_and_the_usage_report():
    # #1125: the two links /office/ had; lnk() lets through only those exact https pages
    real, example, other, plain = _rules()["usageLinks"]
    new_tab = '" target="_blank" rel="noopener">'
    for html in (real, example):
        assert '<a href="https://claude.ai/settings/usage' + new_tab + "claude.ai usage settings</a>" in html
        assert '<a href="https://claude.ai/artifact/6RNfg32x9PXWhfhaLyoeWJ' + new_tab + "here</a>" in html
    assert other == "x" and plain == "x"


def test_page_tokens_match_the_numbers_hq_data_ships():
    import scripts.hq_data as hq
    t = _rules()["usageTokens"]
    assert t["usageLine"] == list(hq.USAGE_LINE) and t["dayJob"] == hq.DAY_JOB_PCT
    assert t["officeLine"] == (f"{hq.OFFICE_PER_DAY['weekday']}% a weekday, {hq.OFFICE_PER_DAY['Sat']}% Sat, "
                               f"{hq.OFFICE_PER_DAY['Sun']}% Sun")


def test_tickets_done_is_the_last_week_of_closed_tickets_grouped_by_day():
    cols = dict(_rules()["tkCols"])
    assert [c[0] for c in cols["Done"]] == ["#20", "#21", "#22", "#23"]  # closed tickets, not today's merged PRs
    assert [c[3] for c in cols["Done"]] == ["Thu 12 Nov", "Thu 12 Nov", "Wed 11 Nov", "Fri 6 Nov"]
    html = _rules()["tkHTML"]
    assert "DONE · 4" in html  # the count is closed_recent's length
    heads = re.findall(r'<div class="tk-day">([^<]*)</div>', html)
    assert heads == ["Thu 12 Nov", "Wed 11 Nov", "Fri 6 Nov"]  # one heading per day, newest first
    assert "#99" not in html
    bugs = _rules()["tkBugs"]
    assert "DONE · 2" in bugs and re.findall(r'<div class="tk-day">([^<]*)</div>', bugs) == ["Thu 12 Nov", "Fri 6 Nov"]


def test_late_tickets_say_how_late_never_a_past_date():
    cols = dict(_rules()["tkCols"])
    rows = {c[0]: (c[1], c[2]) for c in cols["Open"] + cols["In progress"]}
    assert rows["#1"] == ("overdue by 5 days", True)
    assert rows["#2"] == ("overdue by 1 day", True)
    assert rows["#3"] == ("overdue today", True)  # under a day late
    assert rows["#6"] == ("overdue", True)  # late but no due time to count from: still no old date
    assert rows["#4"] == ("ETA Mon 16 Nov", False)
    assert rows["#5"] == ("ETA not set", False)  # no ETA line at all (#1233)
    assert rows["#7"] == ("ETA earliest Wed 25 Nov 6pm, likely Thu 26 Nov 6pm", False)  # as written
    html = _rules()["tkHTML"]
    assert '<b class="late">#1 · overdue by 5 days</b>' in html and "Sat 7 Nov" not in html
    assert "<b>#4 · ETA Mon 16 Nov</b>" in html
    assert ".tk b.late{color:#ff8a9a}" in hq_css()  # red, like the BLOCK pill


def test_tickets_tab_says_how_old_its_data_is():
    assert '<span class="tk-asof">as of Thu 12 Nov, 1:53pm</span>' in _rules()["tkHTML"]
    assert '<span class="tk-asof">as of an unknown time</span>' in _rules()["tkOldHTML"]
    assert "tk-asof" not in _rules()["tkNoData"]  # the example columns have no data time


def test_tickets_tab_copes_with_an_older_data_json_and_no_data():
    out = _rules()
    old = dict(out["tkOldCols"])
    assert [c[0] for c in old["Done"]] == ["#99"] and "tk-day" not in out["tkOldHTML"]  # today's merges, as before
    assert [c[0] for c in dict(out["tkOddCols"])["Done"]] == ["#30"]
    assert "EXAMPLE DATA" in out["tkNoData"] and "DONE · 3" in out["tkNoData"]


def test_hq_core_loads_before_every_script_that_needs_it():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    core = html.index('<script src="hq-core.js" defer>')
    assert all(core < html.index(f'src="{name}"') for name in ("hq-range.js", "hq-levels.js", "hq-watch.js", "hq.js"))
    assert html.count("hq-core.js") == 1


def test_hq_core_holds_the_shared_rules_and_hq_js_no_longer_does():
    core = (HQ / "hq-core.js").read_text(encoding="utf-8")
    page = (HQ / "hq.js").read_text(encoding="utf-8")
    assert len(core.splitlines()) < 300
    for name in ("const TOKENS=", "function tabFromHash(", "const esc=", "function officeCounts(",
                 "function daySeries(", "function lineChart(", "const qtable="):
        assert name in core and name not in page, name
    assert "// ---- LIVE" in page and core.startswith('"use strict";')


def test_the_split_files_are_read_in_load_order_without_the_standalone_modules():
    names = [p.name for p in hq_js_files()]
    assert names[0] == "hq-core.js" and names[-1] == "hq.js"
    assert not {"hq-range.js", "hq-levels.js", "hq-watch.js", "hq-gestures.js", "hq-hand.js"} & set(names)
    assert hq_js().startswith('"use strict";') and "function tabFromHash(" in hq_js()


def test_the_python_and_node_file_helpers_agree():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    script = ("const h=require(process.argv[1]);const path=require('path');"
              "console.log(JSON.stringify({standalone:h.STANDALONE,"
              "files:h.hqFiles(process.argv[2]).map((f)=>path.basename(f))}))")
    done = subprocess.run([node, "-e", script, str(Path(__file__).with_name("hq_files.js")), str(HQ)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    out = json.loads(done.stdout)
    assert out["standalone"] == list(STANDALONE)
    assert out["files"] == [p.name for p in hq_js_files()]
