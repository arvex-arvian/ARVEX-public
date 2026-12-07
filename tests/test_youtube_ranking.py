"""The "Top 5" countdown template T4 (#1104): ranking checks, the script writer, the cards and the clip order.
A fake draft, a fake ffmpeg `Runner` and tmp_path: no network, model, API key or ffmpeg."""

import json
from pathlib import Path

import pytest

from arvex.skills.shorts import (
    SAID_ONE_MORE,
    SAID_RANKING_FAILED,
    SAID_RULES,
    Script,
    ShortsSkill,
    parse_reply,
    problems,
)
from arvex.youtube import ranking as ranking_mod
from arvex.youtube import styles
from arvex.youtube.edit import CAPTION_STYLE, TEMPLATE_STYLES, styled_captions
from arvex.youtube.ffmpeg import ENCODE, HEIGHT, WIDTH
from arvex.youtube.plan import ShortFolder
from arvex.youtube.policy import RULE_REAL, content_problems
from arvex.youtube.rankcards import ACCENTS, RankCards, accent_of, draw_rank, draw_reveal, draw_title
from arvex.youtube.ranking import parse_ranking, ranking_problems
from arvex.youtube.visuals import VisualsMaker
from arvex.youtube.words import Word

from .test_skill_shorts import START, FakeDraft, latest, options_for, say

NAMES = ["Rotary triangle engine", "Steam piston monster", "Jet turbine truck", "Air powered motor",
         "Sunlight hot engine", "Spring wound motor", "Magnet ring engine"]
REASONS = ["One spinning triangle, no pistons.", "It runs on boiling water.", "A jet in a pickup.",
           "Squeezed air does the work.", "A lens and a hot cylinder.", "A clock spring, scaled up.",
           "Magnets push the rotor round."]
TOPIC = "the five weirdest engines"
SAY = f"write a short about {TOPIC} in the top five style"


def items(k=5, names=None, reasons=None):
    names, reasons = names or NAMES, reasons or REASONS
    return [{"rank": k - i, "name": names[i], "reason": reasons[i]} for i in range(k)]


def rank_data(k=5, **kw):
    data = {"title": ["5 weirdest", "engines ever built"], "keywords": ["weirdest", "engines"], "items": items(k)}
    data.update(kw)
    return data


def t4_reply(ranking=None, k=5, hook="Five engines nobody expected"):
    data = {"hook": hook, "point": [f"Number {k - i} is a strange engine that does its job in its own way."
                                    for i in range(k)],
            "end_line": "Which one is your number one?", "shots": ["x"],
            "facts": [], "options": options_for(hook), "ranking": rank_data(k) if ranking is None else ranking,
            "template": "T1", "speakers": ["Revo"] * (k + 2), "question": "Which engine would you pick?"}
    return json.dumps(data)


def good_ranking():
    return parse_ranking(rank_data())


def write(tmp_path, *replies):
    draft = FakeDraft(*replies)
    skill = ShortsSkill(root=tmp_path, draft=draft, clock=lambda: START)
    skill.setup(type("Ctx", (), {"settings": None})())
    return skill, draft


def nothing_saved(tmp_path):
    assert not (tmp_path / "shorts" / "latest.json").exists()
    assert not list((tmp_path / "shorts").glob("*/script.json")) if (tmp_path / "shorts").exists() else True


# --- ranking checks -------------------------------------------------------------------------------------------

def test_a_whole_ranking_has_no_problems():
    assert ranking_problems(good_ranking(), ["x"] * 5) == []


