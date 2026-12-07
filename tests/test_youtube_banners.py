"""Channel banners (#1061): the private photo folder, the size and safe-area rules, the confirm gate, the channel
check, the full branding write, the preview page and who may start a change. Made-up images in tmp_path only;
no network, token or channel. Drawing and the image check need Pillow; everything else runs without it."""

import asyncio
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

try:
    from PIL import Image
except ImportError:  # CI without Pillow: the drawing tests skip, the rest still run
    Image = None

from arvex.hub import UIHub
from arvex.server import create_app
from arvex.skills import SkillContext
from arvex.skills.youtube_banners import (
    SAID_ASK,
    SAID_AT_THE_PC,
    SAID_MAKING,
    SAID_NO_ID,
    SAID_NO_OPTION,
    SAID_NO_PHOTOS,
    SAID_NONE_YET,
    SAID_NOT_CONNECTED,
    SAID_NOT_NOW,
    SAID_SHOWN,
    SAID_UNKNOWN,
    YoutubeBannersSkill,
)
from arvex.tools.base import Tier
from arvex.vault.types import SecretStr
from arvex.youtube import banners, channels
from arvex.youtube.analytics import YouTubeNotConnected
from arvex.youtube.banners import (
    MAX_BYTES,
    OPTIONS,
    SAFE,
    SIZE,
    BannerError,
    banner_file,
    check,
    family_dir,
    family_photos,
    inside,
    layout,
    load_options,
    make_banners,
    name_bbox,
    set_banner,
)
from arvex.youtube.channels import CHANNELS, by_id

ARVEX = Path(__file__).resolve().parent.parent / "arvex"
BYTE_ID = "UC" + "b" * 22
OTHER_ID = "UC" + "x" * 22
TOKEN = SecretStr("tok")
BANNER_URL = "https://yt3.googleusercontent.com/new-banner"
needs_pil = pytest.mark.skipif(Image is None, reason="needs Pillow")


def photo(path: Path, size=(1200, 900), colour=(200, 120, 80), gps: bool = False) -> Path:
    """A made-up photo; with `gps`, it carries EXIF like a phone camera's."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, colour)
    if gps:
        exif = Image.Exif()
        exif[0x010F] = "PhoneMaker"  # Make
        exif[0x8825] = {1: "S", 2: (37.0, 48.0, 0.0)}  # GPS info
        img.save(path, "JPEG", exif=exif.tobytes())
    else:
        img.save(path, "JPEG")
    return path


def family(root: Path, n: int = 3, gps: bool = False) -> list[Path]:
    sizes = [(1200, 900), (900, 1600), (2000, 600)]
    return [photo(family_dir(root) / f"p{i}.jpg", sizes[i % 3], (40 * i, 120, 200), gps) for i in range(n)]


def made(root: Path, channel_id: str = "byte") -> dict:
    """Options A-C as files and options.json, without drawing (the drawing has its own tests)."""
    folder = root / "data" / "private" / "banners" / channel_id
    folder.mkdir(parents=True, exist_ok=True)
    digests = {}
    for letter in OPTIONS:
        data = f"banner {channel_id} {letter}".encode()
        (folder / f"{letter}.jpg").write_bytes(data)
        digests[letter] = hashlib.sha256(data).hexdigest()
    (folder / "options.json").write_text(json.dumps(digests), encoding="utf-8")
    return load_options(by_id(channel_id), root)


@pytest.fixture(autouse=True)
def no_image_check(monkeypatch):
    """The made-up files aren't real images, so set_banner's call to `check` is a no-op here. `check` itself is
    tested through the name imported above, which this doesn't touch."""
    monkeypatch.setattr(banners, "check", lambda path: None)


class FakeHttp:
    """channels.list answers with `channel_id`; the banner insert and channels.update answer `insert`/`update`."""

    def __init__(self, channel_id=BYTE_ID, title="Byte the Owl", insert=200, update=200, branding=None):
        self.calls = []
        self.channel_id, self.title = channel_id, title
        self.insert, self.update = insert, update
        self.branding = branding if branding is not None else {
            "channel": {"description": "Cyber tips from an owl", "keywords": "cyber owl", "country": "AU"},
            "image": {"bannerExternalUrl": "https://yt3.googleusercontent.com/old-banner"},
        }

    async def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if method == "GET":
            return 200, {}, {"items": [{"id": self.channel_id, "snippet": {"title": self.title},
                                        "brandingSettings": self.branding}]}
        if method == "POST":
            return self.insert, {}, ({"url": BANNER_URL} if self.insert == 200 else {})
        return self.update, {}, {}


