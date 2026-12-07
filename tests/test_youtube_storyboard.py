"""A Short's free storyboard and its OK gate (#1064): files on tmp_path only. No network, browser, Veo or API key."""

import ast
import json
from pathlib import Path

import pytest

from arvex.youtube import storyboard
from arvex.youtube.plan import ShortFolder

VEO = {"subject": "A grey cat on a kitchen table", "camera": "slow push-in", "motion": "it nudges a glass"}


def script_for(lines=4, channel="byte"):
    point = [f"Point line {i}." for i in range(1, lines - 1)]
    return {"topic": "Why cats knock things over", "hook": "Cats are not clumsy", "point": point,
            "end_line": "Watch yours tonight.", "speakers": ["Byte"] * lines, "channel": channel}


def saved_short(tmp_path, lines=4, name="2026-10-29-cats", created="2026-10-29T09:00:00"):
    path = tmp_path / name
    path.mkdir(parents=True)
    script = script_for(lines)
    (path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    (path / "script.md").write_text("# Short\n", encoding="utf-8")
    (path / "meta.json").write_text(json.dumps({"created": created}), encoding="utf-8")
    folder = ShortFolder(path)
    board, _ = storyboard.build(script, [VEO] * lines, "Cats and gravity")
    storyboard.save(folder, board)
    return folder


def approve_now(folder):
    return storyboard.approve(folder, storyboard.fingerprint(folder), "voice")


# --- building ---------------------------------------------------------------------------------------------------

def test_one_shot_per_spoken_line_in_order_with_its_prompt_and_still():
    board, cut = storyboard.build(script_for(4), [VEO] * 4, "Cats and gravity")
    assert not cut and board["version"] == 1 and board["channel"] == "byte" and board["title"] == "Cats and gravity"
    assert [s["n"] for s in board["shots"]] == [1, 2, 3, 4]
    assert [s["line"] for s in board["shots"]] == ["Cats are not clumsy", "Point line 1.", "Point line 2.",
                                                   "Watch yours tonight."]
    first = board["shots"][0]
    assert first["speaker"] == "Byte" and first["still"] == "storyboard/shot-01.png"
    assert first["veo"] == {**VEO, "seconds": 8}
    assert "options" not in board  # one version only


def test_the_board_is_cut_at_max_shots():
    lines = storyboard.MAX_SHOTS + 3
    board, cut = storyboard.build(script_for(lines), [VEO] * lines)
    assert cut and len(board["shots"]) == storyboard.MAX_SHOTS == 20


def test_a_hand_edited_board_is_read_back_capped_at_max_shots(tmp_path):
    folder = saved_short(tmp_path)
    board = json.loads((folder.path / storyboard.BOARD).read_text())
    board["shots"] = [board["shots"][0]] * 30
    (folder.path / storyboard.BOARD).write_text(json.dumps(board))
    assert len(storyboard.shots_of(storyboard.read(folder))) == storyboard.MAX_SHOTS


@pytest.mark.parametrize("given, want", [(None, 8), ("8", 8), (True, 8), (3, 4), (5, 6), (7, 8), (12, 8), (0, 4)])
def test_seconds_are_clamped_to_veo_lengths(given, want):
    assert storyboard.seconds_of(given) == want


def test_text_fields_are_capped_and_blank_ones_refused():
    long = {**VEO, "subject": "x " * 400}
    assert len(storyboard.veo_of(long)["subject"]) <= storyboard.MAX_TEXT
    assert storyboard.veo_of({**VEO, "camera": "  "}) is None
    assert storyboard.veo_of({"subject": "a", "camera": 3, "motion": "m"}) is None
    assert storyboard.veo_of("a cat") is None


def test_veo_problems_name_the_count_and_the_missing_fields():
    assert storyboard.veo_problems([VEO] * 3, 3) == []
    assert storyboard.veo_problems(None, 3) and storyboard.veo_problems("x", 3)
    assert storyboard.veo_problems([VEO] * 2, 3) == ["2 veo prompts for 3 spoken lines, need one each"]
    assert storyboard.veo_problems([VEO, {"subject": "a"}, VEO], 3) == [
        "veo prompt 2 needs a subject, a camera and a motion"]


def test_prompts_are_held_to_the_channel_rules():
    assert storyboard.rule_breaks([VEO], []) == []
    broken = storyboard.rule_breaks([{**VEO, "motion": "he shows how to get rich quick"}], [])
    assert [b.said for b in broken] == ["a money promise"]
    assert storyboard.rule_breaks([{**VEO, "subject": "@somebody waving"}], [])


# --- the OK and its fingerprint -----------------------------------------------------------------------------------

def test_waiting_then_approved(tmp_path):
    folder = saved_short(tmp_path)
    assert storyboard.state(folder) == "waiting" and not storyboard.storyboard_approved(folder)
    assert approve_now(folder)
    assert storyboard.state(folder) == "approved" and storyboard.storyboard_approved(folder)
    ok = json.loads((folder.path / storyboard.OK).read_text())
    assert ok["fingerprint"] == storyboard.fingerprint(folder) and ok["from"] == "voice" and ok["at"]


@pytest.mark.parametrize("name", [storyboard.BOARD, "script.json"])
def test_any_change_to_the_board_or_script_makes_the_ok_stale(tmp_path, name):
    folder = saved_short(tmp_path)
    assert approve_now(folder)
    path = folder.path / name
    path.write_bytes(path.read_bytes() + b" ")  # one byte, as a hand edit might
    assert storyboard.state(folder) == "stale" and not storyboard.storyboard_approved(folder)
    assert (folder.path / storyboard.OK).is_file()  # kept, so ARVEX can say "changed since your OK"


def test_an_ok_for_another_fingerprint_saves_nothing(tmp_path):
    folder = saved_short(tmp_path)
    assert not storyboard.approve(folder, "0" * 64, "phone")
    assert not (folder.path / storyboard.OK).exists() and storyboard.state(folder) == "waiting"


def test_no_storyboard_means_no_ok(tmp_path):
    path = tmp_path / "2026-10-29-plain"
    path.mkdir()
    (path / "script.json").write_text("{}")
    folder = ShortFolder(path)
    assert storyboard.state(folder) == "none" and not storyboard.storyboard_approved(folder)
    assert not storyboard.approve(folder, storyboard.fingerprint(folder), "voice")
    assert storyboard.preview_of(folder) is None


@pytest.mark.parametrize("content", ["not json", '{"fingerprint": "abc"}', "[]"])
def test_a_broken_ok_file_counts_as_waiting(tmp_path, content):
    folder = saved_short(tmp_path)
    (folder.path / storyboard.OK).write_text(content)
    assert storyboard.state(folder) == "waiting" and not storyboard.storyboard_approved(folder)


def test_a_broken_board_is_no_storyboard_and_never_approved(tmp_path):
    folder = saved_short(tmp_path)
    assert approve_now(folder)
    (folder.path / storyboard.BOARD).write_text("{not json")
    assert storyboard.state(folder) == "none" and not storyboard.storyboard_approved(folder)


def test_an_unknown_source_is_saved_as_voice(tmp_path):
    folder = saved_short(tmp_path)
    storyboard.approve(folder, storyboard.fingerprint(folder), "<script>")
    assert json.loads((folder.path / storyboard.OK).read_text())["from"] == "voice"


# --- changing one shot ----------------------------------------------------------------------------------------------

NEW = {"subject": "A cat staring at a glass", "camera": "static", "motion": "its tail flicks", "seconds": 5}


@pytest.mark.parametrize("n, key, index", [(1, "hook", None), (2, "point", 0), (3, "point", 1), (4, "end_line", None)])
def test_replace_shot_rewrites_the_board_and_the_same_script_line(tmp_path, n, key, index):
    folder = saved_short(tmp_path)
    assert not storyboard.replace_shot(folder, n, "A new line.", NEW, lambda s: f"# {s['hook']}\n")
    board = storyboard.read(folder)
    assert board["shots"][n - 1]["line"] == "A new line." and board["shots"][n - 1]["veo"]["seconds"] == 6
    script = json.loads((folder.path / "script.json").read_text())
    assert (script[key] if index is None else script[key][index]) == "A new line."
    assert (folder.path / "script.md").read_text().startswith("# ")


def test_replace_shot_clears_an_ok_and_says_so(tmp_path):
    folder = saved_short(tmp_path)
    assert approve_now(folder)
    assert storyboard.replace_shot(folder, 2, "A new line.", NEW)
    assert storyboard.state(folder) == "stale"


@pytest.mark.parametrize("n", [0, 5, 21])
def test_replace_shot_out_of_range_changes_nothing(tmp_path, n):
    folder = saved_short(tmp_path)
    before = storyboard.fingerprint(folder)
    with pytest.raises(ValueError):
        storyboard.replace_shot(folder, n, "A new line.", NEW)
    assert storyboard.fingerprint(folder) == before


def test_a_broken_shot_keeps_the_others_numbers_and_blocks_a_change(tmp_path):
    folder = saved_short(tmp_path)
    board = json.loads((folder.path / storyboard.BOARD).read_text())
    board["shots"][1]["veo"]["camera"] = ""  # a hand edit breaks shot 2
    (folder.path / storyboard.BOARD).write_text(json.dumps(board))
    shots = storyboard.shots_of(storyboard.read(folder))
    assert [(s["n"], s["line"]) for s in shots] == [(1, "Cats are not clumsy"), (3, "Point line 2."),
                                                    (4, "Watch yours tonight.")]
    assert [s["n"] for s in storyboard.preview_of(folder)["shots"]] == [1, 3, 4]  # each beside its own still
    assert not storyboard.lines_up(storyboard.read(folder), script_for(4))
    before = storyboard.fingerprint(folder)
    for n in (2, 3):
        with pytest.raises(ValueError):
            storyboard.replace_shot(folder, n, "A new line.", NEW)
    assert storyboard.fingerprint(folder) == before


def test_a_board_lines_up_with_its_script_until_a_line_is_added(tmp_path):
    folder = saved_short(tmp_path)
    board = storyboard.read(folder)
    assert storyboard.lines_up(board, script_for(4)) and not storyboard.lines_up(board, script_for(5))
    long_board, _ = storyboard.build(script_for(25), [VEO] * 25)
    assert storyboard.lines_up(long_board, script_for(25))  # cut at MAX_SHOTS, still shot N is line N
    with pytest.raises(ValueError):
        storyboard.with_line(script_for(4), 5, "x")


def test_a_render_that_fails_writes_nothing(tmp_path):
    folder = saved_short(tmp_path)
    before = storyboard.fingerprint(folder)

    def broken(_script):
        raise ValueError("bad script")

    with pytest.raises(ValueError):
        storyboard.replace_shot(folder, 2, "A new line.", NEW, broken)
    assert storyboard.fingerprint(folder) == before


# --- stills, the newest board and the phone's view -------------------------------------------------------------------

def test_stills_are_1080x1920_pngs_drawn_locally(tmp_path):
    Image = pytest.importorskip("PIL.Image")  # Pillow is a runtime requirement; skip where it isn't installed
    folder = saved_short(tmp_path, lines=3)
    storyboard.make_stills(folder, storyboard.read(folder))
    for n in (1, 2, 3):
        path = storyboard.still_file(folder, n)
        assert path is not None
        with Image.open(path) as image:
            assert image.size == (1080, 1920) and image.format == "PNG"
    assert not list((folder.path / storyboard.STILLS).glob("*.tmp"))
    assert all(s["still"] for s in storyboard.preview_of(folder)["shots"])


def test_each_still_is_drawn_with_its_shot_text_and_saved_whole(tmp_path, monkeypatch):
    drawn = []

    def fake_card(text, out):
        drawn.append(text)
        Path(out).write_bytes(b"PNG")

    monkeypatch.setattr(storyboard, "draw_card", fake_card)
    folder = saved_short(tmp_path, lines=3)
    storyboard.make_stills(folder, storyboard.read(folder))
    assert drawn == ["1. Cats are not clumsy", "2. Point line 1.", "3. Watch yours tonight."]
    assert sorted(p.name for p in (folder.path / storyboard.STILLS).iterdir()) == [
        "shot-01.png", "shot-02.png", "shot-03.png"]


def test_a_redraw_that_fails_leaves_no_old_still(tmp_path, monkeypatch):
    folder = saved_short(tmp_path, lines=3)
    (folder.path / storyboard.STILLS).mkdir()
    (folder.path / storyboard.still_name(2)).write_bytes(b"OLD")

    def broken(_text, _out):
        raise OSError("disk full")

    monkeypatch.setattr(storyboard, "draw_card", broken)
    with pytest.raises(OSError):
        storyboard.draw_still(folder, 2, "A new line.")
    assert storyboard.still_file(folder, 2) is None  # the phone shows the new line alone, not the old still


def test_still_file_refuses_missing_out_of_range_and_symlinked_stills(tmp_path):
    folder = saved_short(tmp_path)
    (folder.path / storyboard.STILLS).mkdir()
    assert storyboard.still_file(folder, 1) is None
    assert storyboard.still_file(folder, 0) is None and storyboard.still_file(folder, 21) is None
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"SECRET")
    try:
        (folder.path / storyboard.still_name(1)).symlink_to(secret)
    except OSError:
        pytest.skip("this system can't make symlinks")
    assert storyboard.still_file(folder, 1) is None