@pytest.mark.parametrize("change, expected", [
    (lambda d: d["items"].__setitem__(1, {**d["items"][1], "rank": 5}), "count down"),
    (lambda d: d["items"].reverse(), "count down"),  # number 1 first
    (lambda d: d.update(items=d["items"][:4]), "4 items"),
    (lambda d: d["items"].__setitem__(0, {**d["items"][0], "name": ""}), "has no name"),
    (lambda d: d["items"].__setitem__(0, {**d["items"][0], "name": "one two three four five"}), "longer than 4"),
    (lambda d: d["items"].__setitem__(0, {**d["items"][0], "reason": ""}), "has no reason"),
    (lambda d: d["items"].__setitem__(0, {**d["items"][0], "reason": "x" * 91}), "longer than 90"),
    (lambda d: d["items"].__setitem__(1, {**d["items"][1], "name": d["items"][0]["name"].upper()}), "same name"),
    (lambda d: d.update(title=[]), "title needs"),
    (lambda d: d.update(title=["a", "b", "c"]), "title needs"),
    (lambda d: d.update(keywords=["missing"]), "keyword"),
])
def test_a_bad_ranking_is_named(change, expected):
    data = rank_data()
    change(data)
    found = ranking_problems(parse_ranking(data), ["x"] * len(data["items"]))
    assert any(expected in f for f in found), found


def test_too_many_items_and_a_point_mismatch_are_named():
    eight = parse_ranking({**rank_data(), "items": [{"rank": 8 - i, "name": f"Name {i}", "reason": "r"}
                                                    for i in range(8)]})
    assert any("8 items" in f for f in ranking_problems(eight, ["x"] * 8))
    assert any("point lines" in f for f in ranking_problems(good_ranking(), ["x"] * 4))


def test_a_missing_name_or_odd_rank_is_read_as_a_problem_not_a_crash():
    parsed = parse_ranking({"items": [{"rank": "5", "reason": 3}, "x", None, {"rank": True}, {}]})
    assert [i.rank for i in parsed.items] == [0] * 5 and all(i.name == "" for i in parsed.items)
    assert parse_ranking("nope") is None and parse_ranking({"items": "x"}) is None


def test_saved_ranking_is_only_loaded_for_a_whole_t4_script(tmp_path):
    def save(**kw):
        data = {"template": "T4", "point": ["x"] * 5, "ranking": rank_data(), "channel": "revo", **kw}
        (tmp_path / "script.json").write_text(json.dumps(data), encoding="utf-8")
        return ranking_mod.load(tmp_path)

    loaded = save()
    assert loaded is not None and loaded[1] == "revo" and len(loaded[0].items) == 5
    assert save(template="T3") is None and save(point=["x"] * 4) is None and save(ranking=None) is None
    (tmp_path / "script.json").write_text("not json", encoding="utf-8")
    assert ranking_mod.load(tmp_path) is None


# --- channel rules on the ranking -----------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["The Tesla Roadster engine", "Elon Musk's secret motor", "Ask ChatGPT about it",
                                  "a LastPass habit"])
def test_a_real_brand_or_person_breaks_the_rule_for_a_ranking(text):
    found = content_problems([text], [], real_names=True)
    assert [r.said for r in found] == [RULE_REAL]
    assert content_problems([text], []) == []  # other templates may talk about real products


def test_a_generic_name_passes_and_whole_words_only():
    texts = ["Rotary triangle engine", "A fordable stream, intelligent design"]
    assert content_problems(texts, [], real_names=True) == []


# --- the script writer ----------------------------------------------------------------------------------------

def test_the_top_five_style_makes_a_t4_script_with_a_ranking(tmp_path):
    skill, draft = write(tmp_path, t4_reply())
    out = say(skill, SAY)
    assert "A T4 Short on the five weirdest engines" in out[1]
    data = json.loads((latest(tmp_path) / "script.json").read_text(encoding="utf-8"))
    assert data["template"] == "T4" and [i["rank"] for i in data["ranking"]["items"]] == [5, 4, 3, 2, 1]
    assert data["ranking"]["items"][0]["name"] == "Rotary triangle engine"
    assert data["shots"][0] == "title: 5 weirdest engines ever built"  # ARVEX's own shots, not the model's
    assert data["shots"][1] == "title: #5 Rotary triangle engine" and len(data["shots"]) == 7
    assert "ranking" in draft.prompts[0] and "rank 1 last" in draft.prompts[0]
    md = (latest(tmp_path) / "script.md").read_text(encoding="utf-8")
    assert "## Ranking" in md and "- #1 Sunlight hot engine" in md
    assert SAID_RULES.split(":")[0] not in " ".join(out)