async def token():
    return TOKEN


class Notes:
    def __init__(self):
        self.lines = []

    async def notify(self, text, *a, **k):
        self.lines.append(text)


def skill_for(root: Path, http=None, tok=token, opener=None, clock=None):
    skill = YoutubeBannersSkill(root=root, http=http or FakeHttp(), token=tok, opener=opener,
                                monotonic=clock or (lambda: 0.0))
    return skill


async def settle(skill: YoutubeBannersSkill) -> None:
    for job in (skill._make_job, skill._set_job):
        if job is not None:
            await job


# ---------------------------------------------------------------- the private photo folder


def test_photos_come_only_from_the_private_family_folder(tmp_path):
    assert family_dir(tmp_path) == tmp_path / "data" / "private" / "family"
    assert family_photos(tmp_path) == []  # missing
    family_dir(tmp_path).mkdir(parents=True)
    assert family_photos(tmp_path) == []  # empty
    (family_dir(tmp_path) / "notes.txt").write_text("x")
    assert family_photos(tmp_path) == []  # nothing that is a photo
    for name in ("p1.JPG", "p0.jpg"):
        (family_dir(tmp_path) / name).write_bytes(b"x")
    assert [p.name for p in family_photos(tmp_path)] == ["p0.jpg", "p1.JPG"]


@pytest.mark.parametrize("empty", [False, True])
def test_a_missing_or_empty_folder_is_said_in_one_line_and_nothing_is_made(tmp_path, empty):
    if empty:
        family_dir(tmp_path).mkdir(parents=True)
    http = FakeHttp()
    skill = skill_for(tmp_path, http)
    assert skill.match("make the channel banners") == "make"
    assert asyncio.run(skill.run(SkillContext(), "make")) == SAID_NO_PHOTOS
    assert skill._make_job is None and http.calls == []
    assert not (tmp_path / "data" / "private" / "banners").exists()


def test_unreadable_photos_make_no_banners(tmp_path):
    bad = family_dir(tmp_path) / "broken.jpg"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"not a picture")
    with pytest.raises(BannerError):
        make_banners(by_id("nova"), family_photos(tmp_path), tmp_path)


# ---------------------------------------------------------------- size and safe area


@pytest.mark.parametrize("letter", OPTIONS)
@pytest.mark.parametrize("sizes", [[(1200, 900)], [(900, 1600), (2000, 600), (1, 1)], [(4000, 10)],
                                   [(10, 4000), (500, 500), (3000, 2000), (800, 600)]])
def test_every_photo_and_the_name_box_sit_inside_the_safe_area(letter, sizes):
    plan = layout(letter, sizes)
    assert len(plan.photos) == (min(len(sizes), 3) if letter == "B" else 1)
    assert all(inside(r) for r in plan.photos) and inside(plan.name)
    assert plan.panel is None or inside(plan.panel)


def test_layout_refuses_a_bad_letter_or_no_photos():
    with pytest.raises(ValueError):
        layout("D", [(10, 10)])
    with pytest.raises(ValueError):
        layout("A", [])


@needs_pil
@pytest.mark.parametrize("letter", OPTIONS)
@pytest.mark.parametrize("sizes", [[(1200, 900)], [(900, 1600), (2000, 600), (1, 1)]])
def test_the_channel_name_as_drawn_sits_inside_the_safe_area(letter, sizes):
    plan = layout(letter, sizes)
    for channel in CHANNELS:
        box = name_bbox(channel.name, plan.name)
        assert inside(box, plan.name) and inside(box), (letter, channel.name)


def test_the_safe_area_is_youtubes_centre_1546_by_423():
    left, top, right, bottom = SAFE
    assert (right - left, bottom - top) == (1546, 423)
    assert abs((left + right) / 2 - SIZE[0] / 2) <= 1 and abs((top + bottom) / 2 - SIZE[1] / 2) <= 1


