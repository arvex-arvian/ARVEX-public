"""T5 stickman explainer (#1105): scenes from a script, the local render, the caption look, the review checks
and the per-channel default. Fakes for ffmpeg; Pillow draws for real. No browser, network or ffmpeg."""

import asyncio
import json
import os
from datetime import timedelta

import pytest

from arvex.skills import SkillContext, run_skill
from arvex.skills.youtube_visuals import spoken_report
from arvex.youtube import channels, slots, styles
from arvex.youtube import stickman as stickman_mod
from arvex.youtube.edit import CAPTION_STYLE, TEMPLATE_STYLES, clips_in, make_short, styled_captions
from arvex.youtube.ffmpeg import HEIGHT, WIDTH, FfmpegError
from arvex.youtube.review import Review, check_licensed_media, fingerprint
from arvex.youtube.stickman import (
    FIGURES,
    SAID_FAILED,
    SAID_NO_FFMPEG,
    NoFfmpeg,
    Scene,
    StickmanScenes,
    card_for,
    draw_scene,
    scenes,
)
from arvex.youtube.visuals import VisualsMaker
from tests.test_skill_shorts import START, reply
from tests.test_skill_shorts_channels import make, say
from tests.test_youtube_edit import FakeRunner, make_folder, timed
from tests.test_youtube_visuals import FakeCards, FakeRecorder, FakeRedactor

LINES = ["Passwords are hard to remember.", "A manager keeps them all.", "You only learn one.", "Which do you use?"]
SHOTS = ["Hard passwords", "Keeps them all", "Learn just one please now", ""]


def t5_folder(tmp_path, shots=SHOTS, channel="byte", template="T5", kinds=()):
    folder = make_folder(tmp_path, kinds=kinds, lines=LINES)
    data = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    data.update({"shots": shots, "template": template, "channel": channel})
    (folder.path / "script.json").write_text(json.dumps(data), encoding="utf-8")
    (folder.path / "script.md").write_text("# Short\n", encoding="utf-8")
    return folder


class CountingRunner:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    async def __call__(self, args, timeout):
        self.calls.append(args)
        if self.fail_on == len(self.calls):
            raise FfmpegError("ffmpeg failed (exit code 1)")
        with open(args[-1], "wb") as f:
            f.write(b"mp4")


@pytest.fixture
def fake_draw(monkeypatch):
    """The render tests don't need Pillow (CI installs it, a bare checkout may not): the drawing has its own test."""
    monkeypatch.setattr(stickman_mod, "draw_scene", lambda scene, out: out.write_bytes(b"png"))


def files(folder):
    return sorted(p.relative_to(folder.path).as_posix() for p in folder.path.rglob("*") if p.is_file())


# --- the scene list ---------------------------------------------------------------------------------------

def test_one_scene_per_spoken_line_with_a_short_card_each():
    found = scenes(LINES, SHOTS, "nova")
    assert [s.n for s in found] == [1, 2, 3, 4]
    assert [s.host for s in found] == ["nova"] * 4
    # a 1-3 word shot is the card; a 5-word one and an empty one fall back to the line's two longest words
    assert [s.words for s in found] == ["Hard passwords", "Keeps them all", "only learn", "Which you"]


def test_card_fallback_and_host():
    assert card_for("Passwords are hard to remember.", "") == "Passwords remember"
    assert card_for("Hi", None) == "Hi"
    assert scenes(["One line."], ["Card"], None)[0].host is None
    assert scenes(["One line."], ["Card"], "revo")[0].host is None  # Revo is not in T5
    assert scenes(["One line.", "Two."], ["Card"], "byte")[1].words == "Two"  # fewer shots than lines


def test_the_figure_is_never_white_and_hosts_differ():
    assert all(c != (255, 255, 255) and min(c) < 200 for c in FIGURES.values())
    assert len(set(FIGURES.values())) == 3


