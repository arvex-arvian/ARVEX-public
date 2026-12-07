"""ARVEX's own browser (#893): field and button rules, Chrome's command line, and the session on a fake page."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from arvex.browser import chrome as chrome_mod
from arvex.browser.chrome import FORBIDDEN_FLAGS, Chrome, chrome_command, read_active_port
from arvex.browser.fields import (
    Field,
    FillReport,
    find_by_label,
    is_harmless_button,
    is_risky_button,
    is_sensitive,
    report_line,
)
from arvex.browser.session import (
    NO_CHROME,
    NO_PLAYWRIGHT,
    NOTHING_OPEN,
    OFF_LIST,
    BrowserUnavailable,
    PlaywrightConnector,
)

from .browser_fakes import FakePage, make_session


def run(coro):
    return asyncio.run(coro)


# Risky buttons: one test per word


@pytest.mark.parametrize("name", ["Submit", "submit proposal", "Send", "SEND message", "Post", "Post job", "Pay",
                                  "Pay now", "Buy", "Buy now", "Delete", "Delete account", "Apply",
                                  "Apply now", "Sign up", "sign-up", "Signup free", "Place order", "Publish",
                                  "Sign in", "Continue with Google", "Confirm", "Checkout", "Check out", "Purchase",
                                  "Subscribe", "Authorize app", "Allow access", "Log in", "Remove", "Accept offer",
                                  "I agree", "Register", "Share"])
def test_risky_buttons(name):
    assert is_risky_button(name)


@pytest.mark.parametrize("name", ["Show more", "next page", "Close", "  Read  more "])
def test_harmless_buttons(name):
    assert is_harmless_button(name)


@pytest.mark.parametrize("name", ["Continue", "Save draft", "Next and submit", "Close account", "Search and buy", ""])
def test_everything_else_is_not_harmless(name):
    assert not is_harmless_button(name)


@pytest.mark.parametrize("name", ["Save draft", "Continue", "Next", "Cancel", "Preview", "Posted jobs list",
                                  "Applet", "Sender settings", ""])
def test_safe_buttons(name):
    assert not is_risky_button(name)


# Sensitive fields: each kind


@pytest.mark.parametrize("field, why", [
    (Field("1", "Your secret", kind="password"), "password"),
    (Field("1", "Number", autocomplete="cc-number"), "card"),
    (Field("1", "Expiry", autocomplete="billing cc-exp"), "card"),
    (Field("1", "Verification", autocomplete="one-time-code"), "code"),
    (Field("1", "Password"), "password"),
    (Field("1", "", name="passwd"), "password"),
    (Field("1", "Card number"), "card"),
    (Field("1", "CVV"), "card"),
    (Field("1", "", id="cvc"), "card"),
    (Field("1", "Enter the code we sent"), "code"),
    (Field("1", "", placeholder="Captcha"), "captcha"),
    (Field("1", "", aria_label="Type the CAPTCHA"), "captcha"),
    (Field("1", "Postal code"), "code"),  # fail safe in v1, on purpose
    (Field("1", "Promo code"), "code"),
])
def test_sensitive_fields(field, why):
    assert is_sensitive(field) == why


@pytest.mark.parametrize("field", [Field("1", "Title"), Field("1", "Hourly rate"), Field("1", "Email", kind="email"),
                                   Field("1", "Passport country"), Field("1", "Cover letter", kind="textarea")])
def test_ordinary_fields(field):
    assert is_sensitive(field) is None


def test_find_by_label_prefers_exact_then_contains():
    fields = [Field("1", "Job title"), Field("2", "Title"), Field("3", "", placeholder="Your hourly rate")]
    assert find_by_label(fields, "title").ref == "2"
    assert find_by_label(fields, "hourly rate").ref == "3"
    assert find_by_label(fields, "Start date") is None
    assert find_by_label(fields, "  ") is None


def test_report_names_labels_never_values():
    report = FillReport(filled=["Title", "Hourly rate"], skipped=[("Password", "password")],
                        not_found=["Start date"], total=4)
    line = report_line(report)
    assert line == ("Filled 2 fields. I skipped Password, which is yours to type, and couldn't find Start date. "
                    "It's ready for you to check and submit.")


def test_report_cuts_long_label_lists():
    line = report_line(FillReport(filled=[], not_found=list("ABCDE"), total=5))
    assert "couldn't find A, B, C and 2 more" in line


# Chrome's command line and port


def test_command_line_uses_own_profile_and_local_port(tmp_path):
    args = chrome_command("chrome.exe", tmp_path / "prof", 0, (1920, 0))
    assert args[0] == "chrome.exe"
    assert f"--user-data-dir={(tmp_path / 'prof').resolve()}" in args
    assert "--remote-debugging-port=0" in args
    assert "--window-position=1920,0" in args
    assert args[-1] == "about:blank"
    assert not any(a.startswith(FORBIDDEN_FLAGS) for a in args)
    assert not any("user-agent" in a or "headless" in a for a in args)


def test_command_line_rejects_a_bad_port(tmp_path):
    with pytest.raises(ValueError):
        chrome_command("chrome.exe", tmp_path, 70000)


def test_read_active_port(tmp_path):
    assert read_active_port(tmp_path) is None
    (tmp_path / "DevToolsActivePort").write_text("51234\n/devtools/browser/abc\n", encoding="utf-8")
    assert read_active_port(tmp_path) == 51234
    (tmp_path / "DevToolsActivePort").write_text("nonsense", encoding="utf-8")
    assert read_active_port(tmp_path) is None


def test_start_new_waits_for_the_port(tmp_path):
    started = []

    def start(args):
        started.append(args)
        (tmp_path / "DevToolsActivePort").write_text("40000\n/x\n", encoding="utf-8")

    chrome = Chrome(tmp_path, 0, find=lambda: "C:/chrome.exe", start=start)
    (tmp_path / "DevToolsActivePort").write_text("39999\n/old\n", encoding="utf-8")  # stale: removed first
    assert run(chrome.start_new()) == 40000
    assert started and started[0][0] == "C:/chrome.exe"


def test_start_new_without_chrome(tmp_path):
    chrome = Chrome(tmp_path, find=lambda: None, start=lambda args: None)
    with pytest.raises(chrome_mod.ChromeMissing):
        run(chrome.start_new())


def test_missing_playwright_is_one_line(tmp_path, monkeypatch):
    import builtins

    real = builtins.__import__

    def no_playwright(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    with pytest.raises(BrowserUnavailable) as err:
        run(PlaywrightConnector(Chrome(tmp_path, find=lambda: None))())
    assert err.value.line == NO_PLAYWRIGHT


def test_missing_chrome_line_is_one_sentence():
    assert NO_CHROME.count(". ") <= 1 and "Chrome" in NO_CHROME


# The session on a fake page


def test_open_allowed_site():
    session, page = make_session()
    assert run(session.open("upwork")) == "Upwork is open in my browser."
    assert page.actions == [("goto", "https://www.upwork.com/")]


def test_open_unknown_key_is_refused():
    session, page = make_session()
    with pytest.raises(BrowserUnavailable):
        run(session.open("evil"))
    assert page.actions == []


def test_open_that_redirects_off_the_list_stops():
    session, page = make_session()
    page.redirect = "https://evil.example/"
    assert run(session.open("upwork")) == OFF_LIST
    with pytest.raises(BrowserUnavailable) as err:
        run(session.read())
    assert err.value.line == OFF_LIST


def test_subdomains_of_the_site_are_allowed():
    session, page = make_session()
    page.redirect = "https://login.upwork.com/signin"
    assert run(session.open("upwork")) == "Upwork is open in my browser."
    run(session.read())


def test_read_before_open():
    session, _ = make_session()
    with pytest.raises(BrowserUnavailable) as err:
        run(session.read())
    assert err.value.line == NOTHING_OPEN


def test_fill_by_label_skips_sensitive_and_tick_boxes():
    session, page = make_session()
    run(session.open("upwork"))
    report = run(session.fill([("title", "Logo design"), ("Hourly rate", "30"), ("Password", "hunter2"),
                               ("I agree to the terms", "yes"), ("Start date", "Monday"), ("Country", "Sri Lanka")]))
    assert report.filled == ["Title", "Hourly rate", "Country"]
    assert report.skipped == [("Password", "password"), ("I agree to the terms", "tick box")]
    assert report.not_found == ["Start date"]
    fills = [a for a in page.actions if a[0] in ("fill", "select")]
    assert fills == [("fill", page.ref_of("Title"), "Logo design"), ("fill", page.ref_of("Hourly rate"), "30"),
                     ("select", page.ref_of("Country"), "Sri Lanka")]
    assert all("hunter2" not in str(a) for a in page.actions)


def test_fill_reports_when_the_page_moved_on():
    session, page = make_session()
    run(session.open("upwork"))
    page.fill_moves_to = "https://www.upwork.com/done"
    report = run(session.fill([("Title", "x")]))
    assert report.url_changed
    assert "moved on by itself" in report_line(report)


def test_captcha_frame_is_reported_and_never_touched():
    page = FakePage(fields=[{"label": "Name"}], frames=["https://www.google.com/recaptcha/api2/anchor?k=1"])
    session, _ = make_session(page)
    run(session.open("upwork"))
    report = run(session.fill([("Name", "Dilshan")]))
    assert report.captcha
    assert "prove you're human" in report_line(report)


def test_abort_stops_before_the_next_field():
    page = FakePage(fields=[{"label": f"F{i}"} for i in range(6)])
    session, _ = make_session(page)
    run(session.open("upwork"))

    async def go():
        task = asyncio.create_task(session.fill([(f"F{i}", "v") for i in range(6)]))
        while session.progress[0] < 3:
            await asyncio.sleep(0)
        was = session.abort()
        report = await task
        return was, report

    page.fill_delay = 0.001
    was, report = run(go())
    assert was[1] == 6 and was[0] >= 3
    assert report.stopped and len(report.filled) < 6
    assert any("window.stop" in s for s in page.scripts)


def test_cancelled_fill_remembers_progress_for_stop():
    page = FakePage(fields=[{"label": f"F{i}"} for i in range(6)])
    session, _ = make_session(page)
    run(session.open("upwork"))
    page.fill_delay = 0.01

    async def go():
        task = asyncio.create_task(session.fill([(f"F{i}", "v") for i in range(6)]))
        while session.progress[0] < 2:
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return session.abort()

    done, total = run(go())
    assert total == 6 and 2 <= done < 6
    assert session.abort() is None  # told once


def test_resolve_and_click_by_real_name():
    session, page = make_session()
    run(session.open("upwork"))
    assert run(session.resolve_button("submit")) == "Submit proposal"
    assert run(session.resolve_button("save draft")) == "Save draft"
    assert run(session.resolve_button("publish")) is None
    assert run(session.click("Save draft")) == "I've pressed Save draft."
    assert ("click", page.ref_of("Save draft")) in page.actions


def test_click_that_leaves_the_list_stops_further_actions():
    session, page = make_session()
    run(session.open("upwork"))
    page.click_moves_to = "https://elsewhere.example/"
    page.click_popup = True
    line = run(session.click("Continue"))
    assert "second window" in line and "isn't on my list" in line
    with pytest.raises(BrowserUnavailable):
        run(session.fill([("Title", "x")]))


def test_screenshot_is_kept():
    session, page = make_session()
    run(session.open("upwork"))
    assert run(session.screenshot()) == b"\xff\xd8jpeg"
    assert session.last_shot == b"\xff\xd8jpeg"


def test_closed_window_reconnects_once():
    session, page = make_session()
    run(session.open("upwork"))
    page.closed = True
    page2 = FakePage()

    async def connect():
        return page2.context, page2

    session.connect = connect
    run(session.open("upwork"))
    assert session.page is page2


def test_close_only_disconnects():
    session, page = make_session()
    run(session.open("upwork"))
    run(session.close())
    assert not page.closed and session.page is None


def test_browser_code_never_presses_keys_or_takes_focus():
    root = Path(__file__).resolve().parents[1] / "arvex" / "browser"
    for path in root.glob("*.py"):
        code = path.read_text(encoding="utf-8")
        for banned in ("winput", "SendInput", "SetForegroundWindow", "keyboard.", ".press(", "mouse.",
                       "webdriver", "user_agent", "stealth"):
            assert banned not in code, f"{banned} in {path.name}"
        # The title label (#1035) is the one use of an init script, and it only prefixes document.title.
        assert ("add_init_script" in code) == (path.name == "label.py"), path.name
        assert not re.search(r"remote-allow-origins=|remote-debugging-address=", code), path.name