def test_inside_catches_a_rect_that_pokes_out():
    assert not inside((SAFE[0] - 1, SAFE[1], SAFE[2], SAFE[3]))
    assert not inside((SAFE[0], SAFE[1], SAFE[2], SAFE[3] + 1))


@needs_pil
def test_options_are_2560x1440_under_6mb_with_no_exif_under_the_private_banner_folder(tmp_path):
    family(tmp_path, gps=True)
    options = make_banners(by_id("byte"), family_photos(tmp_path), tmp_path)
    assert [o.letter for o in options] == list(OPTIONS)
    for option in options:
        assert option.path.parent == tmp_path / "data" / "private" / "banners" / "byte"
        assert option.path.stat().st_size < MAX_BYTES
        assert hashlib.sha256(option.path.read_bytes()).hexdigest() == option.sha256
        with Image.open(option.path) as img:
            assert img.size == SIZE and img.format == "JPEG"
            assert len(img.getexif()) == 0 and "exif" not in img.info
        assert b"PhoneMaker" not in option.path.read_bytes()
        check(option.path)
    assert load_options(by_id("byte"), tmp_path) == {o.letter: o for o in options}


@needs_pil
def test_a_noisy_photo_still_comes_out_under_6mb(tmp_path):
    noise = Image.effect_noise((2560, 1440), 120).convert("RGB")
    path = family_dir(tmp_path) / "noise.png"
    path.parent.mkdir(parents=True)
    noise.save(path)
    for option in make_banners(by_id("revo"), [path], tmp_path):
        assert option.path.stat().st_size < MAX_BYTES


def _save(path: Path, size=SIZE, fmt="JPEG", **kw) -> Path:
    Image.new("RGB", size, (10, 20, 30)).save(path, fmt, **kw)
    return path


@needs_pil
def test_check_refuses_the_wrong_size_format_exif_size_or_garbage(tmp_path):
    check(_save(tmp_path / "ok.jpg"))
    with pytest.raises(BannerError, match="2560 by 1440"):
        check(_save(tmp_path / "small.jpg", (2048, 1152)))
    with pytest.raises(BannerError, match="JPEG or PNG"):
        check(_save(tmp_path / "x.gif", fmt="GIF"))
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"
    with pytest.raises(BannerError, match="photo details"):
        check(_save(tmp_path / "exif.jpg", exif=exif.tobytes()))
    big = tmp_path / "big.jpg"
    big.write_bytes(_save(tmp_path / "base.jpg").read_bytes() + b"\0" * MAX_BYTES)
    with pytest.raises(BannerError, match="6 megabytes"):
        check(big)
    (tmp_path / "junk.jpg").write_bytes(b"junk")
    with pytest.raises(BannerError, match="can't be read"):
        check(tmp_path / "junk.jpg")
    with pytest.raises(BannerError):
        check(tmp_path / "missing.jpg")


# ---------------------------------------------------------------- set_banner


def test_set_banner_checks_the_channel_then_uploads_then_sends_back_all_branding(tmp_path):
    option = made(tmp_path)["B"]
    http = FakeHttp()
    url = asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert url == BANNER_URL
    (m1, u1, _, _), (m2, u2, h2, b2), (m3, u3, _, b3) = http.calls
    assert m1 == "GET" and "mine=true" in u1 and "brandingSettings" in u1
    assert m2 == "POST" and u2.startswith(banners.BANNER_URL) and b2 == option.path.read_bytes()
    assert h2["Content-Type"] == "image/jpeg" and h2["Authorization"] == "Bearer tok"
    assert m3 == "PUT" and "part=brandingSettings" in u3 and b3["id"] == BYTE_ID
    # YouTube deletes settings left out of an update: everything read comes back, only the banner changes
    assert b3["brandingSettings"]["channel"] == http.branding["channel"]
    assert b3["brandingSettings"]["image"]["bannerExternalUrl"] == BANNER_URL
    record = json.loads((tmp_path / "data/private/banners/byte/applied.jsonl").read_text().splitlines()[0])
    assert record["letter"] == "B" and record["sha256"] == option.sha256
    assert record["previous_banner_url"] == "https://yt3.googleusercontent.com/old-banner"


