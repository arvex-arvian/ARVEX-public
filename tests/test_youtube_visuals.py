"""Short visuals (#844) with a fake recorder, Pexels client, redactor and card maker: no screen, ffmpeg or key."""

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex.monitors import Monitor
from arvex.skills import SkillContext, discover
from arvex.skills import youtube_visuals as skill_mod
from arvex.skills.youtube_visuals import YoutubeVisualsSkill
from arvex.tools import Tier
from arvex.youtube import stock as stock_mod
from arvex.youtube import visuals as visuals_mod
from arvex.youtube.ffmpeg import FILL, FfmpegError
from arvex.youtube.plan import ShortFolder
from arvex.youtube.recorder import GdigrabRecorder, RecordError, Region
from arvex.youtube.redact import PrivateTerms, RedactionError, TextBoxRedactor, Word
from arvex.youtube.shotlist import parse
from arvex.youtube.stock import StockClip, StockError, parse_search, pick_file
from arvex.youtube.titlecard import TitleCards
from arvex.youtube.visuals import DROPPED, NO_STOCK_KEY, VisualsMaker, credits_block

SAMPLE = Path(__file__).parent / "data" / "youtube" / "script.md"
REGION = Region(0, 0, 1920, 1080)


class FakeRecorder:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def record(self, out, region, stop, max_seconds=60):
        self.calls.append((out, region, max_seconds))
        if self.error:
            raise self.error
        out.write_bytes(b"RAW-SCREEN")


class FakeRedactor:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def redact(self, raw, out, *, face_only=False):
        self.calls.append((raw.name, face_only, raw.read_bytes()))
        if self.error:
            raise self.error
        out.write_bytes(b"CLEAN")


class FakeCards:
    def __init__(self):
        self.made = []

    async def make(self, text, out):
        self.made.append(text)
        out.write_bytes(b"CARD")


class FakeStock:
    def __init__(self, clip=True, error=None):
        self.clip, self.error, self.queries = clip, error, []

    async def find(self, query):
        self.queries.append(query)
        if self.error:
            raise self.error
        if not self.clip:
            return None
        return StockClip(7, "https://www.pexels.com/video/7/", "https://x/7.mp4", "Ann", "https://p.com/@ann")

    async def fetch(self, clip, out):
        out.write_bytes(b"STOCK")


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "shorts" / "2026-10-27-tidy"
    path.mkdir(parents=True)
    shutil.copy(SAMPLE, path / "script.md")
    return ShortFolder(path)


def make(folder, **kw):
    parts = {"recorder": FakeRecorder(), "redactor": FakeRedactor(), "cards": FakeCards(), "stock": FakeStock(),
             "screen_region": lambda: REGION, "face_region": lambda: REGION}
    parts.update(kw)
    return VisualsMaker(folder, **parts), parts


# --- shot list ------------------------------------------------------------------------------------------------

def test_a_source_is_picked_per_line_and_unknown_hints_are_reported():
    shots = parse(SAMPLE.read_text(encoding="utf-8"))
    assert [(s.n, s.kind) for s in shots] == [(1, "title"), (2, "screen"), (3, "stock"), (4, "face"),
                                              (5, "title"), (6, None), (7, "stock")]
    assert shots[2].query == "messy desk papers"
    assert "unknown hint, music" in shots[5].error


# --- making clips ---------------------------------------------------------------------------------------------

async def test_make_all_makes_title_stock_and_face_but_never_starts_the_screen(folder):
    maker, parts = make(folder)
    report = await maker.make_all()
    assert report.needs_screen == [2] and report.failed == [6]
    assert report.made == [1, 3, 4, 5, 7]
    assert folder.clip(3, "stock").read_bytes() == b"STOCK"
    assert not parts["recorder"].calls[1:]  # only the face clip was recorded
    assert parts["recorder"].calls[0][0].name == "line-4-face.mp4"
    assert parts["redactor"].calls[0][1] is True  # the face clip takes the face-only path
    assert not folder.clip(2, "screen").exists()


async def test_without_a_key_stock_lines_become_title_cards(folder):
    maker, parts = make(folder, stock=None)
    report = await maker.make_all()
    assert NO_STOCK_KEY in report.notes
    assert folder.clip(3, "title").read_bytes() == b"CARD"
    assert not (folder.path / "credits.md").read_text(encoding="utf-8")


