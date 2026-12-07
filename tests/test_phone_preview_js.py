"""The phone's Short preview page script (#1052), driven in node with a fake DOM (tests/preview_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR

SCRIPT = PHONE_WEB_DIR / "preview.js"


def test_open_pick_and_note_send_only_these_requests_with_the_token_in_the_header():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("preview_harness.js")
    done = subprocess.run([node, str(harness), str(SCRIPT)], capture_output=True, text=True, encoding="utf-8",
                          timeout=30, check=True)
    calls = json.loads(done.stdout)
    assert [(c["method"], c["url"]) for c in calls] == [
        ("GET", "/api/shorts/2026-10-28-tea"), ("GET", "/api/shorts/2026-10-28-tea/video"),
        ("POST", "/api/shorts/2026-10-28-tea/choice"), ("GET", "/api/shorts/2026-10-28-tea"),
        ("POST", "/api/shorts/2026-10-28-tea/changes"), ("GET", "/api/shorts/2026-10-28-tea"),
    ]  # the 501-character note was never sent
    assert all(c["auth"] == "Bearer tok" and "tok" not in c["url"] for c in calls)
    assert json.loads(calls[2]["body"]) == {"choice": "B"}
    assert json.loads(calls[4]["body"]) == {"note": "funnier please"}


def test_a_storyboard_shows_its_shots_and_the_ok_sends_the_shown_fingerprint():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("storyboard_harness.js")
    done = subprocess.run([node, str(harness), str(SCRIPT)], capture_output=True, text=True, encoding="utf-8",
                          timeout=30, check=True)
    out = json.loads(done.stdout)
    calls, shown = out["calls"], out["shown"]
    assert [(c["method"], c["url"]) for c in calls] == [
        ("GET", "/api/shorts/2026-10-29-tea"), ("GET", "/api/shorts/2026-10-29-tea/stills/1"),
        ("POST", "/api/shorts/2026-10-29-tea/storyboard/ok"), ("GET", "/api/shorts/2026-10-29-tea"),
        ("GET", "/api/shorts/2026-10-29-tea/stills/1"),
    ]  # shot 2 has no still, so none is asked for
    assert all(c["auth"] == "Bearer tok" and "tok" not in c["url"] for c in calls)
    assert json.loads(calls[2]["body"]) == {"fingerprint": "f" * 64}
    assert shown["strip"] == "Storyboard · waiting for your OK" and shown["options"] == 0 and shown["hidden"] is False
    assert shown["shots"] == 2 and shown["line"] == "1. <b>Hook</b>" and shown["prompt"].startswith("A cat.")
    assert shown["still"] == "blob:still" and shown["stillHidden"] is True and shown["button"] == "OK this storyboard"
    assert shown["after"] == "It changed. Reload and check again." and shown["revoked"] >= 1


def test_the_page_uses_textcontent_only_and_has_no_approve_button():
    script = SCRIPT.read_text(encoding="utf-8")
    page = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "innerHTML" not in script and "autoplay = true" not in script
    section = page[page.index('<section id="preview"'):page.index("</section>", page.index('<section id="preview"'))]
    assert "approve" not in section.lower().replace('approve at the pc: "review the short"', "")