def test_the_wrong_signed_in_channel_is_refused_and_nothing_is_uploaded(tmp_path):
    option = made(tmp_path)["A"]
    http = FakeHttp(channel_id=OTHER_ID, title="Nova Tips")
    with pytest.raises(BannerError, match="Byte isn't the channel that's connected, Nova Tips is"):
        asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert [c[0] for c in http.calls] == ["GET"]
    assert not (tmp_path / "data/private/banners/byte/applied.jsonl").exists()


def test_a_banner_changed_after_dilshan_saw_it_is_refused_before_any_call(tmp_path):
    option = made(tmp_path)["A"]
    option.path.write_bytes(b"another picture in the same file")
    http = FakeHttp()
    with pytest.raises(BannerError, match="changed after you saw it"):
        asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert http.calls == []


def test_a_banner_that_fails_the_image_check_is_refused_before_any_call(tmp_path, monkeypatch):
    option = made(tmp_path)["A"]

    def refuse(path):
        raise BannerError("the banner still has photo details in it")

    monkeypatch.setattr(banners, "check", refuse)
    http = FakeHttp()
    with pytest.raises(BannerError, match="photo details"):
        asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert http.calls == []


def test_no_update_when_youtube_refuses_the_image(tmp_path):
    option = made(tmp_path)["A"]
    http = FakeHttp(insert=400)
    with pytest.raises(BannerError, match="didn't take the banner image"):
        asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert [c[0] for c in http.calls] == ["GET", "POST"]


def test_a_failed_update_is_reported_not_claimed(tmp_path):
    option = made(tmp_path)["A"]
    with pytest.raises(BannerError, match="didn't change the banner"):
        asyncio.run(set_banner(option, BYTE_ID, FakeHttp(update=403), TOKEN, tmp_path))
    assert not (tmp_path / "data/private/banners/byte/applied.jsonl").exists()


def test_missing_branding_stops_before_the_upload(tmp_path):
    option = made(tmp_path)["A"]
    http = FakeHttp(branding="nope")
    with pytest.raises(BannerError):
        asyncio.run(set_banner(option, BYTE_ID, http, TOKEN, tmp_path))
    assert [c[0] for c in http.calls] == ["GET"]


def test_a_hung_youtube_times_out(tmp_path, monkeypatch):
    option = made(tmp_path)["A"]
    monkeypatch.setattr(banners, "HTTP_TIMEOUT", 0.01)

    async def hang(*_):
        await asyncio.sleep(5)

    with pytest.raises(BannerError, match="in time"):
        asyncio.run(set_banner(option, BYTE_ID, hang, TOKEN, tmp_path))


# ---------------------------------------------------------------- the skill: words, confirm, channel


@pytest.mark.parametrize("text,expected", [
    ("make the channel banners", "make"), ("ARVEX, make the banners please", "make"),
    ("show the banners", "show"), ("show me the channel banners", "show"),
    ("use banner B for Byte", ("use", "B", "byte")), ("use banner bee for bite", ("use", "B", "bite")),
    ("Use banner A for Nova.", ("use", "A", "nova")), ("use banner see for rivo", ("use", "C", "rivo")),
    ("make the channel banners for the weekend sale", None), ("use banner D for Byte", None),
    ("what is a banner", None), ("cancel", None),
])
def test_phrases(tmp_path, text, expected):
    assert skill_for(tmp_path).match(text) == expected


def test_speech_to_text_names_go_through_channels_find(tmp_path, monkeypatch):
    made(tmp_path, "byte")
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    skill = skill_for(tmp_path)
    said = asyncio.run(skill.run(SkillContext(), skill.match("use banner bee for bite")))
    assert said == SAID_ASK.format(name="Byte", letter="B")
    assert asyncio.run(skill.run(SkillContext(), skill.match("use banner A for Zed"))) == SAID_UNKNOWN


def _asked(tmp_path, monkeypatch, http=None, tok=token, clock=None):
    made(tmp_path, "byte")
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    return skill_for(tmp_path, http=http, tok=tok, clock=clock)