def test_every_template_spelling_picks_t4():
    skill = ShortsSkill(root=None)
    skill.setup(type("Ctx", (), {"settings": None})())
    for text in ("use template four", "use template T4", "use the top five style", "use the top 5 style"):
        assert skill.match(text) == ("use", "T4"), text
    assert skill.match(SAY) == ("write", TOPIC.replace("the ", "the ", 1), "T4")
    assert "T4" in [t.id for t in styles.load()]
    t4 = styles.find(styles.load(), "T4")
    assert t4.shot_seconds == (4.0, 6.0) and t4.fields["our versions"] and t4.fields["captions"]


def test_a_bad_ranking_gets_one_retry_then_is_saved(tmp_path):
    bad = rank_data(items=items(5)[:4])
    skill, draft = write(tmp_path, t4_reply(ranking=bad), t4_reply())
    out = say(skill, SAY)
    assert out[1] == SAID_ONE_MORE and len(draft.prompts) == 2
    assert "4 items" in draft.prompts[1] or "point lines" in draft.prompts[1]
    assert json.loads((latest(tmp_path) / "script.json").read_text(encoding="utf-8"))["ranking"]["items"]


@pytest.mark.parametrize("second", ["duplicate", "short", "long", "noname", "nothing"])
def test_a_ranking_that_fails_twice_is_spoken_and_nothing_is_saved(tmp_path, second):
    dup = rank_data()
    dup["items"][1]["rank"] = 5
    bad = {"duplicate": dup, "short": rank_data(items=items(5)[:4]), "noname": None, "nothing": None,
           "long": rank_data(items=[{"rank": 8 - i, "name": f"N{i}", "reason": "r"} for i in range(8)])}[second]
    if second == "noname":
        bad = rank_data()
        bad["items"][2]["name"] = ""
    reply = json.loads(t4_reply())
    if second == "nothing":
        del reply["ranking"]
    else:
        reply["ranking"] = bad
    broken = json.dumps(reply)
    skill, draft = write(tmp_path, broken, broken)
    out = say(skill, SAY)
    assert out[-1] == SAID_RANKING_FAILED and len(draft.prompts) == 2
    nothing_saved(tmp_path)


@pytest.mark.parametrize("where", ["name", "reason"])
def test_a_real_brand_or_person_in_the_ranking_is_never_saved(tmp_path, where):
    data = rank_data()
    data["items"][0][where] = "Tesla Roadster" if where == "name" else "Elon Musk built it"
    skill, draft = write(tmp_path, t4_reply(ranking=data), t4_reply(ranking=data))
    out = say(skill, SAY)
    assert out[-1] == SAID_RANKING_FAILED and "channel rule" in draft.prompts[1]
    assert "Tesla" not in out[-1] and "Musk" not in out[-1]
    nothing_saved(tmp_path)


def test_a_real_brand_is_fixed_on_the_retry(tmp_path):
    data = rank_data()
    data["items"][0]["name"] = "Tesla Roadster"
    skill, _ = write(tmp_path, t4_reply(ranking=data), t4_reply())
    say(skill, SAY)
    saved = json.loads((latest(tmp_path) / "script.json").read_text(encoding="utf-8"))
    assert saved["ranking"]["items"][0]["name"] == "Rotary triangle engine"


def test_a_model_ranking_is_dropped_for_other_templates_and_t1_to_t3_json_is_unchanged(tmp_path):
    skill, _ = write(tmp_path, t4_reply())
    say(skill, "write a short about cats in template T3")
    data = json.loads((latest(tmp_path) / "script.json").read_text(encoding="utf-8"))
    assert data["template"] == "T3" and "ranking" not in data
    assert "Tesla" not in json.dumps(data)


def test_a_real_name_is_allowed_for_other_templates():
    script = Script("t", "Tesla and Elon Musk", ["x"], "end", ["s", "s", "s"], speakers=[], template="T1")
    assert not any("channel rule" in p for p in problems(script))
    script.template = "T4"
    assert any("channel rule" in p for p in problems(script))


