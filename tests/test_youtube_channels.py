"""The three Shorts channels (#1042): data, spoken names, and the private character folder. No network or git
remote needed; the git check is skipped when git isn't installed."""

import re
import shutil
import subprocess
from datetime import time
from pathlib import Path

import pytest

from arvex.config import PROJECT_ROOT
from arvex.youtube import channels, styles
from arvex.youtube.channels import CHANNELS, by_id, character_dir, character_images, find, spoken_time

ROOT = Path(__file__).resolve().parent.parent


def test_three_channels_with_their_template_and_slot():
    assert [(c.id, c.name, c.template, c.slot) for c in CHANNELS] == [
        ("nova", "Nova", "T2", time(11, 0)),
        ("byte", "Byte", "T3", time(12, 0)),
        ("revo", "Revo", "T1", None),
    ]
    assert by_id("revo").slot_note == "A/B test, slots A and B"
    assert by_id("revo").ab_slots == (time(11, 0), time(18, 0))
    assert channels.TIMEZONE == "Australia/Melbourne"


def test_every_channel_template_is_in_the_style_library():
    library = (ROOT / "docs" / "earning" / "style-library.md").read_text(encoding="utf-8")
    ids = {t.id for t in styles.load(ROOT / "docs" / "earning" / "style-library.md")}
    for channel in CHANNELS:
        assert re.search(rf"^## {channel.template}\. ", library, re.MULTILINE), channel.template
        assert channel.template in ids, channel.template


def test_find_tolerates_case_and_speech_to_text_spellings():
    for spoken, expected in [("Byte", "byte"), ("bite", "byte"), ("BITES", "byte"), ("bight", "byte"),
                             ("nova", "nova"), ("Nover", "nova"), ("Revo", "revo"), ("rivo", "revo"),
                             ("reva", "revo"), ("rebo", "revo")]:
        found = find(spoken)
        assert found is not None and found.id == expected, spoken
    for spoken in ("zed", "youtube", "", "it", "novas tip"):
        assert find(spoken) is None, spoken


def test_by_id_ignores_bad_values():
    assert by_id("nova").name == "Nova"
    assert by_id("Nova") is None and by_id(None) is None and by_id(["nova"]) is None


def test_spoken_times_are_words_not_digits():
    assert spoken_time(time(11, 0)) == "eleven in the morning"
    assert spoken_time(time(12, 0)) == "midday"
    assert spoken_time(time(18, 30)) == "six thirty in the evening"
    assert spoken_time(time(0, 0)) == "midnight"


def test_character_folder_is_under_the_private_data_folder():
    for channel in CHANNELS:
        folder = character_dir(channel)
        assert folder == PROJECT_ROOT / "data" / "private" / "characters" / channel.id
        assert folder.resolve().is_relative_to((PROJECT_ROOT / "data").resolve())


def test_character_folder_is_git_ignored():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        assert "data/" in [line.strip() for line in lines]
        return
    for channel in CHANNELS:
        path = character_dir(channel, ROOT) / "master.png"
        out = subprocess.run(["git", "check-ignore", str(path.relative_to(ROOT).as_posix())], cwd=ROOT,
                             capture_output=True, text=True)
        assert out.returncode == 0, f"{path} must stay git-ignored"


def test_no_character_images_or_private_files_are_in_the_repo():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(["git", "ls-files", "data/private"], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == ""


def test_character_images_lists_only_images(tmp_path):
    byte = by_id("byte")
    folder = character_dir(byte, tmp_path)
    folder.mkdir(parents=True)
    for name in ("b.PNG", "a.jpg", "c.webp", "d.jpeg", "notes.txt", "e.gif"):
        (folder / name).write_bytes(b"x")
    (folder / "sub.png").mkdir()
    assert [p.name for p in character_images(byte, tmp_path)] == ["a.jpg", "b.PNG", "c.webp", "d.jpeg"]


def test_character_images_never_raises(tmp_path):
    nova = by_id("nova")
    assert character_images(nova, tmp_path) == []  # no folder at all
    character_dir(nova, tmp_path).parent.mkdir(parents=True)
    character_dir(nova, tmp_path).write_text("a file where the folder should be")
    assert character_images(nova, tmp_path) == []
