"""docs/ANDROID.md (#2150): the Android setup guide, step by step like docs/IPHONE.md, free only, no secrets."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs" / "ANDROID.md").read_text(encoding="utf-8")


def test_it_walks_through_every_step_in_order():
    steps = re.findall(r"^## Step (\d): (.+)$", DOC, re.M)
    assert [int(n) for n, _ in steps] == [1, 2, 3, 4]
    for heading in ("## Using it", "## Phone jobs", "HTTP Shortcuts", "## If something doesn't work"):
        assert heading in DOC, heading


def test_the_promises_it_makes_match_the_code():
    assert "Pair this phone" in DOC and "Android phone" in DOC  # the page's words and the pairing name (#2147)
    assert "You press send or call yourself" in DOC  # phone actions open the phone's own apps (#2148)
    assert "no file holds them" in DOC  # the token is typed on the phone (#2149)
    # Red until #2147 lands, so this guide can't merge before the page it describes.
    page = ROOT / "web" / "phone"
    assert "Pair this phone" in (page / "index.html").read_text(encoding="utf-8")
    assert '"Android phone"' in (page / "phone-pair.js").read_text(encoding="utf-8")


def test_alerts_are_not_promised_while_the_code_blocks_them():
    alerts = (ROOT / "web" / "phone" / "phone-alerts.js").read_text(encoding="utf-8")
    if "display-mode: fullscreen" not in alerts:  # the installed Android app runs fullscreen
        assert "**Alerts**: not on Android yet" in DOC
        assert "Notifications › on" not in DOC
    else:  # alerts work now, so the guide has to stop saying they don't
        assert "not on Android yet" not in DOC


def test_links_point_at_the_guides_they_name():
    links = set(re.findall(r"\]\(([^)#]+)", DOC))
    assert {"IPHONE.md", "android-checklist.md", "../shortcuts/android/README.md"} <= links
    for link in links:  # red until #2147 and #2149 land
        assert (ROOT / "docs" / link).resolve().is_file(), link


def test_free_only_and_no_secrets():
    assert not re.search(r"\$\d", DOC)  # no paid step
    assert not re.search(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", DOC)
    assert "ANDROID.md" in (ROOT / "README.md").read_text(encoding="utf-8")