async def test_a_failed_search_falls_back_to_a_title_card(folder):
    maker, _ = make(folder, stock=FakeStock(error=StockError("down")))
    report = await maker.make_all()
    assert 3 in report.made and folder.clip(3, "title").is_file()
    assert json.loads((folder.path / "credits.json").read_text(encoding="utf-8")) == []


async def test_search_words_are_scrubbed_before_they_leave_the_pc(folder):
    stock = FakeStock()
    maker, _ = make(folder, stock=stock, scrub=lambda s: s.replace("desk", "[secret]"))
    await maker.make_all()
    assert stock.queries[0] == "messy [secret] papers"


async def test_credits_list_every_outside_clip_with_licence_and_link(folder):
    maker, _ = make(folder)
    await maker.make_all()
    credits = json.loads((folder.path / "credits.json").read_text(encoding="utf-8"))
    assert [c["line"] for c in credits] == [3, 7]
    first = credits[0]
    assert first["source"] == "pexels" and first["author"] == "Ann"
    assert first["licence"] == "Pexels License" and first["licence_url"].startswith("https://www.pexels.com/")
    assert first["link"] == "https://www.pexels.com/video/7/"
    block = (folder.path / "credits.md").read_text(encoding="utf-8")
    assert block.startswith("Credits") and "https://www.pexels.com/video/7/" in block
    assert credits_block([]) == ""


async def test_changing_a_line_away_from_stock_drops_its_credit(folder):
    maker, _ = make(folder)
    await maker.make_all()
    assert maker.set_source(3, "title") == "Line 3 will use a title card."
    folder.clip(3, "stock").unlink()
    await maker.make_all()
    assert [c["line"] for c in json.loads((folder.path / "credits.json").read_text(encoding="utf-8"))] == [7]


async def test_a_choice_survives_a_restart(folder):
    maker, _ = make(folder)
    maker.set_source(5, "stock")
    again, _ = make(folder)
    assert again.shot(5).kind == "stock" and again.shot(5).query == "A line with no hint"
    assert again.describe(5) == "Line 5 uses stock, not made yet."
    assert again.describe(2) == "Line 2 uses the screen, not recorded yet."
    assert again.describe(6).startswith("Line 6 has an unknown hint")
    assert again.describe(99) == "There's no line 99."
    assert again.set_source(99, "stock") == "There's no line 99."


# --- the screen -----------------------------------------------------------------------------------------------

async def test_a_screen_clip_is_announced_then_redacted_before_it_is_saved(folder):
    maker, parts = make(folder)
    order = []

    async def announce(line):
        order.append(("said", line, bool(parts["recorder"].calls)))

    reply = await maker.record_line(2, asyncio.Event(), announce)
    assert reply == "Saved line 2."
    assert order == [("said", "Recording the screen.", False)]  # spoken before the recorder started
    assert parts["recorder"].calls[0][2] == 60
    assert parts["redactor"].calls == [("line-2-screen.mp4", False, b"RAW-SCREEN")]
    assert folder.clip(2, "screen").read_bytes() == b"CLEAN"  # the redacted copy, never the raw one
    assert list(folder.raw.iterdir()) == []


async def test_a_clip_is_deleted_when_redaction_fails(folder):
    maker, _ = make(folder, redactor=FakeRedactor(RedactionError("no ocr")))
    reply = await maker.record_line(2, asyncio.Event())
    assert reply == DROPPED
    assert not folder.clip(2, "screen").exists()
    assert list(folder.raw.iterdir()) == []  # the raw clip is gone too


async def test_a_raw_clip_never_lands_in_visuals_when_redaction_raises_an_unexpected_error(folder):
    maker, _ = make(folder, redactor=FakeRedactor(OSError("disk")))
    assert await maker.record_line(2, asyncio.Event()) == DROPPED
    assert not any(p.suffix == ".mp4" for p in folder.visuals.rglob("*"))


async def test_a_redactor_that_takes_too_long_drops_the_clip(folder, monkeypatch):
    from arvex.youtube import visuals

    class Slow(FakeRedactor):
        async def redact(self, raw, out, *, face_only=False):
            await asyncio.sleep(5)

    monkeypatch.setattr(visuals, "REDACT_TIMEOUT", 0.05)
    maker, _ = make(folder, redactor=Slow())
    assert await maker.record_line(2, asyncio.Event()) == DROPPED
    assert list(folder.raw.iterdir()) == []