def test_no_upload_without_a_yes(tmp_path, monkeypatch):
    http = FakeHttp()
    skill = _asked(tmp_path, monkeypatch, http)

    async def go():
        assert await skill.run(SkillContext(), ("use", "B", "byte")) == SAID_ASK.format(name="Byte", letter="B")
        question = skill.take_question()
        assert question is not None and skill.take_question() is None
        assert await question.answer(False) == SAID_NOT_NOW
        await settle(skill)

    asyncio.run(go())
    assert http.calls == [] and skill._set_job is None


def test_a_yes_changes_the_banner_and_says_so(tmp_path, monkeypatch):
    http, notes = FakeHttp(), Notes()
    skill = _asked(tmp_path, monkeypatch, http)

    async def go():
        await skill.run(SkillContext(notifier=notes), ("use", "B", "byte"))
        await skill.take_question().answer(True)
        await settle(skill)

    asyncio.run(go())
    assert [c[0] for c in http.calls] == ["GET", "POST", "PUT"]
    assert notes.lines == ["Byte's banner is now banner B."]


def test_a_late_yes_changes_nothing(tmp_path, monkeypatch):
    now = [0.0]
    http = FakeHttp()
    skill = _asked(tmp_path, monkeypatch, http, clock=lambda: now[0])

    async def go():
        await skill.run(SkillContext(), ("use", "A", "byte"))
        question = skill.take_question()
        now[0] = 121.0
        assert await question.answer(True) == SAID_NOT_NOW
        await settle(skill)

    asyncio.run(go())
    assert http.calls == []


def test_cancel_drops_the_pick(tmp_path, monkeypatch):
    http = FakeHttp()
    skill = _asked(tmp_path, monkeypatch, http)

    async def go():
        await skill.run(SkillContext(), ("use", "A", "byte"))
        question = skill.take_question()
        assert skill.match("cancel") == "cancel"
        assert await skill.run(SkillContext(), "cancel") == SAID_NOT_NOW
        assert skill.match("cancel") is None  # nothing waiting any more: "cancel" is for others
        await question.answer(True)  # the old question can't revive it
        await settle(skill)

    asyncio.run(go())
    assert http.calls == []


def test_cancel_said_as_the_answer_still_reaches_the_skill(tmp_path, monkeypatch):
    skill = _asked(tmp_path, monkeypatch)

    async def go():
        await skill.run(SkillContext(), ("use", "A", "byte"))
        await skill.take_question().answer(False)  # "cancel" isn't a yes: the question is dropped ...
        return skill.match("cancel")  # ... and the same word then runs as a command

    assert asyncio.run(go()) == "cancel"


def test_the_wrong_signed_in_channel_is_said_and_nothing_uploaded(tmp_path, monkeypatch):
    http, notes = FakeHttp(channel_id=OTHER_ID, title="Nova Tips"), Notes()
    skill = _asked(tmp_path, monkeypatch, http)

    async def go():
        await skill.run(SkillContext(notifier=notes), ("use", "A", "byte"))
        await skill.take_question().answer(True)
        await settle(skill)

    asyncio.run(go())
    assert [c[0] for c in http.calls] == ["GET"]
    assert notes.lines == ["Byte's banner didn't change: Byte isn't the channel that's connected, Nova Tips is."]


def test_not_connected_is_said(tmp_path, monkeypatch):
    async def no_token():
        raise YouTubeNotConnected("x")

    http, notes = FakeHttp(), Notes()
    skill = _asked(tmp_path, monkeypatch, http, tok=no_token)

    async def go():
        await skill.run(SkillContext(notifier=notes), ("use", "A", "byte"))
        await skill.take_question().answer(True)
        await settle(skill)

    asyncio.run(go())
    assert http.calls == [] and notes.lines == [SAID_NOT_CONNECTED.format(name="Byte")]


def test_from_the_phone_it_is_turned_down(tmp_path, monkeypatch):
    skill = _asked(tmp_path, monkeypatch)
    ctx = SkillContext(speaker=SimpleNamespace(trigger="remote"))
    assert asyncio.run(skill.run(ctx, ("use", "A", "byte"))) == SAID_AT_THE_PC
    assert skill.take_question() is None


