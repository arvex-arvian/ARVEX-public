"""The phone's Short preview routes (#1052): pairing, safe ids and files, the pick and the change note.
A test server on tmp_path: no phone, network, microphone or API key."""

import json
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import phone as phone_module
from arvex.hub import UIHub
from arvex.phone import NO_SHORT, PhoneDevices, create_phone_app
from arvex.youtube import storyboard
from arvex.youtube.review import Review
from arvex.youtube.upload import UPLOADED, VIDEO

from .test_youtube_review import make_short

SHORT = "2026-10-28-clipboard"


@pytest.fixture
async def office(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_module, "SHORT_GAP", 0.0)
    root = tmp_path / "shorts"
    folder = make_short(root, SHORT, choice=None)
    hub = UIHub()
    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(hub, devices, shorts_root=root))) as client:
        client.token = devices.pair(devices.new_code(), "iPhone")
        client.hub, client.folder, client.root = hub, folder, root
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


ROUTES = [("GET", f"/api/shorts/{SHORT}", None), ("GET", f"/api/shorts/{SHORT}/video", None),
          ("POST", f"/api/shorts/{SHORT}/choice", {"choice": "B"}),
          ("POST", f"/api/shorts/{SHORT}/changes", {"note": "funnier"})]


@pytest.mark.parametrize("method, path, body", ROUTES)
@pytest.mark.parametrize("token", [None, "not-a-paired-token"])
async def test_unpaired_gets_401_and_nothing_from_the_short(office, method, path, body, token):
    (office.folder.path / VIDEO).write_bytes(b"VIDEO-BYTES")
    headers = auth(token) if token else {}
    response = await office.request(method, path, json=body, headers=headers)
    text = await response.text()
    assert response.status == 401 and "clipboard" not in text.lower() and "VIDEO" not in text
    assert Review(office.folder).choice is None and Review(office.folder).changes == []


async def test_the_preview_comes_from_the_short_s_files(office):
    response = await office.get(f"/api/shorts/{SHORT}", headers=auth(office.token))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    data = await response.json()
    assert data["id"] == SHORT and data["channel"] == "no channel" and data["choice"] is None
    assert sorted(data["options"]) == ["A", "B", "C"] and data["video"] is False and data["captions"] is None


@pytest.mark.parametrize("bad", ["..", "%2e%2e", "%2E%2E%2Fphones.json", "..%2F..%2Fphones.json", "%2Fetc%2Fpasswd",
                                 "C:%5Cx", "2026-10-28-nope", "2026-10-28-CLIPBOARD"])
@pytest.mark.parametrize("tail", ["", "/video"])
async def test_bad_ids_are_404(office, bad, tail):
    response = await office.get(f"/api/shorts/{bad}{tail}", headers=auth(office.token))
    assert response.status == 404 and "phones" not in await response.text()


async def test_unknown_ids_all_get_the_same_404_body(office):
    bodies = set()
    for bad in ("2026-10-28-CLIPBOARD", "2026-10-28-nope", "x"):  # ".." never reaches the route at all
        response = await office.get(f"/api/shorts/{bad}", headers=auth(office.token))
        bodies.add(await response.text())
    assert bodies == {NO_SHORT}


async def test_the_video_is_served_with_range_and_never_cached(office):
    response = await office.get(f"/api/shorts/{SHORT}/video", headers=auth(office.token))
    assert response.status == 404  # not made yet
    (office.folder.path / VIDEO).write_bytes(b"0123456789")
    response = await office.get(f"/api/shorts/{SHORT}/video", headers=auth(office.token))
    assert response.status == 200 and await response.read() == b"0123456789"
    assert response.headers["Cache-Control"] == "no-store" and response.headers["Content-Type"] == "video/mp4"
    part = await office.get(f"/api/shorts/{SHORT}/video", headers={**auth(office.token), "Range": "bytes=2-4"})
    assert part.status == 206 and await part.read() == b"234"


async def test_a_symlinked_video_is_404(office, tmp_path):
    secret = tmp_path / "secret.mp4"
    secret.write_bytes(b"SECRET")
    try:
        (office.folder.path / VIDEO).symlink_to(secret)
    except OSError:
        pytest.skip("this system can't make symlinks")
    response = await office.get(f"/api/shorts/{SHORT}/video", headers=auth(office.token))
    assert response.status == 404 and "SECRET" not in await response.text()


async def test_a_tap_picks_but_never_approves(office):
    response = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "B"}, headers=auth(office.token))
    data = await response.json()
    assert response.status == 200 and data["ok"] is True and data["said"].startswith("Option B it is.")
    review = Review(office.folder)
    assert review.choice == "B" and review.status == "draft" and not review.approved()
    script = json.loads((office.folder.path / "script.json").read_text())
    assert script["hook"] == script["options"]["B"]["hook"]


