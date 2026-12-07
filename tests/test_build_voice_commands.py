"""docs/voice-commands.d fragments build docs/VOICE_COMMANDS.md (#1628)."""

import pytest

from scripts import build_voice_commands as bv

HEAD = "## Timers\n\n| Say | What happens |\n| --- | --- |\n"


def repo(tmp_path, files):
    """A fake repo: `files` maps a path under docs/voice-commands.d to its text."""
    base = tmp_path / "docs" / "voice-commands.d"
    base.mkdir(parents=True)
    (base / "_intro.md").write_bytes(b"# Voice commands\n\n")
    for name, text in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return tmp_path


def test_the_committed_page_matches_the_fragments():
    assert not bv.stale(), f"docs/VOICE_COMMANDS.md is out of date: {bv.REBUILD}"


def test_the_page_says_it_is_generated():
    assert "edit docs/voice-commands.d/ instead" in bv.build().splitlines()[1]


def test_check_fails_on_a_stale_page_and_says_how_to_rebuild(tmp_path, monkeypatch, capsys):
    root = repo(tmp_path, {"timers/_head.md": HEAD, "timers/set.md": '| "set a timer" | Sets it |\n'})
    (root / bv.TARGET).write_bytes(b"# Old\n")
    monkeypatch.setattr(bv, "ROOT", root)
    assert bv.main(["--check"]) == 1
    assert "python scripts/build_voice_commands.py" in capsys.readouterr().err
    assert bv.main([]) == 0
    assert bv.main(["--check"]) == 0


def test_a_missing_page_is_stale(tmp_path):
    assert bv.stale(repo(tmp_path, {"timers/_head.md": HEAD}))


def test_sections_and_commands_follow_order_then_unlisted_alphabetically(tmp_path):
    root = repo(tmp_path, {
        "_order.txt": "timers\n",
        "alarms/_head.md": "## Alarms\n",
        "zoo/_head.md": "## Zoo\n",
        "timers/_head.md": HEAD,
        "timers/_order.txt": "cancel\nset\ngone\n",
        "timers/set.md": "| set |\n",
        "timers/cancel.md": "| cancel |\n",
        "timers/b-new.md": "| b-new |\n",
        "timers/a-new.md": "| a-new |\n",
        "timers/_tail.md": "\nTail.\n",
    })
    text = bv.build(root)
    assert text.index("## Timers") < text.index("## Alarms") < text.index("## Zoo")
    rows = [line for line in text.splitlines() if line.startswith("| ") and "---" not in line]
    assert rows[1:] == ["| cancel |", "| set |", "| a-new |", "| b-new |"]
    assert text.endswith("| b-new |\n\nTail.\n## Alarms\n## Zoo\n")


def test_an_unlisted_row_joins_the_table_not_the_end_of_the_section(tmp_path):
    root = repo(tmp_path, {
        "timers/_head.md": HEAD,
        "timers/_order.txt": "set\nmust-not-trigger\n",
        "timers/set.md": "| set |\n",
        "timers/must-not-trigger.md": "\n### Must not trigger\n\n- stop the music\n",
        "timers/new.md": "| new |\n",
    })
    text = bv.build(root)
    assert "| --- | --- |\n| set |\n| new |\n\n### Must not trigger" in text


def test_rows_from_separate_files_make_one_unbroken_table(tmp_path):
    files = {"timers/_head.md": HEAD} | {f"timers/row-{n}.md": f"| row {n} |\n" for n in range(5)}
    lines = bv.build(repo(tmp_path, files)).splitlines()
    start = lines.index("| --- | --- |")
    assert lines[start + 1:] == [f"| row {n} |" for n in range(5)]


def test_the_real_tables_are_unbroken():
    lines = bv.build().splitlines()
    for at, line in enumerate(lines[:-1]):
        if line.startswith("| --- "):
            assert lines[at - 1].startswith("|") and lines[at + 1].startswith("|"), at


@pytest.mark.parametrize(
    "name, text, message",
    [
        ("timers/set.md", '| "set" |\n\n', "no blank lines"),
        ("timers/set.md", '| "set" |\nloose text\n', "no blank lines"),
        ("timers/set.md", '| "set" |', "must end with a newline"),
        ("timers/set.md", '| "set" |\r\n', "LF line ends"),
        ("timers/Set Timer.md", '| "set" |\n', "kebab-case"),
        ("timers/notes.txt", "x\n", "kebab-case"),
        ("Timers/_head.md", HEAD, "folder name must be kebab-case"),
    ],
)
def test_bad_fragments_stop_the_build(tmp_path, monkeypatch, capsys, name, text, message):
    root = repo(tmp_path, {name: text})
    with pytest.raises(bv.FragmentError, match=message):
        bv.build(root)
    monkeypatch.setattr(bv, "ROOT", root)
    assert bv.main(["--check"]) == 1
    assert message in capsys.readouterr().err


def test_each_fragment_is_small():
    for path in (bv.ROOT / bv.FRAGMENTS).rglob("*.md"):
        assert len(path.read_text(encoding="utf-8").splitlines()) <= 40, path.name