def test_no_channel_id_means_no_question(tmp_path, monkeypatch):
    made(tmp_path, "byte")
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_BYTE", raising=False)
    skill = skill_for(tmp_path)
    assert asyncio.run(skill.run(SkillContext(), ("use", "A", "byte"))) == SAID_NO_ID.format(name="Byte", key="BYTE")
    assert skill.take_question() is None


def test_an_option_not_made_yet_is_said(tmp_path, monkeypatch):
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_NOVA", BYTE_ID)
    skill = skill_for(tmp_path)
    said = asyncio.run(skill.run(SkillContext(), ("use", "C", "nova")))
    assert said == SAID_NO_OPTION.format(letter="C", name="Nova") and skill.take_question() is None


def test_changing_and_showing_are_held_for_dilshans_voice(tmp_path):
    skill = skill_for(tmp_path)
    assert skill.tier_for(("use", "A", "byte")) is Tier.CONFIRM
    assert skill.tier_for("make") is Tier.CONFIRM and skill.tier_for("show") is Tier.CONFIRM
    assert skill.guest_ok is False and skill.needs_speaker is True


def test_youtube_id_reads_a_real_looking_id_only(monkeypatch):
    byte = by_id("byte")
    monkeypatch.delenv("YOUTUBE_CHANNEL_ID_BYTE", raising=False)
    assert channels.youtube_id(byte) is None
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", "Byte the Owl")
    assert channels.youtube_id(byte) is None
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID_BYTE", BYTE_ID)
    assert channels.youtube_id(byte) == BYTE_ID


# ---------------------------------------------------------------- make, push and the preview page


def test_make_sends_one_text_push_and_nothing_to_youtube(tmp_path, monkeypatch):
    family_dir(tmp_path).mkdir(parents=True)
    (family_dir(tmp_path) / "Grandma at the beach.jpg").write_bytes(b"x")
    drawn = []
    monkeypatch.setattr("arvex.skills.youtube_banners.make_banners",
                        lambda channel, photos, root: drawn.append((channel.id, [p.name for p in photos])))
    http, notes = FakeHttp(), Notes()
    skill = skill_for(tmp_path, http)

    async def go():
        assert await skill.run(SkillContext(notifier=notes), "make") == SAID_MAKING
        await settle(skill)

    asyncio.run(go())
    assert [d[0] for d in drawn] == ["nova", "byte", "revo"]
    assert len(notes.lines) == 1 and "Nova, Byte and Revo" in notes.lines[0] and "Grandma" not in notes.lines[0]
    assert http.calls == []


def test_a_failed_make_is_said(tmp_path, monkeypatch):
    family_dir(tmp_path).mkdir(parents=True)
    (family_dir(tmp_path) / "p.jpg").write_bytes(b"x")

    def fail(channel, photos, root):
        raise BannerError("none of the family photos could be opened")

    monkeypatch.setattr("arvex.skills.youtube_banners.make_banners", fail)
    notes = Notes()
    skill = skill_for(tmp_path)

    async def go():
        await skill.run(SkillContext(notifier=notes), "make")
        await settle(skill)

    asyncio.run(go())
    assert notes.lines == ["I couldn't make the banners: none of the family photos could be opened."]


@needs_pil
def test_make_draws_all_nine_and_sends_one_text_push(tmp_path):
    family(tmp_path)
    http, notes = FakeHttp(), Notes()
    skill = skill_for(tmp_path, http)

    async def go():
        await skill.run(SkillContext(notifier=notes), "make")
        await settle(skill)

    asyncio.run(go())
    for channel in CHANNELS:
        assert set(load_options(channel, tmp_path)) == set(OPTIONS)
    assert len(notes.lines) == 1 and "Nova, Byte and Revo" in notes.lines[0]
    assert ".jpg" not in notes.lines[0] and "p0" not in notes.lines[0]
    assert http.calls == []  # nothing goes to YouTube at this step


def test_show_opens_the_local_preview_page(tmp_path):
    opened = []
    skill = skill_for(tmp_path, opener=opened.append)
    assert asyncio.run(skill.run(SkillContext(), "show")) == SAID_NONE_YET and opened == []
    made(tmp_path)
    ctx = SkillContext(settings=SimpleNamespace(port=8765))
    assert asyncio.run(skill.run(ctx, "show")) == SAID_SHOWN
    assert opened == ["http://127.0.0.1:8765/banners"]


