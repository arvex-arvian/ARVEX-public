"""HQ must keep everything the old office pages had (#1449).

docs/design/hq-parity.json lists every feature of /office/ and /office/bugs/, and what only HQ has. This renders HQ
from one fixture of real-shaped feed files (tests/fixtures/hq_parity) and checks each item: it is shown, it shows the
fixture's values and not a placeholder, and HQ reloads it at least as often as the old page did. An item still to be
built is marked xfail with its ticket; xfail is strict, so the PR that builds it has to remove the mark.
"""

import functools
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.hq_files import hq_css

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"
FIXTURES = Path(__file__).with_name("fixtures") / "hq_parity"
LIST = ROOT / "docs" / "design" / "hq-parity.json"
OLD_LIST = ROOT / "docs" / "design" / "hq-office-live-parity.md"

PAGES = {"/office/", "/office/bugs/", "hq-only"}
VIEWS = {"live", "charts", "earn", "watch"}
FIELDS = {"id", "page", "name", "from", "view", "hook", "until", "shows", "rate_s", "poller", "xfail"}
# what a tab says when it has no data: never acceptable for an item the fixture has data for
PLACEHOLDERS = ("no readings yet", "not connected", "no feed", "example data")
# where an item ends when it doesn't say: the next section, tile or chart
ENDS = ("<h3", "<section", "data-tile=", "data-chart=")


def _items() -> list[dict]:
    return json.loads(LIST.read_text(encoding="utf-8"))["items"]