async def test_a_failed_recording_saves_nothing(folder):
    maker, parts = make(folder, recorder=FakeRecorder(RecordError("black")))
    assert await maker.record_line(2, asyncio.Event()) == DROPPED
    assert parts["redactor"].calls == []


async def test_no_spoken_warning_means_no_recording(folder):
    maker, parts = make(folder)

    async def broken(line):
        raise OSError("no voice")

    assert "didn't record" in await maker.record_line(2, asyncio.Event(), broken)
    assert parts["recorder"].calls == []


async def test_only_screen_lines_can_be_recorded(folder):
    maker, parts = make(folder)
    assert "isn't a screen line" in await maker.record_line(3, asyncio.Event())
    assert await maker.record_line(50, asyncio.Event()) == "There's no line 50."
    assert parts["recorder"].calls == []


# --- redactor and finder --------------------------------------------------------------------------------------

class FakeFinder:
    def __init__(self, words):
        self.words = words

    async def find(self, image):
        return self.words


def terms(tmp_path, *private):
    file = tmp_path / "private.txt"
    file.write_text("\n".join(private), encoding="utf-8")
    return PrivateTerms(file, lambda: ["Priya Nair"], lambda text: "hunter2" in text)


async def test_without_a_text_finder_the_default_redactor_fails_closed(tmp_path):
    raw = tmp_path / "raw.mp4"
    raw.write_bytes(b"x")
    with pytest.raises(RedactionError):
        await TextBoxRedactor(None, terms(tmp_path)).redact(raw, tmp_path / "out.mp4")
    assert not (tmp_path / "out.mp4").exists()


async def test_matching_text_gets_a_solid_box(tmp_path):
    calls = []

    async def runner(args, timeout):
        calls.append(args)
        if args[-1].endswith("%05d.png"):  # the frame extraction
            for i in (1, 2):
                Path(args[-1] % i).write_bytes(b"png")

    words = [Word("hello", 0, 0, 10, 10), Word("Priya", 100, 200, 50, 20), Word("a@b.com", 5, 5, 5, 5),
             Word("hunter2", 7, 7, 7, 7), Word("secretword", 9, 9, 9, 9)]
    redactor = TextBoxRedactor(FakeFinder(words), terms(tmp_path, "secretword"), runner)
    raw = tmp_path / "raw.mp4"
    raw.write_bytes(b"x")
    await redactor.redact(raw, tmp_path / "out.mp4")
    vf = calls[-1][calls[-1].index("-vf") + 1]
    assert vf.count("drawbox") == 4 and "x=94:y=194:w=62:h=32" in vf and "t=fill" in vf
    assert "x=0:y=0:w=10" not in vf  # "hello" is not private
    assert "-an" in calls[-1]


async def test_a_finder_that_fails_drops_the_clip(tmp_path):
    class Broken:
        async def find(self, image):
            raise RuntimeError("ocr crashed")

    async def runner(args, timeout):
        if args[-1].endswith("%05d.png"):
            Path(args[-1] % 1).write_bytes(b"png")

    raw = tmp_path / "raw.mp4"
    raw.write_bytes(b"x")
    with pytest.raises(RedactionError):
        await TextBoxRedactor(Broken(), terms(tmp_path), runner).redact(raw, tmp_path / "out.mp4")


def test_too_many_boxes_fail_closed():
    boxes = [(Word("a@b.c", i * 20, 0, 5, 5), 0.0) for i in range(200)]
    with pytest.raises(RedactionError):
        TextBoxRedactor.filters(boxes)


# --- recorder, stock, cards -----------------------------------------------------------------------------------

def test_the_screen_command_has_no_audio_and_a_hard_cap():
    cmd = GdigrabRecorder().command("ffmpeg", Path("o.mp4"), Region(-1920, 0, 1920, 1080), 600)
    assert "-an" in cmd and "gdigrab" in cmd and "dshow" not in cmd
    assert cmd[cmd.index("-t") + 1] == "60"
    assert cmd[cmd.index("-offset_x") + 1] == "-1920"