def test_banner_file_only_serves_fixed_names_under_the_banner_folder(tmp_path):
    made(tmp_path)
    assert banner_file("byte", "A", tmp_path) == (tmp_path / "data/private/banners/byte/A.jpg").resolve()
    for channel_id, letter in [("zed", "A"), ("byte", "D"), ("..", "A"), ("byte", "../../family/p0"),
                               ("nova", "A")]:
        assert banner_file(channel_id, letter, tmp_path) is None


def test_the_preview_page_and_images_are_served_locally(tmp_path):
    made(tmp_path)

    async def go():
        async with TestClient(TestServer(create_app(UIHub(), banner_root=tmp_path))) as client:
            page = await client.get("/banners")
            text = await page.text()
            assert page.status == 200 and page.headers["Cache-Control"] == "no-store"
            assert all(f"/banners/byte/{x}" in text for x in OPTIONS) and "/banners/nova/" not in text
            assert "p0.jpg" not in text  # no photo file names
            image = await client.get("/banners/byte/B")
            assert image.status == 200 and image.headers["Content-Type"] == "image/jpeg"
            assert image.headers["Cache-Control"] == "no-store"
            assert (await client.get("/banners/byte/D")).status == 404
            assert (await client.get("/banners/nova/A")).status == 404
            assert (await client.get("/banners/byte/%2E%2E")).status == 404
            assert (await client.get("/banners", headers={"Origin": "http://evil.example"})).status == 403
            assert (await client.get("/banners", headers={"Host": "evil.example"})).status == 403

    asyncio.run(go())


# ---------------------------------------------------------------- who can start a change


def test_only_banners_py_writes_a_channel_banner():
    found = []
    for path in sorted(ARVEX.rglob("*.py")):
        rel = path.relative_to(ARVEX).as_posix()
        if rel == "youtube/banners.py":
            continue
        if re.search(r"channelbanners|bannerexternalurl", path.read_text(encoding="utf-8"), re.IGNORECASE):
            found.append(rel)
    assert found == []


def test_only_the_banner_skill_calls_set_banner_and_no_autopilot_uses_banners():
    callers = sorted(p.relative_to(ARVEX).as_posix() for p in ARVEX.rglob("*.py")
                     if "set_banner" in p.read_text(encoding="utf-8"))
    assert callers == ["skills/youtube_banners.py", "youtube/banners.py"]
    for path in (ARVEX / "autopilot").rglob("*.py"):
        assert "banners" not in path.read_text(encoding="utf-8"), path


def test_the_banner_skill_gives_claude_no_tool(tmp_path):
    assert skill_for(tmp_path).tools() == []


# ---------------------------------------------------------------- one source for the posting slots


def test_revo_has_no_fixed_slot_in_the_one_source():
    revo = by_id("revo")
    assert revo.slot is None and "A/B" in revo.slot_note and revo.ab_slots is not None


# A channel name and a clock time on one line: a slot table of its own.
_SLOT_LINE = re.compile(r"(?i)\b(?:nova|byte|revo)\b.*\btime\(\s*\d|\btime\(\s*\d.*\b(?:nova|byte|revo)\b")


def test_no_other_module_keeps_its_own_slot_for_a_channel():
    found = []
    for path in sorted(ARVEX.rglob("*.py")):
        rel = path.relative_to(ARVEX).as_posix()
        if rel == "youtube/channels.py":
            continue
        found += [rel for line in path.read_text(encoding="utf-8").splitlines() if _SLOT_LINE.search(line)]
    assert found == []


def test_the_slot_scan_catches_a_second_table(tmp_path):
    assert _SLOT_LINE.search('SLOTS = {"nova": time(11, 0)}')
    assert _SLOT_LINE.search('    "revo:B": time(18, 0),')
    assert not _SLOT_LINE.search("DEFAULT_PUBLISH_TIME = time(18, 0)")


def test_slots_py_reads_from_channels_py_when_it_lands():
    slots = pytest.importorskip("arvex.youtube.slots")
    for channel in CHANNELS:
        assert slots.slot_for(channel) is channel.slot