def test_draw_scene_makes_a_1080x1920_png_with_the_host_colour(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    seen = {}
    for host in ("nova", "byte", None):
        path = tmp_path / f"{host}.png"
        draw_scene(Scene(1, "Hard passwords", host), path)
        image = Image.open(path)
        assert image.size == (WIDTH, HEIGHT)
        seen[host] = image.getpixel((WIDTH // 2, 900))  # on the body line
    assert seen == {"nova": FIGURES["nova"], "byte": FIGURES["byte"], None: FIGURES[None]}


# --- the render step --------------------------------------------------------------------------------------

async def test_make_writes_one_clip_per_line_and_leaves_nothing_behind(tmp_path, fake_draw):
    folder = t5_folder(tmp_path)
    runner = CountingRunner()
    made = await StickmanScenes(runner, lambda: "ffmpeg").make(folder)
    assert made == [1, 2, 3, 4] and len(runner.calls) == 4
    assert files(folder) == sorted(["script.json", "script.md", "words.json", "voice.wav",
                                    *(f"visuals/line-{n}-stickman.mp4" for n in (1, 2, 3, 4))])
    assert all(a[a.index("-t") + 1] == "2" and "-an" in a and "libx264" in a for a in runner.calls)


async def test_no_ffmpeg_stops_before_anything_is_drawn_or_written(tmp_path, fake_draw):
    folder = t5_folder(tmp_path)
    before = files(folder)
    runner = CountingRunner()
    with pytest.raises(NoFfmpeg):
        await StickmanScenes(runner, lambda: None).make(folder)
    assert runner.calls == [] and files(folder) == before and not folder.raw.exists()


async def test_a_failure_halfway_moves_no_scene_into_place(tmp_path, fake_draw):
    folder = t5_folder(tmp_path)
    before = files(folder)
    with pytest.raises(FfmpegError):
        await StickmanScenes(CountingRunner(fail_on=3), lambda: "ffmpeg").make(folder)
    assert files(folder) == before and not folder.raw.exists()


async def test_an_empty_clip_counts_as_a_failure(tmp_path, fake_draw):
    folder = t5_folder(tmp_path)

    async def empty(args, timeout):
        open(args[-1], "wb").close()

    with pytest.raises(FfmpegError):
        await StickmanScenes(empty, lambda: "ffmpeg").make(folder)
    assert not list(folder.visuals.glob("*.mp4"))


# --- the visuals step -------------------------------------------------------------------------------------

class FakeScenes:
    def __init__(self, error=None):
        self.error, self.calls = error, 0

    async def make(self, folder):
        self.calls += 1
        if self.error:
            raise self.error
        for n in (1, 2, 3, 4):
            folder.clip(n, "stickman").write_bytes(b"clip")
        return [1, 2, 3, 4]


class NoStock:
    async def find(self, *a):
        raise AssertionError("T5 must not search for stock")

    fetch = find


def maker(folder, scenes_):
    return VisualsMaker(folder, recorder=FakeRecorder(), redactor=FakeRedactor(), cards=FakeCards(),
                        stock=NoStock(), stickman=scenes_)


async def test_visuals_for_t5_draws_scenes_and_writes_empty_credits(tmp_path):
    folder = t5_folder(tmp_path)
    folder.visuals.mkdir(exist_ok=True)
    folder.clip(2, "title").write_bytes(b"old")
    (folder.path / "credits.json").write_text(json.dumps([{"line": 2}]), encoding="utf-8")
    report = await maker(folder, FakeScenes()).make_all()
    assert report.made == [1, 2, 3, 4] and spoken_report(report) == "Made 4 of 4 clips."
    assert json.loads((folder.path / "credits.json").read_text(encoding="utf-8")) == []
    assert not folder.clip(2, "title").exists()  # one kind per line
    assert check_licensed_media(folder).passed


async def test_visuals_for_t5_without_ffmpeg_says_so_once_and_stops(tmp_path):
    folder = t5_folder(tmp_path)
    report = await maker(folder, FakeScenes(NoFfmpeg("missing"))).make_all()
    assert spoken_report(report) == SAID_NO_FFMPEG and not list(folder.visuals.glob("*"))


async def test_visuals_for_t5_reports_a_render_failure(tmp_path):
    folder = t5_folder(tmp_path)
    (folder.path / "script.md").write_text("title: One\ntitle: Two\n", encoding="utf-8")
    report = await maker(folder, FakeScenes(FfmpegError("boom"))).make_all()
    assert report.made == [] and report.failed == [1, 2] and spoken_report(report) == SAID_FAILED


class FailingCards(FakeCards):
    async def make(self, text, out):
        if text == "Two":
            raise OSError("disk full")
        await super().make(text, out)


async def test_going_back_from_t5_drops_the_old_scenes_so_a_failed_line_stays_empty(tmp_path):
    folder = t5_folder(tmp_path, template="T3")
    (folder.path / "script.md").write_text("title: One\ntitle: Two\n", encoding="utf-8")
    folder.visuals.mkdir(exist_ok=True)
    for n in (1, 2):
        folder.clip(n, "stickman").write_bytes(b"old scene")
    visuals = VisualsMaker(folder, recorder=FakeRecorder(), redactor=FakeRedactor(), cards=FailingCards(),
                           stock=NoStock(), stickman=FakeScenes())
    report = await visuals.make_all()
    assert report.made == [1] and report.failed == [2]
    assert [p.name for p in clips_in(folder)] == ["line-1-title.mp4"]  # no stale scene stands in for line 2


async def test_visuals_for_other_templates_are_unchanged(tmp_path):
    folder = t5_folder(tmp_path, template="T3")
    scenes_ = FakeScenes()
    (folder.path / "script.md").write_text("title: One\ntitle: Two\n", encoding="utf-8")
    report = await maker(folder, scenes_).make_all()
    assert scenes_.calls == 0 and report.made == [1, 2]


# --- the edit step ----------------------------------------------------------------------------------------

def test_t5_has_its_own_caption_look_and_t1_to_t3_keep_theirs():
    words, _ = timed(LINES)
    style, caps = styled_captions("T5", LINES, words)
    assert style == TEMPLATE_STYLES["T5"] != CAPTION_STYLE
    assert ",2,60,60,560," in style and "Arial,96," in style  # bottom centre, under the figure
    assert caps and all(len(c.text.split()) <= 2 and len(c.text) <= 16 for c in caps)
    assert styled_captions("T3", LINES, words)[0] == TEMPLATE_STYLES["T3"]
    assert styled_captions(None, LINES, words)[0] == CAPTION_STYLE


async def test_each_scene_starts_when_its_line_starts_and_the_total_matches_the_voice(tmp_path):
    folder = t5_folder(tmp_path, kinds=("stickman",) * 4)
    words, total = timed(LINES)
    runner = FakeRunner()
    result = await make_short(folder, runner)
    args = runner.calls[0]
    durations = [float(args[i + 1]) for i, a in enumerate(args) if a == "-t"][:4]
    starts = [0.0, words[5].start, words[10].start, words[14].start, total]  # first word of each line
    assert durations == pytest.approx([starts[i + 1] - starts[i] for i in range(4)], abs=0.001)
    assert sum(durations) == pytest.approx(total, abs=0.5) and result.clips == 4
    assert TEMPLATE_STYLES["T5"] in (folder.path / "captions.ass").read_text(encoding="utf-8")


# --- the review checks ------------------------------------------------------------------------------------

def test_stickman_clips_are_our_own_and_are_covered_by_the_approval(tmp_path):
    folder = t5_folder(tmp_path, kinds=("stickman",) * 2)
    (folder.path / "credits.json").write_text("[]", encoding="utf-8")
    assert check_licensed_media(folder).passed  # not "no clips", not "no licence"
    before = fingerprint(folder)
    clip = folder.clip(2, "stickman")
    clip.write_bytes(b"a different scene")
    os.utime(clip, ns=(1, 1))
    assert fingerprint(folder) != before
    assert Review(folder).approved() is False


# --- finding T5 by what it is called ----------------------------------------------------------------------

@pytest.mark.parametrize("said", ["stickman", "stick man", "the stickman", "t5", "tea five", "template five",
                                  "stick man explainer"])
def test_stickman_is_found_by_any_spelling(said):
    found = styles.find(styles.load(), said)
    assert found is not None and found.id == "T5"


def test_t5_is_in_the_library_with_no_code_change():
    t5 = next(t for t in styles.load() if t.id == "T5")
    assert t5.name == "Stickman explainer" and t5.sources == ()
    for label in ("hook", "beats", "edit", "captions", "cta", "our versions"):
        assert t5.fields.get(label)
    assert t5.shot_seconds is None  # no hard cuts inside a line
    assert styles.find(styles.load(), "slam word").id == "T2"  # others still found
    assert styles.find(styles.load(), "man") is None  # a fragment of a word is not a name


def skill_for(tmp_path):
    skill, draft = make(tmp_path)
    skill.setup(SkillContext())
    return skill, draft


@pytest.mark.parametrize("text", [
    "write a Short about password managers in template T5",
    "write a Short about password managers in the stickman template",
    "write a Short about password managers in the stick man style",
    "write a Short about password managers in stickman style",
])
def test_write_in_the_stickman_template_picks_t5(tmp_path, text):
    skill, _ = skill_for(tmp_path)
    assert skill.match(text) == ("write", "password managers", "T5")


# --- the default template per channel ---------------------------------------------------------------------

def test_settings_remember_only_valid_changes_and_old_files_still_load(tmp_path):
    root = tmp_path / "shorts"
    assert slots.load(root).templates == {}
    slots.save(root, slots.ShortsSettings(templates={"byte": "T5"}))
    assert slots.load(root).templates == {"byte": "T5"}
    path = slots.settings_path(root)
    path.write_text(json.dumps({"version": 1, "templates": {"byte": "T5", "zed": "T1", "nova": "oops", "revo": 3}}),
                    encoding="utf-8")
    assert slots.load(root).templates == {"byte": "T5"}
    path.write_text(json.dumps({"version": 1, "voice": "edge", "slots": {}}), encoding="utf-8")
    assert slots.load(root).templates == {}
    slots.save(root, slots.ShortsSettings())
    assert "templates" not in json.loads(path.read_text(encoding="utf-8"))


def test_template_for_falls_back_to_the_built_in_one():
    byte = channels.by_id("byte")
    saved = slots.ShortsSettings(templates={"byte": "T5"})
    assert slots.template_for(byte, slots.ShortsSettings()) == "T3"
    assert slots.template_for(byte, saved) == "T5"
    assert slots.template_for(byte, saved, ["T1", "T5"]) == "T5"
    assert slots.template_for(byte, saved, ["T1", "T3"]) == "T3"  # T5 left the library


def answer(skill, yes):
    question = skill.take_question()
    assert question is not None
    return asyncio.run(question.answer(yes))


def test_make_stickman_the_default_asks_first_and_changes_nothing_without_a_yes(tmp_path):
    skill, draft = skill_for(tmp_path)
    assert say(skill, "make stickman the default for Byte") == [
        "Make T5, stickman explainer, Byte's default? Yes or no."]
    assert slots.load(skill.shorts_root).templates == {}  # asked, not saved
    assert "stays as it was" in answer(skill, False)
    assert slots.load(skill.shorts_root).templates == {}
    assert skill.take_question() is None and draft.prompts == []


def test_a_yes_saves_it_and_make_uses_it(tmp_path):
    skill, _ = skill_for(tmp_path)
    say(skill, "make stickman the default for Byte")
    assert "Byte uses T5" in answer(skill, True)
    assert slots.load(skill.shorts_root).templates == {"byte": "T5"}
    assert say(skill, "what template does Byte use?") == ["Byte uses T5, stickman explainer."]
    assert say(skill, "what template does Nova use") == ["Nova uses T2, slam-word manifesto."]


def test_a_late_yes_changes_nothing(tmp_path):
    now = [START]
    skill, _ = make(tmp_path)
    skill.clock = lambda: now[0]
    skill.setup(SkillContext())
    say(skill, "make T5 the default for Nova")
    now[0] = START + timedelta(seconds=31)
    assert "stays as it was" in answer(skill, True)
    assert slots.load(skill.shorts_root).templates == {}


def test_go_back_to_t3_drops_the_saved_change(tmp_path):
    skill, _ = skill_for(tmp_path)
    slots.save(skill.shorts_root, slots.ShortsSettings(templates={"byte": "T5"}))
    assert say(skill, "go back to T3 for Byte") == ["Make T3, chaptered UI explainer, Byte's default? Yes or no."]
    assert "Byte uses T3" in answer(skill, True)
    assert slots.load(skill.shorts_root).templates == {}


def test_same_template_and_unknown_ones_ask_nothing(tmp_path):
    skill, _ = skill_for(tmp_path)
    assert say(skill, "go back to T3 for Byte") == ["Byte already uses T3, chaptered UI explainer."]
    assert skill.take_question() is None
    assert "T9" in say(skill, "make T9 the default for Byte")[0] and skill.take_question() is None
    assert say(skill, "make stickman the default for Zed") == [
        "I run Nova, Byte and Revo. For any other Short, say write a Short about, then the topic."]
    assert skill.take_question() is None


def test_a_save_failure_says_so_and_keeps_the_old_template(tmp_path, monkeypatch):
    skill, _ = skill_for(tmp_path)
    say(skill, "make stickman the default for Byte")

    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(slots, "save", broken)
    assert "couldn't save" in answer(skill, True)
    assert slots.load(skill.shorts_root).templates == {}


def test_make_a_channel_short_uses_the_saved_default(tmp_path):
    skill, draft = make(tmp_path, reply())
    skill.setup(SkillContext())
    slots.save(skill.shorts_root, slots.ShortsSettings(templates={"byte": "T5"}))

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), ("make", "byte", "passwords"))]

    asyncio.run(go())
    assert "Template T5" in draft.prompts[0]