def test_the_ranking_survives_a_save_and_read_back():
    script = parse_reply(t4_reply(), "topic")
    assert script.ranking and len(script.ranking.items) == 5
    assert parse_reply(json.dumps(script.to_json()), "topic").ranking == script.ranking


# --- cards ----------------------------------------------------------------------------------------------------

@pytest.fixture
def pillow():
    """Pillow is a runtime requirement; the drawing tests skip where it isn't installed."""
    return pytest.importorskip("PIL.Image")


def test_cards_are_drawn_1080_by_1920(tmp_path, pillow):
    Image = pillow
    r = good_ranking()
    paths = [tmp_path / "t.png", tmp_path / "r.png", tmp_path / "v.png"]
    draw_title(r.title, r.keywords, paths[0])
    draw_rank(5, paths[1])
    draw_reveal(r.items[0], paths[2], accent_of("revo"))
    for path in paths:
        with Image.open(path) as image:
            assert image.size == (WIDTH, HEIGHT)
    with Image.open(paths[0]) as image:
        assert ACCENTS["nova"] in {c for _, c in image.getcolors(maxcolors=1_000_000)}  # keywords in colour
    with Image.open(paths[2]) as image:
        assert ACCENTS["revo"] in {c for _, c in image.getcolors(maxcolors=1_000_000)}


def test_a_long_title_still_fits(tmp_path, pillow):
    draw_title(["a very long first title line that goes on and on", "and a second"], ["second"], tmp_path / "t.png")
    assert (tmp_path / "t.png").is_file()


class FakeRunner:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    async def __call__(self, args, timeout):
        self.calls.append((args, timeout))
        Path(args[-1]).write_bytes(b"mp4")
        if self.fail:
            raise RuntimeError("ffmpeg down")


async def test_an_item_clip_is_the_rank_card_then_the_reveal_card(tmp_path, pillow):
    runner = FakeRunner()
    out = tmp_path / "visuals" / "line-2-title.mp4"
    await RankCards(runner).item(good_ranking().items[0], out, "byte")
    args, timeout = runner.calls[0]
    inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
    assert [Path(p).name for p in inputs] == ["line-2-title.rank.png", "line-2-title.reveal.png"]
    assert args[args.index("-t") + 1] == "1" and args[args.index("-t", args.index("-t") + 1) + 1] == "15"
    assert "concat=n=2" in args[args.index("-filter_complex") + 1] and args[-len(ENCODE) - 1:-1] == ENCODE
    assert out.read_bytes() == b"mp4" and timeout == 30.0
    assert sorted(p.name for p in out.parent.iterdir()) == ["line-2-title.mp4"]  # temp images are gone


async def test_temp_images_are_removed_when_ffmpeg_fails(tmp_path, pillow):
    out = tmp_path / "line-2-title.mp4"
    with pytest.raises(RuntimeError):
        await RankCards(FakeRunner(fail=True)).item(good_ranking().items[0], out)
    with pytest.raises(RuntimeError):
        await RankCards(FakeRunner(fail=True)).title(good_ranking(), out)
    assert not list(tmp_path.glob("*.png"))


# --- the clip order -------------------------------------------------------------------------------------------

class SpyCards:
    def __init__(self):
        self.calls = []

    async def title(self, ranking, out, channel=None):
        self.calls.append(("title", out.name, channel))
        out.write_bytes(b"T")

    async def item(self, item, out, channel=None):
        self.calls.append((f"#{item.rank}", out.name, channel))
        out.write_bytes(b"I")


class PlainCards:
    def __init__(self):
        self.made = []

    async def make(self, text, out):
        self.made.append((text, out.name))
        out.write_bytes(b"CARD")


def t4_folder(tmp_path, template="T4", k=5):
    path = tmp_path / "shorts" / "2026-11-01-engines"
    path.mkdir(parents=True)
    reply = json.loads(t4_reply(k=k))
    script = parse_reply(json.dumps({**reply, "template": template, "channel": "revo"}), "engines")
    script.template = template
    script.shots = ranking_mod.shot_texts(script.ranking, script.end_line)
    data = script.to_json()
    data["channel"] = "revo"
    (path / "script.json").write_text(json.dumps(data), encoding="utf-8")
    (path / "script.md").write_text("\n".join(f"{i}. {s}" for i, s in enumerate(script.shots, 1)), encoding="utf-8")
    return ShortFolder(path)