def test_pexels_json_is_read_carefully():
    data = {"videos": [
        {"id": "bad"},
        {"id": 5, "url": "https://www.pexels.com/video/5/", "user": {"name": "Bo", "url": "https://p/@bo"},
         "video_files": [{"file_type": "video/mp4", "link": "http://insecure/a.mp4", "width": 1080, "height": 1920},
                         {"file_type": "video/mp4", "link": "https://videos.pexels.com/b.mp4",
                          "width": 540, "height": 960},
                         {"file_type": "video/mp4", "link": "https://evil.example/d.mp4", "width": 1080,
                          "height": 1920},
                         {"file_type": "video/mp4", "link": "https://videos.pexels.com.evil.example/e.mp4",
                          "width": 1080, "height": 1920},
                         {"file_type": "video/mp4", "link": "https://videos.pexels.com/c.mp4", "width": 1080,
                          "height": 1920}]}]}
    clip = parse_search(data)
    assert clip.id == 5 and clip.file_url == "https://videos.pexels.com/c.mp4" and clip.author == "Bo"
    assert parse_search({"videos": []}) is None and parse_search("nope") is None
    assert pick_file([]) is None


async def test_the_pexels_key_goes_only_in_the_header(monkeypatch):
    seen = {}

    class Resp:
        status = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            return {"videos": []}

    class Session:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            seen.update(url=url, params=params, headers=headers)
            return Resp()

    monkeypatch.setattr(stock_mod.aiohttp, "ClientSession", Session)
    assert await stock_mod.PexelsClient("KEY123").find("tidy desk") is None
    assert seen["headers"] == {"Authorization": "KEY123"} and "KEY123" not in str(seen["params"])
    assert seen["url"].startswith("https://api.pexels.com/")


async def test_a_title_card_is_1080_by_1920(tmp_path):
    Image = pytest.importorskip("PIL.Image")  # Pillow is a runtime requirement; skip where it isn't installed

    calls = []

    async def runner(args, timeout):
        calls.append(args)
        with Image.open(args[args.index("-i") + 1]) as img:
            assert img.size == (1080, 1920)
        Path(args[-1]).write_bytes(b"mp4")

    out = tmp_path / "card.mp4"
    await TitleCards(runner).make("Three tips for a tidy desktop that goes on for a bit", out)
    assert out.read_bytes() == b"mp4" and not out.with_suffix(".png").exists() and "-an" in calls[0]


# --- the skill ------------------------------------------------------------------------------------------------

def skill_for(folder, tmp_path, **kw):
    skill = YoutubeVisualsSkill()
    skill.root = folder.path.parent
    maker, parts = make(folder, **kw)
    skill.maker_for = lambda f: maker
    return skill, maker, parts


def ctx_with_voice(said):
    def speak(line, done):
        said.append(line)
        done.set_result(True)

    return SkillContext(assistant=SimpleNamespace(_speak_inline=speak))


def test_the_skill_is_found_and_matches_the_commands():
    assert YoutubeVisualsSkill in discover()
    s = YoutubeVisualsSkill()
    assert s.match("ARVEX, make the visuals for this Short.") == ("make", 0)
    assert s.match("use stock for line 3") == ("use", 3, "stock")
    assert s.match("Use the title card for line twelve") == ("use", 12, "title")
    assert s.match("what's on line 4?") == ("ask", 4)
    assert s.match("record line two") == ("record", 2)
    assert s.match("stop recording") == ("stop", 0)
    assert s.match("make me a sandwich") is None
    assert s.match("use stock for line 3 and then tell me a long story") is None


def test_recording_needs_the_voice_lock_but_the_rest_does_not():
    s = YoutubeVisualsSkill()
    assert s.tier_for(("record", 2)) is not Tier.SAFE
    assert s.tier_for(("ask", 2)) is Tier.SAFE


def test_the_skill_is_off_when_turned_off(monkeypatch):
    monkeypatch.setenv("ARVEX_YOUTUBE_VISUALS", "0")
    assert YoutubeVisualsSkill().setup(SkillContext()) is False
    monkeypatch.delenv("ARVEX_YOUTUBE_VISUALS")
    assert YoutubeVisualsSkill().setup(SkillContext()) is True


async def test_make_the_visuals_answers_in_a_short_sentence(folder, tmp_path):
    skill, _, _ = skill_for(folder, tmp_path)
    reply = await skill.run(SkillContext(), skill.match("make the visuals for this short"))
    assert reply == ("Made 5 of 7 clips. Line 2 needs the screen: say 'record line 2' when it's ready. "
                     "Line 6 didn't work.")


async def test_the_no_key_note_comes_first(folder, tmp_path):
    skill, _, _ = skill_for(folder, tmp_path, stock=None)
    reply = await skill.run(SkillContext(), ("make", 0))
    assert reply.startswith(NO_STOCK_KEY)