def test_latest_is_the_newest_board_by_when_it_was_written(tmp_path):
    saved_short(tmp_path, name="2026-10-29-zebras", created="2026-10-29T08:00:00")
    newer = saved_short(tmp_path, name="2026-10-29-apples", created="2026-10-29T10:00:00")
    plain = tmp_path / "2026-10-30-plain"
    plain.mkdir()
    (plain / "script.json").write_text("{}")
    assert storyboard.latest(tmp_path) == newer
    assert storyboard.latest(tmp_path / "missing") is None


def test_the_phone_view_has_shots_in_order_with_line_and_prompt(tmp_path):
    folder = saved_short(tmp_path)
    view = storyboard.preview_of(folder)
    assert view["state"] == "waiting" and view["fingerprint"] == storyboard.fingerprint(folder)
    assert [s["n"] for s in view["shots"]] == [1, 2, 3, 4]
    assert view["shots"][0]["line"] == "Cats are not clumsy"
    assert view["shots"][0]["prompt"] == ("A grey cat on a kitchen table. Camera: slow push-in. it nudges a glass. "
                                          "About 8 seconds.")
    assert view["shots"][0]["still"] is False  # not drawn yet
    approve_now(folder)
    assert storyboard.preview_of(folder)["state"] == "approved"


# --- no browser, Flow, Veo or network ---------------------------------------------------------------------------------

NOT_ALLOWED = {"anthropic", "aiohttp", "requests", "httpx", "urllib", "http", "socket", "subprocess", "webbrowser",
               "playwright", "selenium", "asyncio"}


@pytest.mark.parametrize("module", ["arvex/youtube/storyboard.py", "arvex/skills/shorts_storyboard.py"])
def test_the_storyboard_code_imports_no_network_browser_or_process_module(module):
    tree = ast.parse((Path(__file__).parents[1] / module).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    banned = NOT_ALLOWED - {"asyncio"} if module.startswith("arvex/skills") else NOT_ALLOWED  # the skill awaits
    assert names & banned == set()