def maker(folder, spy, plain):
    return VisualsMaker(folder, recorder=None, redactor=None, cards=plain, rank_cards=spy)


async def test_a_t4_short_gets_title_then_items_in_countdown_order_then_a_plain_end_card(tmp_path):
    folder = t4_folder(tmp_path)
    spy, plain = SpyCards(), PlainCards()
    report = await maker(folder, spy, plain).make_all()
    assert report.made == [1, 2, 3, 4, 5, 6, 7] and not report.failed
    assert [(c[0], c[1]) for c in spy.calls] == [
        ("title", "line-1-title.mp4"), ("#5", "line-2-title.mp4"), ("#4", "line-3-title.mp4"),
        ("#3", "line-4-title.mp4"), ("#2", "line-5-title.mp4"), ("#1", "line-6-title.mp4")]
    assert {c[2] for c in spy.calls} == {"revo"}
    assert plain.made == [("Which one is your number one?", "line-7-title.mp4")]


async def test_seven_items_make_nine_clips(tmp_path):
    folder = t4_folder(tmp_path, k=7)
    spy = SpyCards()
    report = await maker(folder, spy, PlainCards()).make_all()
    assert report.made == list(range(1, 10)) and [c[0] for c in spy.calls][-1] == "#1"


async def test_other_templates_and_a_line_count_mismatch_keep_plain_cards(tmp_path):
    spy, plain = SpyCards(), PlainCards()
    await maker(t4_folder(tmp_path, template="T3"), spy, plain).make_all()
    assert not spy.calls and len(plain.made) == 7
    other = tmp_path / "other"
    folder = t4_folder(other)
    folder.script.write_text("1. title: only\n2. title: two", encoding="utf-8")
    spy, plain = SpyCards(), PlainCards()
    await maker(folder, spy, plain).make_all()
    assert not spy.calls and len(plain.made) == 2


async def test_without_rank_cards_the_plain_cards_are_used(tmp_path):
    folder = t4_folder(tmp_path)
    plain = PlainCards()
    await VisualsMaker(folder, recorder=None, redactor=None, cards=plain).make_all()
    assert len(plain.made) == 7


async def test_a_failed_rank_card_marks_only_that_line(tmp_path):
    class Broken(SpyCards):
        async def item(self, item, out, channel=None):
            if item.rank == 3:
                raise OSError("disk")
            await super().item(item, out, channel)

    report = await maker(t4_folder(tmp_path), Broken(), PlainCards()).make_all()
    assert report.failed == [4] and report.made == [1, 2, 3, 5, 6, 7]


async def test_the_real_cards_and_a_fake_runner_make_every_clip(tmp_path, pillow):
    folder = t4_folder(tmp_path)
    runner = FakeRunner()
    plain = PlainCards()
    report = await VisualsMaker(folder, recorder=None, redactor=None, cards=plain,
                                rank_cards=RankCards(runner)).make_all()
    assert report.made == [1, 2, 3, 4, 5, 6, 7] and len(runner.calls) == 6  # title + five items; the end card is plain
    assert plain.made == [("Which one is your number one?", "line-7-title.mp4")]


# --- captions -------------------------------------------------------------------------------------------------

def test_t4_captions_sit_in_the_bottom_third():
    words = [Word("one", 0.0, 0.4), Word("two", 0.4, 0.8), Word("three", 0.8, 1.2)]
    style, caps = styled_captions("T4", ["one two three"], words)
    assert style == TEMPLATE_STYLES["T4"] != CAPTION_STYLE
    fields = style.split(",")
    assert fields[-5] == "2" and int(fields[-2]) == 300  # alignment 2 (bottom centre), margin up from the bottom
    assert [c.text for c in caps] == ["one two three"]