async def test_a_tap_after_an_approval_says_it_is_stale(office):
    office.folder.path.joinpath("review.json").unlink(missing_ok=True)
    await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "A"}, headers=auth(office.token))
    review = Review(office.folder)
    for item in review.owner_items():
        review.answer(item.id, True)
    assert review.approve()
    response = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "C"}, headers=auth(office.token))
    assert "clears the earlier approval" in (await response.json())["said"]
    assert not Review(office.folder).approved()


@pytest.mark.parametrize("body", [{"choice": "D"}, {"choice": "b"}, {"choice": None}, {}, ["A"], "A"])
async def test_a_bad_pick_is_400_and_changes_nothing(office, body):
    response = await office.post(f"/api/shorts/{SHORT}/choice", json=body, headers=auth(office.token))
    assert response.status == 400 and Review(office.folder).choice is None


async def test_an_old_short_without_options_is_409(office):
    make_short(office.root, "2026-10-27-old", choice="old")
    response = await office.post("/api/shorts/2026-10-27-old/choice", json={"choice": "A"}, headers=auth(office.token))
    assert response.status == 409 and (await response.json())["ok"] is False


async def test_an_uploaded_short_is_409_and_keeps_its_hook(office):
    (office.folder.path / UPLOADED).write_text("{}", encoding="utf-8")
    before = (office.folder.path / "script.json").read_text()
    response = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "B"}, headers=auth(office.token))
    assert response.status == 409 and (await response.json())["ok"] is False
    assert (office.folder.path / "script.json").read_text() == before and Review(office.folder).choice is None


async def test_a_malformed_request_still_counts_against_the_rate_limit(office, monkeypatch):
    monkeypatch.setattr(phone_module, "SHORT_GAP", 60.0)
    bad = await office.post(f"/api/shorts/{SHORT}/choice", data=b"{not json", headers=auth(office.token))
    assert bad.status == 400
    response = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "B"}, headers=auth(office.token))
    assert response.status == 429 and Review(office.folder).choice is None


async def test_paused_refuses_a_pick_and_a_note(office):
    await office.hub.set_paused(True)
    for path, body in ((f"/api/shorts/{SHORT}/choice", {"choice": "A"}), (f"/api/shorts/{SHORT}/changes",
                                                                          {"note": "x"})):
        response = await office.post(path, json=body, headers=auth(office.token))
        assert response.status == 409
    assert Review(office.folder).choice is None and Review(office.folder).changes == []


async def test_one_action_every_two_seconds(office, monkeypatch):
    monkeypatch.setattr(phone_module, "SHORT_GAP", 60.0)
    first = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "A"}, headers=auth(office.token))
    second = await office.post(f"/api/shorts/{SHORT}/choice", json={"choice": "B"}, headers=auth(office.token))
    assert first.status == 200 and second.status == 429 and Review(office.folder).choice == "A"


async def test_a_change_note_is_saved_never_logged_and_keeps_a_draft(office, caplog):
    caplog.set_level(logging.DEBUG)
    note = "Make the opening funnier, please"
    response = await office.post(f"/api/shorts/{SHORT}/changes", json={"note": note}, headers=auth(office.token))
    assert response.status == 200 and (await response.json())["ok"] is True
    review = Review(office.folder)
    assert review.changes[-1]["note"] == note and review.changes[-1]["from"] == "phone"
    assert review.status == "draft" and note not in caplog.text


@pytest.mark.parametrize("body", [{"note": "x" * 501}, {"note": ""}, {"note": "  "}, {"note": 5}, {}])
async def test_a_bad_note_is_400(office, body):
    response = await office.post(f"/api/shorts/{SHORT}/changes", json=body, headers=auth(office.token))
    assert response.status == 400 and Review(office.folder).changes == []


async def test_a_huge_body_is_refused(office):
    response = await office.post(f"/api/shorts/{SHORT}/changes", data=b"{" + b" " * 5000 + b"}",
                                 headers={**auth(office.token), "Content-Type": "application/json"})
    assert response.status == 413


async def test_without_a_shorts_folder_every_id_is_404(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(UIHub(), devices))) as client:
        token = devices.pair(devices.new_code(), "iPhone")
        response = await client.get(f"/api/shorts/{SHORT}", headers=auth(token))
        assert response.status == 404


# --- the free storyboard (#1064): its stills and the OK tap -------------------------------------------------------

