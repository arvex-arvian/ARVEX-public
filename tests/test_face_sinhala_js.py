"""Sinhala on the face (#75): web/script-lang.js detects Sinhala and marks lang="si", run in node, and the page wires
it to the subtitle lines and the caption with a local Sinhala font and no wide spacing or uppercase."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_web_split import run_app
from .web_files import WEB_DIR

PAGE = (WEB_DIR / "index.html").read_text(encoding="utf-8")
SHEET = (WEB_DIR / "style-sinhala.css").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def result():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("script_lang_harness.js")
    done = subprocess.run([node, str(harness), str(WEB_DIR / "script-lang.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_sinhala_and_mixed_text_are_found(result):
    has = result["has"]
    assert has["greeting"] and has["country"] and has["mixed"]
    assert has["firstLetter"] and has["lastLetter"]  # both ends of U+0D80..U+0DFF


def test_english_other_scripts_and_empty_text_are_not_sinhala(result):
    has = result["has"]
    assert not has["english"] and not has["tamil"] and not has["malayalam"] and not has["empty"]
    assert result["notText"] == [False] * 5  # null, undefined, a number, an object, an array never throw


def test_mark_lang_sets_si_and_removes_it_on_english_or_empty(result):
    assert result["markMixed"] == "si"
    assert result["markEnglish"] is False
    assert result["markEmpty"] is False
    assert result["noElement"] == [None, None, None]  # a missing element is ignored, not a crash


def test_set_text_shows_the_text_and_keeps_the_attribute_in_step(result):
    assert result["setSinhala"] == {"text": "ශ්‍රී ලංකාව", "lang": "si"}
    assert result["setEnglish"] == {"text": "Open Chrome, please", "lang": None}
    assert result["setCleared"] == {"text": "", "lang": None}


def test_the_face_marks_its_lines_from_transcripts_and_clears_them():
    out = run_app("")["lang"]
    assert out["caption"] is None  # "Go ahead" stays English
    assert out["mixed"] == {"user": "si", "arvex": None}
    assert out["reply"] == "si"
    assert out["english"] == {"user": None, "arvex": None}  # an English line takes the attribute away
    assert out["system"] == {"user": None, "arvex": "si"}
    assert out["asleep"] == {"arvex": None, "text": ""}


def test_the_page_loads_the_helper_before_the_app_and_the_sheet_last():
    assert PAGE.index('"/static/script-lang.js"') < PAGE.index('"/static/app-face.js"')
    sheets = re.findall(r'<link rel="stylesheet" href="/static/([^"]+)">', PAGE)
    assert sheets[-1] == "style-sinhala.css"  # after every sheet whose spacing it overrides
    assert '<html lang="en">' in PAGE  # the page stays English; only Sinhala elements are marked


def test_sinhala_lines_drop_spacing_and_uppercase_and_get_room_for_marks():
    for selector in (".line:lang(si)", ".caption:lang(si)", ".caption.go:lang(si)"):  # .caption.go: 0.14em
        assert selector in SHEET
    assert "letter-spacing: 0;" in SHEET and "text-transform: none;" in SHEET
    height = float(re.search(r"line-height: ([\d.]+);", SHEET).group(1))
    assert height >= 1.6


def test_the_font_stack_has_a_local_sinhala_font_after_the_english_ones():
    style = (WEB_DIR / "style.css").read_text(encoding="utf-8")
    font = re.search(r"--font: ([^;]+);", style).group(1)
    names = [name.strip() for name in font.split(",")]
    assert names[:2] == ['"Segoe UI"', '"Bahnschrift"']  # English keeps its font
    assert names.index('"Nirmala UI"') < names.index("system-ui")


def test_nothing_new_is_fetched_from_the_network():
    for name in ("script-lang.js", "style-sinhala.css", "style.css"):
        text = (WEB_DIR / name).read_text(encoding="utf-8")
        assert "http" not in text and "@import" not in text and "@font-face" not in text, name
    assert "innerHTML" not in (WEB_DIR / "script-lang.js").read_text(encoding="utf-8")