async def test_use_and_ask_commands(folder, tmp_path):
    skill, _, _ = skill_for(folder, tmp_path)
    assert await skill.run(SkillContext(), ("use", 3, "title")) == "Line 3 will use a title card."
    assert await skill.run(SkillContext(), ("ask", 3)) == "Line 3 uses a title card, not made yet."


async def test_record_says_it_out_loud_first_and_refuses_without_a_voice(folder, tmp_path):
    skill, _, parts = skill_for(folder, tmp_path)
    said = []
    assert await skill.run(ctx_with_voice(said), ("record", 2)) == "Saved line 2."
    assert said == ["Recording the screen."]
    again = skill_for(folder, tmp_path)
    reply = await again[0].run(SkillContext(assistant=SimpleNamespace()), ("record", 2))
    assert "didn't record" in reply and again[2]["recorder"].calls == []


async def test_stop_recording_when_nothing_is_recording(folder, tmp_path):
    skill, _, _ = skill_for(folder, tmp_path)
    assert await skill.run(SkillContext(), ("stop", 0)) == "I'm not recording."


async def test_no_script_gives_a_plain_answer(tmp_path):
    skill = YoutubeVisualsSkill()
    skill.root = tmp_path / "none"
    assert "can't find a Short" in await skill.run(SkillContext(), ("make", 0))


# --- review fixes (#890) --------------------------------------------------------------------------------------

class HangingRecorder:
    """A recorder that ignores the stop signal, like an ffmpeg that has hung."""

    async def record(self, out, region, stop, max_seconds=60):
        await asyncio.sleep(3600)


class FakeHub:
    def __init__(self, state="idle"):
        self.state, self.states, self.levels = state, [], []

    async def set_state(self, state, detail=""):
        self.state = state
        self.states.append(state)

    async def send_level(self, level):
        self.levels.append(level)


def quick_face(monkeypatch):
    monkeypatch.setattr(visuals_mod, "WORDS_PER_SECOND", 1000.0)
    monkeypatch.setattr(visuals_mod, "FACE_MIN", 0.05)
    monkeypatch.setattr(visuals_mod, "STOP_GRACE", 0.05)
    monkeypatch.setattr(visuals_mod, "LEVEL_STEP", 0.01)


async def test_a_hung_face_recording_fails_that_line_and_the_run_goes_on(folder, monkeypatch):
    quick_face(monkeypatch)
    maker, _ = make(folder, recorder=HangingRecorder())
    report = await asyncio.wait_for(maker.make_all(), 10)
    assert 4 in report.failed and report.made == [1, 3, 5, 7]
    assert (folder.path / "credits.json").is_file()
    assert not folder.clip(4, "face").exists() and not list(folder.raw.glob("*"))


async def test_a_failed_stock_conversion_falls_back_to_a_title_card(folder):
    class Broken(FakeStock):
        async def fetch(self, clip, out):
            out.write_bytes(b"PARTIAL")
            raise FfmpegError("ffmpeg failed")

    maker, _ = make(folder, stock=Broken())
    report = await maker.make_all()
    assert 3 in report.made and folder.clip(3, "title").is_file() and not folder.clip(3, "stock").exists()


async def test_credits_are_saved_as_each_stock_clip_arrives(folder):
    class Stops(FakeStock):
        async def fetch(self, clip, out):
            if self.queries[1:]:
                raise asyncio.CancelledError  # like the skill timeout hitting during the second clip
            await super().fetch(clip, out)

    maker, _ = make(folder, stock=Stops())
    with pytest.raises(asyncio.CancelledError):
        await maker.make_all()
    saved = json.loads((folder.path / "credits.json").read_text(encoding="utf-8"))
    assert [e["line"] for e in saved] == [3]


async def test_the_pexels_client_turns_an_ffmpeg_failure_into_a_stock_error(tmp_path):
    seen = []

    async def runner(args, timeout):
        seen.append(args)
        Path(args[-1]).write_bytes(b"PARTIAL")
        raise FfmpegError("bad file")

    client = stock_mod.PexelsClient("KEY", runner)

    async def download(url, to):
        to.write_bytes(b"data")

    client._download = download
    out = tmp_path / "out.mp4"
    clip = StockClip(1, "https://www.pexels.com/video/1/", "https://videos.pexels.com/1.mp4", "A", "")
    with pytest.raises(StockError):
        await client.fetch(clip, out)
    assert not out.exists() and not out.with_suffix(".download").exists()
    assert seen[0][:2] == ["-f", "mp4"]  # ffmpeg is told the format instead of sniffing it
    assert seen[0][seen[0].index("-vf") + 1] == FILL  # fills the 9:16 frame: no black bars on stock


