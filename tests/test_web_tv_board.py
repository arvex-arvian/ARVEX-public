"""The TV's alert cards and job rows (#84), driven in node by tests/tv_board_harness.js with a fake DOM and clock."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex import tvboard_text as server
from arvex.server import WEB_DIR

from .web_files import web_text

FILES = ["alert-card.js", "tv-strip.js", "tv-board.js"]


def run_board(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("tv_board_harness.js")
    done = subprocess.run([node, str(harness), *(str(WEB_DIR / name) for name in FILES), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_card_shows_holds_twenty_seconds_then_collapses_into_the_last_line():
    out = run_board("a_card_holds_twenty_seconds_then_collapses")
    shown = out["shown"]
    card = shown["cards"][0]
    assert (card["title"], card["body"], card["time"]) == ("CI failed", "arvex main: tests red", out["time"])
    assert (card["tone"], card["glyph"], card["full"], card["bar"]) == ("bad", "✕", True, True)
    assert (card["hold"], card["delay"]) == ("20s", "0ms")
    assert shown["tv"] and shown["alerting"] and shown["last"] is None
    assert shown["state"] == "thinking"  # an alert never changes the face's state
    assert out["before"] == [False]
    assert out["collapsing"]["cards"][0]["out"] and not out["collapsing"]["alerting"]
    assert out["collapsing"]["last"] == f"Last alert · {out['time']}"  # the main face names no title there
    assert out["gone"]["cards"] == [] and out["gone"]["last"] == out["collapsing"]["last"]


def test_an_urgent_card_stays_until_the_server_dismisses_that_id():
    out = run_board("urgent_stays_until_dismissed")
    card = out["later"]["cards"][0]
    assert (card["urgent"], card["bar"], card["glyph"], card["tone"], card["out"]) == (True, False, "!", "bad", False)
    assert out["wrongId"] == 1
    gone = out["dismissed"]["cards"][0]
    assert gone["out"] and gone["dismissed"]
    assert out["dismissed"]["last"] == f"Last alert · {out['time']}"


def test_at_most_three_cards_newest_full_and_the_oldest_normal_one_goes_first():
    out = run_board("at_most_three_and_an_urgent_card_is_kept")
    page = out["page"]
    assert [c["title"] for c in page["cards"]] == ["Backup done", "Build finished", "Server down"]
    assert [c["full"] for c in page["cards"]] == [True, False, False]
    assert page["last"] == f"Last alert · {out['time']}"  # "Reminder" collapsed into it


def test_tones_follow_the_title_words_and_a_backend_tone_wins():
    assert run_board("tones_and_glyphs")["cards"] == [
        ["Tests failed", "good", "✓"], ["Heads up", "bad", "!"], ["CI failed", "bad", "✕"]]


def test_private_cards_show_only_a_count_and_the_time():
    out = run_board("private_cards_have_no_title")
    urgent, normal = out["shown"]["cards"]
    assert (urgent["title"], urgent["body"], urgent["glyph"], urgent["tone"]) == ("3 new alerts", None, None, "")
    assert urgent["urgent"] and urgent["private"] and not urgent["bar"]
    assert (normal["title"], normal["time"], normal["bar"]) == ("1 new alert", out["time"], True)
    assert [c["title"] for c in out["after"]["cards"]] == ["3 new alerts"]
    assert out["after"]["last"] == f"Last alert · {out['time']}"  # no title in private mode


def test_going_private_swaps_the_card_at_once_and_leaves_no_title_anywhere():
    out = run_board("going_private_swaps_the_card_at_once")
    assert [(c["title"], c["private"]) for c in out["page"]["cards"]] == [("1 new alert", True)]
    assert out["page"]["last"] is None
    assert not [t for t in out["texts"] if "Bank code" in t]


def test_malformed_alerts_are_ignored():
    page = run_board("malformed_alerts_are_ignored")["page"]
    assert page["cards"] == [] and not page["tv"] and not page["alerting"]


def test_alert_text_is_shown_as_text():
    card = run_board("markup_is_shown_as_text")["card"]
    assert card["title"] == "<img src=x onerror=1>" and card["body"] == "<b>bold</b>"
    for name in FILES:
        assert ".innerHTML" not in (WEB_DIR / name).read_text(encoding="utf-8")


def test_a_card_counts_its_hold_from_its_own_time():
    out = run_board("a_card_from_a_reload_starts_part_way")
    assert out["card"]["delay"] == "-5999ms"  # the drain bar starts part-way
    assert out["before"] is False and out["out"] is True


def test_a_card_older_than_its_hold_goes_straight_to_the_last_line():
    out = run_board("an_old_card_goes_straight_to_the_last_line")
    assert out["page"]["cards"] == [] and out["page"]["last"] == f"Last alert · {out['oldTime']}"


def test_the_a_key_asks_the_server_to_dismiss_the_newest_card():
    out = run_board("the_a_key_sends_the_newest_id_only")
    assert out["noCard"] is False and out["other"] is False and out["repeat"] is True
    assert out["a"] is True and out["shiftA"] is True
    assert out["sent"] == [{"type": "alert_dismiss", "id": "a2"}] * 2
    assert out["still"] == 2  # it goes when the server's alert_dismiss comes back


def test_a_dropped_link_collapses_every_card_and_clears_the_rows():
    out = run_board("a_dropped_link_collapses_every_card")
    page = out["page"]
    assert page["cards"] == [] and page["last"] == f"Last alert · {out['time']}" and not page["alerting"]
    assert page["rows"] == [] and page["head"] == "" and not page["jobsOn"]
    assert out["tvBefore"] and not page["tv"]  # the TV size goes until the next alert says this face is the TV
    assert out["key"] is False and out["sent"] == []  # A does nothing with every card gone


def test_the_main_face_never_names_the_alert_on_the_last_line():
    # A privacy flip with no card up reaches the main face as nothing at all, so no title may be left there.
    out = run_board("privacy_flips_with_no_card_up")
    assert out["old"] == f"Last alert · {out['oldTime']}"
    assert out["held"] == f"Last alert · {out['time']}"
    assert out["page"]["last"] == f"Last alert · {out['time']}" and out["page"]["cards"] == []
    assert not [t for t in out["texts"] if any(w in t for w in ("Bank code", "CI failed", "Disk full"))]


def test_job_rows_show_the_count_and_the_newest_three_then_finished_ones_drop_off():
    out = run_board("job_rows")
    assert out["four"]["head"] == "4 jobs running"
    assert out["four"]["rows"] == [["running", "●", "the lint"], ["running", "●", "the backup"],
                                   ["running", "●", "the build"]]
    assert out["done"]["head"] == "" and out["done"]["jobsOn"]
    assert out["done"]["rows"] == [["finished", "✓", "the lint"], ["stopped", "–", "the backup"],
                                   ["stopped", "–", "the build"]]
    assert out["bad"] == ""  # malformed job messages change nothing
    assert out["later"]["rows"] == [] and not out["later"]["jobsOn"]


def test_a_side_screen_draws_only_its_own_tv_copy_and_only_when_v_moves():
    out = run_board("side_screen")
    assert out["other"]["cards"] == [] and not out["other"]["tv"]
    drawn = out["drawn"]
    assert [c["title"] for c in drawn["cards"]] == ["CI failed"] and drawn["tv"]
    assert drawn["last"] is None  # the newest alert is still a card
    assert drawn["head"] == "1 job running"
    assert drawn["rows"] == [["running", "●", "the build"], ["finished", "✓", "the tests"]]
    assert out["sameV"] == 1
    assert out["rowGone"] == [["running", "●", "the build"]]  # dropped at its `until`
    assert out["taken"]["cards"] == [] and out["taken"]["last"].startswith("Last alert · CI failed · ")
    assert out["selfHidden"] == [True]  # hidden after at + hold_s without waiting for the server
    cleared = out["cleared"]
    assert cleared["cards"] == [] and cleared["last"] is None and not cleared["tv"] and cleared["rows"] == []


def test_the_face_and_the_side_screen_wire_in_the_tv_board():
    app = web_text("app.js")
    assert 'case "alert":' in app and 'case "alert_dismiss":' in app and "tvBoard.handle(msg)" in app
    keys = app[app.index("if (confirmCard.key(e))"):]
    assert keys.index("tvBoard.key(e)") < keys.index("unlockAudio();")  # after the confirm card's Y / N
    assert "tvBoard.reset();" in app  # the link dropped
    assert 'params.has("alerts")' in app and '"alerts"' in app
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert '<span class="keys-alert"><kbd>A</kbd> dismiss alert</span>' in html
    for page in ("index.html", "screen.html"):
        text = (WEB_DIR / page).read_text(encoding="utf-8")
        at = [text.index(f'"/static/{name}"') for name in FILES]
        assert at == sorted(at) and at[-1] < text.rindex("<script src")
        assert "/static/alert-card.css" in text and "/static/tv-strip.css" in text
    screen = (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    assert "tvBoard.set(health.tv, myNumber)" in screen


def test_the_cards_keep_to_the_design():
    css = "".join((WEB_DIR / name).read_text(encoding="utf-8") for name in ("alert-card.css", "tv-strip.css"))
    assert "backdrop-filter:" not in css and "box-shadow var" not in css  # the glow moves by opacity only
    assert "--alert-body: 4vh;" in css and "--tvjob-size: 4vh;" in css  # the spec's 4% of the screen height
    assert "--alert-width: calc(var(--tv-safe-x) - var(--alert-right));" in css  # ends at 70vw
    assert "prefers-reduced-motion" in css and "z-index: 27;" in css
    assert not re.search(r"#ff8028|--confirm\b|--accent-think", css)  # never orange
    for name in FILES:  # nothing here can change the face's state or its colour
        source = (WEB_DIR / name).read_text(encoding="utf-8")
        assert "dataset.state" not in source and 'setProperty("--state' not in source
    js = (WEB_DIR / "alert-card.js").read_text(encoding="utf-8")
    assert "ALERT_MAX = 3;" in js and "HOLD_DEFAULT_S = 20;" in js and "OUT_MS = 300;" in js
    assert "--alert-out: 300ms;" in css


def test_the_face_uses_the_same_limits_as_the_server():
    cards = (WEB_DIR / "alert-card.js").read_text(encoding="utf-8")
    strip = (WEB_DIR / "tv-strip.js").read_text(encoding="utf-8")
    assert f"ALERT_MAX = {server.MAX_CARDS};" in cards and f"HOLD_DEFAULT_S = {server.HOLD_SECONDS};" in cards
    assert f"MAX_ROWS = {server.MAX_JOB_ROWS};" in strip and f"MAX_KEPT = {server.MAX_JOBS_KEPT};" in strip
    assert f"ROW_HOLD_MS = {server.HOLD_SECONDS * 1000};" in strip
