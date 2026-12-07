"""ARVEX's browser windows in parallel (#1035): the pool, the background fills, the label and the new-window calls.

Fake pages and a fake connector throughout: no Chrome, no Playwright, no screens.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from arvex.browser import pool as pool_mod
from arvex.browser.chrome import Chrome
from arvex.browser.label import MAX_TASK, label_script, label_text, set_label
from arvex.browser.pool import (
    DONE,
    FAILED,
    FILLING,
    READY,
    STOPPED,
    WAITING_YES,
    PoolFull,
)
from arvex.browser.session import NEW_WINDOW_TIMEOUT, BrowserUnavailable, PlaywrightConnector

from .browser_fakes import FakePage, make_pool

FORM = [("Title", "x"), ("Hourly rate", "30")]


async def open_two(pool):
    first = await pool.open("upwork", "filling Upwork profile")
    second = await pool.open("fiverr", "filling Fiverr gig")
    return first, second


# Windows, the cap and the screens


async def test_two_sites_get_two_windows_with_their_own_sessions():
    pool, page, fake = make_pool(screens=[3, 4])
    first, second = await open_two(pool)
    assert first.session is pool.primary and second.session is not first.session
    assert len(fake.opened) == 1  # window one is the old path, window two is new
    assert second.session.page is fake.opened[0][2] and second.session.page is not page
    assert [w.key for w in pool.live()] == ["upwork", "fiverr"]
    assert (first.screen, second.screen) == (3, 4)


async def test_a_fourth_window_is_refused_and_nothing_opens():
    pool, _, fake = make_pool()
    await pool.open("upwork", "a")
    await pool.open("fiverr", "b")
    await pool.open("github", "c")
    opened = len(fake.opened)
    with pytest.raises(PoolFull) as full:
        await pool.open("gumroad", "d")
    assert full.value.line == ("I'm already running three windows: Upwork, Fiverr and GitHub. "
                               "Say stop on one first.")
    assert len(fake.opened) == opened and "gumroad" not in pool.windows


async def test_a_window_closed_by_hand_frees_its_place():
    pool, _, fake = make_pool()
    await pool.open("upwork", "a")
    fiverr = await pool.open("fiverr", "b")
    await pool.open("github", "c")
    fiverr.session.page.closed = True  # Dilshan closes it
    assert [w.key for w in pool.live()] == ["upwork", "github"]
    assert (await pool.open("gumroad", "d")).key == "gumroad"


async def test_at_the_limit_a_stopped_window_goes_to_the_new_site():
    pool, _, fake = make_pool()
    await pool.open("upwork", "a")
    fiverr = await pool.open("fiverr", "b")
    await pool.open("github", "c")
    for w in pool.live():
        w.state = DONE  # three filled forms waiting for Dilshan: none is navigated away from
    with pytest.raises(PoolFull):
        await pool.open("gumroad", "d")
    page = fiverr.session.page
    assert pool.stop_line(pool.abort("fiverr"), one=True) == "Stopped Fiverr. The window's still open."
    gumroad = await pool.open("gumroad", "selling a template")
    assert gumroad is fiverr and gumroad.key == "gumroad" and gumroad.state == READY
    assert len(fake.opened) == 2 and fiverr.session.page is page  # no fourth Chrome window
    assert ("goto", "https://gumroad.com/") in page.actions and "selling a template" in page.init_scripts[-1]
    assert [w.key for w in pool.live()] == ["upwork", "github", "gumroad"]
    with pytest.raises(PoolFull):  # the other two still wait for him
        await pool.open("fiverr", "b")


async def test_at_the_limit_a_window_still_filling_is_not_taken():
    pool, _, fake = make_pool()
    for key in ("upwork", "fiverr", "github"):
        await pool.open(key, key)
    fiverr = pool.get("fiverr")
    fiverr.state = STOPPED
    fiverr.session.busy = True  # the stop hasn't reached the fill yet
    with pytest.raises(PoolFull):
        await pool.open("gumroad", "d")
    assert pool.get("fiverr") is fiverr


async def test_a_bare_stop_never_frees_a_finished_form_for_the_next_site():
    pool, _, fake = make_pool()
    for key in ("upwork", "fiverr", "github"):
        await pool.open(key, key)
    upwork, fiverr, github = pool.get("upwork"), pool.get("fiverr"), pool.get("github")
    upwork.state = fiverr.state = DONE  # filled, not saved, waiting for Dilshan
    github.state = FILLING
    assert len(pool.abort()) == 3
    assert (upwork.state, fiverr.state, github.state) == (DONE, DONE, STOPPED)
    gumroad = await pool.open("gumroad", "d")
    assert gumroad is github  # only the window stopped mid-fill goes to the new site
    assert (pool.get("upwork"), pool.get("fiverr")) == (upwork, fiverr)
    assert (upwork.state, fiverr.state) == (DONE, DONE)


async def test_a_window_closed_by_hand_is_not_reopened_quietly():
    pool, _, fake = make_pool()
    await open_two(pool)
    second = pool.get("fiverr")
    second.session.page.closed = True
    with pytest.raises(BrowserUnavailable) as err:
        await second.session.read()
    assert "closed the Fiverr window" in err.value.line
    assert len(fake.opened) == 1


async def test_screens_go_in_order_share_the_last_and_skip_the_face():
    pool, _, fake = make_pool(screens=[2, 3, 4], face=2)
    for key in ("upwork", "fiverr", "github"):
        await pool.open(key, key)
    assert [w.screen for w in pool.live()] == [3, 4, 4]
    assert [spot for spot, _, _ in fake.opened] == [(4000, 0), (4000, 0)]
    only_face, _, _ = make_pool(screens=[2], face=2)
    assert only_face.screen_for(0) is None


async def test_no_screen_list_leaves_the_position_to_chrome():
    pool, _, fake = make_pool()
    await open_two(pool)
    assert fake.opened[0][0] is None and pool.get("fiverr").screen is None


async def test_one_window_still_navigates_in_place():
    pool, page, fake = make_pool()
    await pool.open("github")
    window = await pool.open("upwork")
    assert fake.opened == [] and window.session is pool.primary
    assert [w.key for w in pool.live()] == ["upwork"]
    assert [a for a in page.actions if a[0] == "goto"] == [("goto", "https://github.com/"),
                                                            ("goto", "https://www.upwork.com/")]


async def test_a_site_that_has_a_window_is_reused():
    pool, _, fake = make_pool(screens=[3, 4])
    first, _ = await open_two(pool)
    again = await pool.open("upwork", "something else")
    assert again is first and again.line == "Upwork's already open on screen 3. I'll use that one."
    assert len(fake.opened) == 1


async def test_a_failed_open_leaves_no_window_behind():
    pool, _, fake = make_pool()
    await pool.open("upwork", "a")

    async def broken(position, label):
        raise BrowserUnavailable("nope")

    pool.connector.new_window = broken
    with pytest.raises(BrowserUnavailable):
        await pool.open("fiverr", "b")
    assert [w.key for w in pool.live()] == ["upwork"]


# Parallel fills


async def test_fills_in_two_windows_interleave():
    pool, page, fake = make_pool()
    first, second = await open_two(pool)
    page.fill_delay = fake.opened[0][2].fill_delay = 0.01
    order = []
    for p, name in ((page, "upwork"), (fake.opened[0][2], "fiverr")):
        original = p.locator

        def spy(selector, original=original, name=name):
            order.append(name)
            return original(selector)

        p.locator = spy
    pool.start_fill(first, FORM)
    pool.start_fill(second, FORM)
    assert first.state == FILLING and second.state == FILLING
    for _ in range(100):
        await asyncio.sleep(0.01)
        if first.state == DONE and second.state == DONE:
            break
    assert first.state == DONE and second.state == DONE
    assert order[:2] != order[:1] * 2 and set(order) == {"upwork", "fiverr"}  # not one window, then the other
    assert [a[0] for a in page.actions if a[0] == "fill"] == ["fill", "fill"]


async def test_a_second_fill_on_a_busy_window_is_refused():
    pool, page, _ = make_pool()
    first, _ = await open_two(pool)
    page.fill_delay = 0.05
    pool.start_fill(first, FORM)
    with pytest.raises(BrowserUnavailable) as err:
        pool.start_fill(first, FORM)
    assert "still being filled" in err.value.line
    await asyncio.sleep(0.3)


async def test_finish_line_is_said_once_and_a_dropped_one_shows_in_the_status():
    said = []

    async def say(line):
        said.append(line)
        return False  # ARVEX was busy

    pool, page, fake = make_pool(say=say)
    first, second = await open_two(pool)
    pool.start_fill(first, [("Title", "x"), ("Start date", "Monday")])
    pool.start_fill(second, FORM)
    await asyncio.sleep(0.1)
    assert sorted(said) == ["Fiverr's filled and waiting for you, sir.",
                            "Upwork's filled, sir. I left one blank for you."]
    assert pool.status() == ("Two windows. Upwork: filled and waiting for you to check. I left one blank. "
                             "Fiverr: filled and waiting for you to check.")


async def test_a_fill_that_breaks_marks_the_window_and_says_so():
    said = []

    async def say(line):
        said.append(line)
        return True

    pool, page, _ = make_pool(say=say)
    first, _ = await open_two(pool)

    async def boom(script):
        raise RuntimeError("page crashed with secret text")

    page.evaluate = boom
    pool.start_fill(first, FORM)
    await asyncio.sleep(0.05)
    assert first.state == FAILED and said == ["Upwork hit a snag, so I've stopped that window."]


async def test_a_job_that_cannot_start_leaves_the_window_as_it_was():
    def full(label, func):
        raise RuntimeError("Too many jobs are running at once.")

    pool, _, _ = make_pool(start_job=full)
    first, _ = await open_two(pool)
    with pytest.raises(BrowserUnavailable):
        pool.start_fill(first, FORM)
    assert first.state == READY


async def test_the_fill_runs_as_a_job_so_the_kill_switch_reaches_it():
    started = []

    def start(label, func):
        started.append(label)
        return "id"

    pool, _, _ = make_pool(start_job=start)
    first, _ = await open_two(pool)
    pool.start_fill(first, FORM)
    assert started == ["browser: filling Upwork"]


async def test_a_cancelled_fill_marks_the_window_stopped():
    pool, page, _ = make_pool()
    first, _ = await open_two(pool)
    page.fill_delay = 0.05
    work = {}

    def start(label, func):
        work["task"] = asyncio.create_task(func())
        return "id"

    pool.start_job = start
    pool.start_fill(first, FORM)
    await asyncio.sleep(0.01)
    work["task"].cancel()
    with pytest.raises(asyncio.CancelledError):
        await work["task"]
    assert first.state == STOPPED


# Stopping and status


async def test_stop_one_stops_only_that_window():
    pool, page, fake = make_pool()
    first, second = await open_two(pool)
    page.fill_delay = fake.opened[0][2].fill_delay = 0.01
    items = [(f"F{i}", "v") for i in range(6)]
    page.fields = fake.opened[0][2].fields = [{"label": f"F{i}"} for i in range(6)]
    pool.start_fill(first, items)
    pool.start_fill(second, items)
    await asyncio.sleep(0.025)
    stopped = pool.abort("fiverr")
    assert [w.key for w, _ in stopped] == ["fiverr"]
    assert "Stopped Fiverr" in pool.stop_line(stopped, one=True)
    await asyncio.sleep(0.2)
    assert second.state == STOPPED and first.state == DONE
    assert len([a for a in page.actions if a[0] == "fill"]) == 6  # Upwork carried on


async def test_stop_all_stops_every_window_and_they_stay_open():
    pool, page, fake = make_pool()
    first, second = await open_two(pool)
    stopped = pool.abort()
    assert len(stopped) == 2
    assert pool.stop_line(stopped, one=False) == "Stopped both windows. They're still open for you."
    assert not page.closed and not fake.opened[0][2].closed
    third = await pool.open("github", "c")
    all3 = pool.abort()
    assert pool.stop_line(all3, one=False) == "Stopped all three windows. They're still open for you."
    assert third.key == "github"


async def test_status_lists_each_window_in_the_order_they_opened():
    pool, page, fake = make_pool()
    first, second = await open_two(pool)
    assert pool.status() == "Two windows. Upwork: open, nothing to fill yet. Fiverr: open, nothing to fill yet."
    first.state = FILLING
    first.session.busy, first.session.progress = True, (6, 9)
    second.state = WAITING_YES
    pool._buttons["fiverr"] = "Save"
    assert pool.status() == ("Two windows. Upwork: six of nine fields filled. "
                             "Fiverr: waiting for your yes to press Save.")


async def test_status_says_a_window_closed_by_hand_once():
    pool, _, fake = make_pool()
    await open_two(pool)
    pool.get("fiverr").session.page.closed = True
    pool.live()
    assert "Fiverr: you closed that one." in pool.status()
    assert "Fiverr" not in pool.status()


# One yes at a time


async def test_second_click_question_waits_for_the_first():
    pool, _, _ = make_pool()
    first, second = await open_two(pool)
    log = []
    gate = asyncio.Event()

    async def ask_first():
        log.append("first asks")
        await gate.wait()
        log.append("first answered")
        return True

    async def ask_second():
        log.append("second asks")
        return False

    a = asyncio.create_task(pool.confirm(first, "Save", ask_first))
    await asyncio.sleep(0.01)
    b = asyncio.create_task(pool.confirm(second, "Publish", ask_second))
    await asyncio.sleep(0.01)
    assert log == ["first asks"] and first.state == WAITING_YES and second.state != WAITING_YES
    gate.set()
    assert await a is True and await b is False
    assert log == ["first asks", "first answered", "second asks"]
    assert first.state == READY and second.state == READY


async def test_a_question_that_waits_too_long_presses_nothing(monkeypatch):
    monkeypatch.setattr(pool_mod, "CONFIRM_WAIT", 0.02)
    pool, _, _ = make_pool()
    first, second = await open_two(pool)
    release = asyncio.Event()

    async def slow():
        await release.wait()
        return True

    async def never():
        raise AssertionError("must not be asked")

    a = asyncio.create_task(pool.confirm(first, "Save", slow))
    await asyncio.sleep(0.005)
    assert await pool.confirm(second, "Publish", never) is None
    release.set()
    await a


async def test_a_question_that_raises_frees_the_queue():
    pool, _, _ = make_pool()
    first, second = await open_two(pool)

    async def broken():
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        await pool.confirm(first, "Save", broken)

    async def yes():
        return True

    assert await pool.confirm(second, "Publish", yes) is True


# The title label


def test_label_is_cut_cleaned_and_falls_back_to_the_site():
    assert label_text("filling Upwork profile", "Upwork") == "ARVEX: filling Upwork profile · "
    assert label_text(None, "Fiverr") == "ARVEX: Fiverr · "
    assert label_text("   ", "Fiverr") == "ARVEX: Fiverr · "
    assert len(label_text("x" * 200, "Fiverr")) == len("ARVEX:  · ") + MAX_TASK
    assert "·" not in label_text("a · b", "S")[len("ARVEX: "):-3]


def test_label_text_reaches_the_page_as_a_string_never_as_code():
    nasty = label_text('"); alert(1); ("', "S")
    script = label_script(nasty)
    assert 'window.__arvexLabel = "ARVEX: alert 1 \\u00b7 ";' in script  # quotes and brackets never get through
    assert script.count("window.__arvexLabel = ") == 1 and "window.__arvexLabel = \"ARVEX:" in script


async def test_the_label_is_set_now_and_for_every_later_page():
    page = FakePage()
    assert await set_label(page, "ARVEX: x · ") is True
    assert len(page.init_scripts) == 1 and page.scripts and "__arvexLabel" in page.scripts[0]

    async def refuse(script):
        raise RuntimeError("closed")

    page.add_init_script = refuse
    assert await set_label(page, "ARVEX: x · ") is False  # logged, not raised


async def test_the_first_window_is_labelled_only_when_a_task_is_given():
    pool, page, fake = make_pool()
    await pool.open("upwork")
    assert page.init_scripts == []
    pool2, page2, fake2 = make_pool()
    await pool2.open("upwork", "filling Upwork profile")
    assert "ARVEX: filling Upwork profile" in page2.init_scripts[0]
    await pool2.open("fiverr", "filling Fiverr gig")
    assert "ARVEX: filling Fiverr gig" in fake2.opened[0][1]


# No focus stealing: what the connector asks Chrome to do


class FakeCdp:
    def __init__(self, context, fail=()):
        self.calls = []
        self.context = context
        self.fail = fail
        self.detached = False

    async def send(self, method, params=None):
        self.calls.append((method, params))
        if method in self.fail:
            raise RuntimeError(method)
        if method == "Target.createTarget":
            self.context.pages.append(FakePage(url=params["url"]))
            return {"targetId": "T1"}
        if method == "Browser.getWindowForTarget":
            return {"windowId": 7}
        return {}

    async def detach(self):
        self.detached = True


class AttachedConnector(PlaywrightConnector):
    """A connector already attached to a fake Chrome."""

    def __init__(self, tmp_path, cdp):
        super().__init__(Chrome(tmp_path, find=lambda: None))
        self.cdp = cdp
        self._browser = SimpleNamespace(new_browser_cdp_session=self._session)

    async def _session(self):
        return self.cdp

    async def __call__(self):
        return self.cdp.context, self.cdp.context.pages[0]


def new_connector(tmp_path, **kw):
    context = SimpleNamespace(pages=[FakePage()])
    return AttachedConnector(tmp_path, FakeCdp(context, **kw)), context


async def test_a_new_window_opens_in_the_background_and_asks_for_nothing_else(tmp_path):
    connector, context = new_connector(tmp_path)
    ctx, page = await connector.new_window((3840, 0), "ARVEX: x · ")
    methods = [m for m, _ in connector.cdp.calls]
    assert methods == ["Target.createTarget", "Browser.getWindowForTarget", "Browser.setWindowBounds"]
    create = connector.cdp.calls[0][1]
    assert create["newWindow"] is True and create["background"] is True
    assert create["url"].startswith("about:blank#arvex-")
    assert connector.cdp.calls[2][1] == {"windowId": 7, "bounds": {"left": 3840, "top": 0, "windowState": "normal"}}
    assert page is context.pages[1] and connector.cdp.detached
    assert page.init_scripts and "ARVEX: x" in page.init_scripts[0]


async def test_a_window_that_cannot_be_moved_still_opens(tmp_path):
    connector, context = new_connector(tmp_path, fail=("Browser.setWindowBounds",))
    _, page = await connector.new_window((1, 2), "ARVEX: x · ")
    assert page is context.pages[1] and connector.cdp.detached


async def test_no_position_means_no_move_calls(tmp_path):
    connector, _ = new_connector(tmp_path)
    await connector.new_window(None, "ARVEX: x · ")
    assert [m for m, _ in connector.cdp.calls] == ["Target.createTarget"]


async def test_a_window_that_never_appears_times_out_with_one_line(tmp_path, monkeypatch):
    import arvex.browser.session as session_mod

    connector, context = new_connector(tmp_path)

    async def vanish(method, params=None):
        return {"targetId": "T1"}

    connector.cdp.send = vanish
    monkeypatch.setattr(session_mod, "NEW_WINDOW_TIMEOUT", 0.05)
    with pytest.raises(BrowserUnavailable):
        await connector.new_window(None, "x")
    assert connector.cdp.detached and NEW_WINDOW_TIMEOUT > 1
