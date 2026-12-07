"""README's "What ARVEX can do" in collapsible groups (#1028): every feature one bullet in a group, a new bullet can
name its group in its changelog fragment, and moving bullets between groups isn't an "edit"."""

from pathlib import Path

import pytest

from scripts.changelog_parse import (
    FragmentError,
    build,
    fragments,
    groups,
    label,
    list_bullets,
    placement_warning,
    read_fragment,
    split_category,
)

ROOT = Path(__file__).resolve().parents[1]
README = """# ARVEX

## What ARVEX can do

Intro.

<details>
<summary><b>🗣️ Talk & stop</b>: "stop"</summary>

- **Talk:** talk.
- **Stop it:** stop.

</details>

<details>
<summary><b>🏢 Office</b>: "open HQ"</summary>

- **ARVEX HQ:** hq.

</details>

## How it works
"""


def repo(tmp_path, fragment):
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d" / "77.md").write_text(fragment, encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    return tmp_path


def test_the_real_readme_has_every_bullet_inside_a_group():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("## What ARVEX can do", 1)[1].split("\n## ", 1)[0]
    inside, depth = 0, 0
    for line in section.splitlines():
        depth += line.strip() == "<details>"
        depth -= line.strip() == "</details>"
        inside += line.startswith("- **") and depth == 1
    assert inside == len(list_bullets(text)) >= 60 and depth == 0
    assert section.count("<details>") >= 10 and "docs/VOICE_COMMANDS.md" in section


def test_a_new_bullet_goes_into_its_named_group(tmp_path):
    root = repo(tmp_path, "## Added\n- x\n\n## README\ncategory: Office\n- **Delivery line:** merged today.\n")
    _, readme = build(root)
    office = readme.split("Office</b>", 1)[1].split("</details>", 1)[0]
    assert "- **ARVEX HQ:** hq.\n- **Delivery line:** merged today." in office
    assert "category:" not in readme


def test_every_waiting_fragment_puts_a_new_bullet_in_a_group_the_readme_has():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    warnings = [placement_warning(readme, path.name, bullet)
                for path in fragments(ROOT) if (bullet := read_fragment(path)[1])]
    assert [w for w in warnings if w] == []


@pytest.mark.parametrize("readme_part", [
    "category: Gardening\n- **Roses:** water them.\n",
    "- **Roses:** water them.\n",
])
def test_an_unknown_or_missing_group_goes_to_the_end_of_the_last_group(tmp_path, readme_part):
    root = repo(tmp_path, "## README\n" + readme_part)
    _, readme = build(root)
    assert "- **ARVEX HQ:** hq.\n- **Roses:** water them.\n\n</details>" in readme
    assert "category:" not in readme


def test_check_warns_about_an_unknown_or_missing_group_but_not_a_known_one_or_a_changed_bullet():
    unknown = placement_warning(README, "77.md", "category: Gardening\n- **Roses:** water them.")
    assert "no group called 'Gardening'" in unknown and "groups: Talk & stop, Office" in unknown
    assert "no 'category: <group>' line" in placement_warning(README, "77.md", "- **Roses:** water them.")
    assert placement_warning(README, "77.md", "category: office\n- **Roses:** water them.") is None
    assert placement_warning(README, "77.md", "- **Stop it:** stop, now better.") is None


def test_a_group_with_no_bullets_gets_the_blank_lines_a_list_needs(tmp_path):
    root = repo(tmp_path, "## README\ncategory: Gardening\n- **Roses:** water them.\n")
    empty = '<details>\n<summary><b>🌹 Gardening</b>: "water"</summary>\n\n</details>\n\n## How it works'
    (root / "README.md").write_text(README.replace("## How it works", empty), encoding="utf-8")
    _, readme = build(root)
    assert '"water"</summary>\n\n- **Roses:** water them.\n\n</details>' in readme


def test_a_group_without_an_emoji_keeps_its_whole_name(tmp_path):
    root = repo(tmp_path, "## README\ncategory: Smart home\n- **Lamps:** on and off.\n")
    (root / "README.md").write_text(README.replace("🏢 Office", "Smart home"), encoding="utf-8")
    _, readme = build(root)
    assert "- **ARVEX HQ:** hq.\n- **Lamps:** on and off." in readme


def test_a_group_name_without_an_emoji_is_read_whole():
    assert groups(README.replace("<b>🏢 Office</b>", "<b>Your PC</b>")) == ["Talk & stop", "Your PC"]


def test_a_changed_bullet_keeps_its_place(tmp_path):
    root = repo(tmp_path, "## README\n- **Stop it:** stop, now better.\n")
    _, readme = build(root)
    assert "- **Stop it:** stop, now better." in readme.split("Office</b>")[0]
    entries, bullet = read_fragment(root / "changelog.d" / "77.md")
    assert label(bullet) == "Stop it" and split_category(bullet)[0] is None


def test_the_category_line_must_come_with_a_bullet(tmp_path):
    root = repo(tmp_path, "## README\ncategory: Office\nnot a bullet\n")
    with pytest.raises(FragmentError, match="one bullet"):
        read_fragment(root / "changelog.d" / "77.md")