@functools.cache  # the harness output is the same for every test: run it once, a crash included
def _run_harness(hq: Path = HQ) -> dict:
    node = shutil.which("node")
    if node is None:
        return {"skip": "node isn't installed"}
    try:
        done = subprocess.run([node, str(Path(__file__).with_name("hq_parity_harness.js")), str(hq), str(FIXTURES)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        return json.loads(done.stdout)
    except subprocess.CalledProcessError as e:
        return {"fatal": f"the harness exited with {e.returncode}:\n{e.stderr}"}
    except subprocess.TimeoutExpired:
        return {"fatal": "the harness took longer than 60 s"}
    except json.JSONDecodeError as e:
        return {"fatal": f"the harness printed no JSON: {e}"}


def _hq() -> dict:
    hq = _run_harness()
    if "skip" in hq:
        pytest.skip(hq["skip"])
    if "fatal" in hq:
        pytest.fail(hq["fatal"], pytrace=False)
    return hq


def _part(item: dict, html: str) -> str | None:
    """The item's own part of its tab: from its hook to its `until`, or to the next section, tile or chart."""
    start = html.find(item["hook"])
    if start < 0:
        return None
    after = start + len(item["hook"])
    ends = [item["until"]] if "until" in item else ENDS
    found = [i for i in (html.find(e, after) for e in ends) if i >= 0]
    return html[start:min(found, default=len(html))]


def _problems(item: dict, views: dict, timers: dict) -> list[str]:
    """Everything wrong with one item on HQ, in plain words; empty when HQ has it."""
    part = _part(item, views.get(item["view"], ""))
    if part is None:
        return [f"not shown: {item['hook']!r} isn't on the {item['view']} tab"]
    low = part.lower()
    out = [f"doesn't show {s!r}" for s in item["shows"] if s.lower() not in low]
    out += [f"says {p!r}" for p in PLACEHOLDERS if re.search(rf"\b{p}\b", low)]
    if "rate_s" in item:
        every = timers.get(item["poller"])
        if every is None:
            out.append(f"nothing reloads it: no setInterval({item['poller']}, ...) in hq.js")
        elif every > item["rate_s"] * 1000:
            out.append(f"reloads every {every / 1000:g} s, the old page every {item['rate_s']:g} s")
    return out


def _cases() -> list:
    return [pytest.param(item, id=item["id"],
                         marks=[pytest.mark.xfail(strict=True, reason=item["xfail"])] if "xfail" in item else [])
            for item in _items()]


@pytest.mark.parametrize("item", _cases())
def test_hq_has_it(item):
    assert _problems(item, _hq()["views"], _hq()["timers"]) == []


def test_every_tab_renders_without_an_error():
    hq = _hq()
    assert hq["errors"] == []
    for view in VIEWS:
        assert len(hq["views"][view]) > 1000, view


# ---- the guard itself: each way of losing an item turns it red --------------------------------------------------

def _built() -> list[dict]:
    return [i for i in _items() if "xfail" not in i]


def test_removing_any_item_from_hq_turns_it_red():
    views, timers = _hq()["views"], _hq()["timers"]
    for item in _built():
        gone = {**views, item["view"]: views[item["view"]].replace(item["hook"], "")}
        assert _problems(item, gone, timers), item["id"]


def test_a_placeholder_instead_of_the_value_turns_it_red():
    views, timers = _hq()["views"], _hq()["timers"]
    item = next(i for i in _items() if i["id"] == "bugs-money-line")
    blank = views["watch"].replace("US$0.050 today", "No readings yet")
    assert "says 'no readings yet'" in _problems(item, {**views, "watch": blank}, timers)


def test_slower_vitals_turn_it_red():
    vitals = next(i for i in _items() if i["id"] == "bugs-vitals-every-second")
    views = _hq()["views"]
    assert _problems(vitals, views, {"loadFeeds": 60_000}) == ["reloads every 60 s, the old page every 1 s"]
    assert _problems(vitals, views, {"loadFeeds": 1_000}) == []
    assert _problems(vitals, views, {}) == ["nothing reloads it: no setInterval(loadFeeds, ...) in hq.js"]


def test_the_timers_are_read_from_hq():
    # the rate check is only as good as this: each poller the list names is found with its real interval
    timers = _hq()["timers"]
    assert timers["watchTick"] == 1000
    assert timers["loadFeeds"] > 0 and timers["loadData"] > 0
    assert {i["poller"] for i in _items() if "poller" in i} <= set(timers)


def _hq_copy(tmp_path: Path, edit: Callable[[str], str]) -> Path:
    """A copy of dashboard/hq with hq.js changed by `edit`."""
    _hq()  # skips without node
    copy = tmp_path / "hq"
    shutil.copytree(HQ, copy)
    src = (copy / "hq.js").read_text(encoding="utf-8")
    (copy / "hq.js").write_text(edit(src), encoding="utf-8")
    return copy


@pytest.mark.parametrize("poller", ["()=>loadFeeds()", "() => { loadFeeds(); }"])
def test_a_poller_written_as_an_arrow_with_a_worked_out_interval_is_read(tmp_path, poller):
    # the way #1446 may write the vitals fix: still found, and at its fastest interval when set up twice
    old = "setInterval(loadFeeds,FEED.pollMs)"
    assert old in (HQ / "hq.js").read_text(encoding="utf-8")
    copy = _hq_copy(tmp_path, lambda src: src.replace(old, f"setInterval({poller},Math.min(FEED.pollMs,1000));{old}"))
    hq = _run_harness(copy)
    assert hq["errors"] == []
    assert hq["timers"]["loadFeeds"] == 1000


def test_a_harness_crash_fails_once_with_its_error(tmp_path):
    copy = _hq_copy(tmp_path, lambda src: "throw new Error('broken on load');\n" + src)
    hq = _run_harness(copy)
    assert "broken on load" in hq["fatal"]
    assert _run_harness(copy) is hq  # kept: the other tests report it without running node again


def test_a_placeholder_only_counts_as_whole_words():
    item = next(i for i in _items() if i["id"] == "bugs-money-line")
    views = {"watch": item["hook"] + " " + " ".join(item["shows"]) + " No feedback yet"}
    assert _problems(item, views, {}) == []
    views = {"watch": item["hook"] + " " + " ".join(item["shows"]) + " No feed"}
    assert _problems(item, views, {}) == ["says 'no feed'"]


# ---- LIVE's ticket filters and the charts' guard (#1233) ---------------------------------------------------------

def test_a_chip_per_stage_with_counts_that_match_its_list():
    live = _hq()["live"]
    assert live["chips"] == [["All", 7], ["Working now", 1], ["In review", 1], ["Waiting", 3], ["Blocked", 1],
                             ["Failed", 1], ["Priority", 1], ["Late", 1]]
    assert live["chipRows"] == dict(live["chips"])  # each chip's count is the number of rows its list shows


def test_a_stage_with_no_tickets_has_no_chip_unless_it_is_picked():
    empty = _hq()["live"]["emptyStage"]
    assert "Held" not in empty["off"]
    assert "Held" in empty["picked"]  # picked before it emptied: still shown, so the list says which chip is on
    assert "No tickets match." in empty["list"]


def test_search_finds_number_title_developer_owner_and_kind_ignoring_case():
    search = _hq()["live"]["search"]
    assert search["ava"] == [1505]  # developer
    assert search["BEN"] == [1502]
    assert search["frontend"] == [1501]  # owner and the role on it
    assert sorted(search["bug"]) == [1502, 1504, 1505]  # kind
    assert search["#1503"] == [1503]
    assert search["  phone "] == [1502]  # title, spaces around it ignored
    assert search["nobody-by-this-name"] == []
    assert "No tickets match." in _hq()["live"]["noMatch"]


def test_show_more_adds_40_rows_and_hides_when_all_are_shown():
    # 100 tickets: 5 first, then 45, 85, and all 100 with the button gone
    assert _hq()["live"]["more"] == [[5, True], [45, True], [85, True], [100, False]]


def test_the_chip_search_and_rows_shown_survive_the_reload():
    live = _hq()["live"]
    assert live["before"] == {"rows": [1502], "on": "In review", "search": "ben"}
    assert live["after"] == live["before"]


def test_a_history_the_charts_cannot_draw_leaves_a_line_not_an_error():
    bad = _hq()["live"]["badRange"]
    assert not bad.startswith("threw"), bad
    assert "Charts unavailable" in bad


def test_the_date_boxes_use_a_valid_font():
    css = hq_css()
    assert "font:12px inherit" not in css  # a shorthand with inherit in it is dropped whole
    assert ".hr-custom input{" in css and "font:inherit;font-size:12px" in css


def test_the_theme_is_dark_by_default_and_the_choice_is_saved():
    theme = _hq()["live"]["theme"]
    assert theme["start"] == "dark"
    assert theme["light"] == ["light", "light"]
    assert theme["odd"] == ["dark", "light"]  # an odd value is dark; only a pick is saved


# ---- the list itself ---------------------------------------------------------------------------------------------

def test_the_list_is_well_formed():
    items = _items()
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for item in items:
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", item["id"]), item["id"]
        assert item["page"] in PAGES, item["id"]
        assert item["view"] in VIEWS, item["id"]
        assert item["name"] and item["hook"] and item["from"], item["id"]
        assert item["shows"], f"{item['id']}: say which fixture values it shows"
        assert ("rate_s" in item) == ("poller" in item), item["id"]
        if "xfail" in item:
            assert re.fullmatch(r"#\d+", item["xfail"]), item["id"]
        assert set(item) <= FIELDS, item["id"]


def test_every_old_page_has_items():
    pages = {i["page"] for i in _items()}
    assert pages == PAGES


def test_what_only_hq_has_is_listed():
    hooks = {i["hook"] for i in _items() if i["page"] == "hq-only"}
    assert {'data-section="hearing"', 'data-section="deep"'} <= hooks


def test_the_old_checklist_is_folded_in():
    # the 21 numbered lines of hq-office-live-parity.md (3 Nov), each in at least one item
    numbered = re.findall(r"^(\d+)\. ", OLD_LIST.read_text(encoding="utf-8"), re.M)
    assert numbered == [str(n) for n in range(1, 22)]
    cited = {int(m) for i in _items() for f in i["from"] for m in re.findall(r"hq-office-live-parity\.md (\d+)", f)}
    assert cited == set(range(1, 22))


def test_vitals_are_listed_at_one_second():
    # the old page's rate; relaxing it here would let slow vitals pass
    vitals = next(i for i in _items() if i["id"] == "bugs-vitals-every-second")
    assert vitals["rate_s"] == 1 and vitals["view"] == "watch"