def add_storyboard(folder, stills=True):
    script = {"topic": "clipboard history", "hook": "Copy ten things at once", "point": ["One."], "end_line": "End."}
    (folder.path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    veo = {"subject": "A desk", "camera": "static", "motion": "a hand copies text"}
    board, _ = storyboard.build(script, [veo] * 3, "Clipboard")
    storyboard.save(folder, board)
    if stills:
        (folder.path / storyboard.STILLS).mkdir(exist_ok=True)
        for n in (1, 2, 3):
            (folder.path / storyboard.still_name(n)).write_bytes(b"PNG-%d" % n)


async def test_the_preview_shows_the_storyboard_and_its_state(office):
    response = await office.get(f"/api/shorts/{SHORT}", headers=auth(office.token))
    assert (await response.json())["storyboard"] is None  # a Short without one
    add_storyboard(office.folder)
    data = await (await office.get(f"/api/shorts/{SHORT}", headers=auth(office.token))).json()
    board = data["storyboard"]
    assert board["state"] == "waiting" and board["fingerprint"] == storyboard.fingerprint(office.folder)
    assert [s["n"] for s in board["shots"]] == [1, 2, 3] and board["shots"][0]["line"] == "Copy ten things at once"
    assert board["shots"][0]["prompt"].startswith("A desk. Camera: static.") and board["shots"][0]["still"] is True


async def test_a_still_is_served_by_number_only(office):
    add_storyboard(office.folder)
    response = await office.get(f"/api/shorts/{SHORT}/stills/2", headers=auth(office.token))
    assert response.status == 200 and await response.read() == b"PNG-2"
    assert response.headers["Content-Type"] == "image/png" and response.headers["Cache-Control"] == "no-store"
    for bad in ("0", "4", "21", "99", "x", "..%2Fscript.json", "1.png", "001"):
        response = await office.get(f"/api/shorts/{SHORT}/stills/{bad}", headers=auth(office.token))
        assert response.status == 404, bad


@pytest.mark.parametrize("token", [None, "not-a-paired-token"])
async def test_unpaired_gets_no_still_and_saves_no_ok(office, token):
    add_storyboard(office.folder)
    headers = auth(token) if token else {}
    response = await office.get(f"/api/shorts/{SHORT}/stills/1", headers=headers)
    assert response.status == 401 and b"PNG" not in await response.read()
    response = await office.post(f"/api/shorts/{SHORT}/storyboard/ok",
                                 json={"fingerprint": storyboard.fingerprint(office.folder)}, headers=headers)
    assert response.status == 401 and not storyboard.storyboard_approved(office.folder)


async def test_the_ok_tap_saves_the_ok_for_what_the_page_showed(office):
    add_storyboard(office.folder)
    shown = storyboard.fingerprint(office.folder)
    response = await office.post(f"/api/shorts/{SHORT}/storyboard/ok", json={"fingerprint": shown},
                                 headers=auth(office.token))
    data = await response.json()
    assert response.status == 200 and data == {"ok": True, "said": phone_module.STORYBOARD_OK}
    assert storyboard.storyboard_approved(office.folder)
    assert json.loads((office.folder.path / storyboard.OK).read_text())["from"] == "phone"
    assert Review(office.folder).status == "draft"  # never the upload approval


async def test_a_tap_on_a_stale_page_is_409_and_saves_nothing(office):
    add_storyboard(office.folder)
    shown = storyboard.fingerprint(office.folder)
    storyboard.replace_shot(office.folder, 2, "A changed line.",
                            {"subject": "A desk", "camera": "pan", "motion": "nothing"})
    response = await office.post(f"/api/shorts/{SHORT}/storyboard/ok", json={"fingerprint": shown},
                                 headers=auth(office.token))
    assert response.status == 409 and (await response.json())["error"] == phone_module.STORYBOARD_MOVED
    assert not (office.folder.path / storyboard.OK).exists()


def ok_tap(office):
    return office.post(f"/api/shorts/{SHORT}/storyboard/ok",
                       json={"fingerprint": storyboard.fingerprint(office.folder)}, headers=auth(office.token))


async def test_an_ok_tap_without_a_storyboard_is_409(office):
    response = await ok_tap(office)
    assert response.status == 409 and not (office.folder.path / storyboard.OK).exists()


@pytest.mark.parametrize("body", [{}, {"fingerprint": 5}, {"fingerprint": ""}])
async def test_a_bad_ok_body_is_400(office, body):
    add_storyboard(office.folder)
    response = await office.post(f"/api/shorts/{SHORT}/storyboard/ok", json=body, headers=auth(office.token))
    assert response.status == 400 and not (office.folder.path / storyboard.OK).exists()


async def test_no_ok_tap_while_paused(office):
    add_storyboard(office.folder)
    await office.hub.set_paused(True)
    response = await ok_tap(office)
    assert response.status == 409 and not (office.folder.path / storyboard.OK).exists()
