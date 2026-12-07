"""The phone Quick actions page script (#115), driven in node with a fake DOM (tests/quick_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR


def test_tiles_send_only_the_allow_listed_shapes_and_show_busy_and_paused():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("quick_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "quick.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    assert json.loads(done.stdout) == [{"kind": "lock"}, {"kind": "open_app", "app": "Spotify"}]


def test_the_page_sets_pc_text_with_textcontent_only():
    script = (PHONE_WEB_DIR / "quick.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script and "approve" not in script.lower().replace("never approve", "")