def _mp4(name, width, height):
    return {"file_type": "video/mp4", "link": f"https://videos.pexels.com/{name}.mp4", "width": width,
            "height": height}


def test_stock_picks_the_smallest_portrait_file_that_is_full_hd_wide():
    files = [_mp4("sd", 540, 960), _mp4("uhd", 2160, 3840), _mp4("hd", 1080, 1920), _mp4("wide", 1920, 1080)]
    assert pick_file(files) == "https://videos.pexels.com/hd.mp4"


def test_stock_takes_the_biggest_portrait_file_when_none_is_full_hd():
    assert pick_file([_mp4("sd", 540, 960), _mp4("mid", 720, 1280)]) == "https://videos.pexels.com/mid.mp4"


def test_landscape_only_stock_is_skipped_for_a_portrait_video():
    wide = {"id": 1, "url": "https://www.pexels.com/video/1/", "video_files": [_mp4("w", 3840, 2160)]}
    square = {"id": 2, "url": "https://www.pexels.com/video/2/", "video_files": [_mp4("s", 1080, 1080)]}
    tall = {"id": 3, "url": "https://www.pexels.com/video/3/", "video_files": [_mp4("t", 1080, 1920)]}
    assert parse_search({"videos": [wide, square, tall]}).id == 3
    assert parse_search({"videos": [wide, square]}) is None  # the caller falls back to a title card
    assert pick_file([_mp4("bad", None, None), {**_mp4("x", 1080, 1920), "width": "1080"}]) is None


async def test_the_face_demo_uses_the_hub_and_hands_the_state_back(folder, monkeypatch):
    quick_face(monkeypatch)
    hub = FakeHub()
    maker, _ = make(folder, hub=hub)
    await maker.make_all()
    assert hub.states == ["speaking", "idle"] and hub.levels[-1] == 0.0 and hub.state == "idle"


async def test_the_face_demo_does_not_take_over_a_busy_face(folder, monkeypatch):
    quick_face(monkeypatch)
    hub = FakeHub(state="listening")
    maker, _ = make(folder, hub=hub)
    await maker.make_all()
    assert hub.states == [] and hub.levels == [] and hub.state == "listening"


async def test_a_wake_event_during_the_clip_keeps_its_own_state(folder, monkeypatch):
    quick_face(monkeypatch)
    hub = FakeHub()

    async def level(value):
        hub.state = "listening"  # Dilshan woke ARVEX mid clip

    hub.send_level = level
    maker, _ = make(folder, hub=hub)
    await maker.make_all()
    assert hub.state == "listening" and "idle" not in hub.states


def test_the_face_clip_records_the_screen_the_face_is_on(monkeypatch):
    left = Monitor(1, 0, 0, 1920, 1080, primary=True)
    right = Monitor(2, 1920, 0, 1920, 1080)
    monkeypatch.setattr(skill_mod, "list_monitors", lambda: [left, right])
    assert skill_mod._face_region([], "main") == Region(0, 0, 1920, 1080)  # "main" is not screen 2
    assert skill_mod._face_region([], "2") == Region(1920, 0, 1920, 1080)
    assert skill_mod._face_region([], "5") == Region(0, 0, 1920, 1080)  # not plugged in: the main display
    assert skill_mod._face_region([2, 1], "2") == Region(0, 0, 1920, 1080)  # Settings numbering: 2 is DISPLAY1
    assert skill_mod._screen_region([2, 1], 1) == Region(1920, 0, 1920, 1080)
    monkeypatch.setattr(skill_mod, "list_monitors", lambda: [])
    assert skill_mod._face_region([], "2") is None  # unknown layout: no face clip


def test_a_line_choice_is_saved_without_leaving_a_temp_file(folder):
    maker, _ = make(folder)
    maker.set_source(3, "title")
    assert json.loads((folder.visuals / "plan.json").read_text(encoding="utf-8")) == {"3": "title"}
    assert not list(folder.visuals.glob("*.tmp"))
