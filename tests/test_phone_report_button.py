"""The phone app's "Report a problem" button (#2167): a paired phone saves the same local report as the voice ask, at
most once a minute, and nothing is uploaded. A fake save: no real log is read and no folder is written."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from arvex import phone_routes_report as rr
from arvex.hub import UIHub
from arvex.phone import create_phone_app
from arvex.phone_keys import _hash

from .test_phone import Clock, PhoneDevices
from .test_phone_dashboard_js import run

PHONE = Path(__file__).resolve().parents[1] / "web" / "phone"


class FakeState:
    def need_token(self, request):
        if request.headers.get("Authorization") != "Bearer good":
            raise web.HTTPUnauthorized()


def app_with(save, clock):
    app = web.Application()
    app.router.add_post("/api/report", rr.report_routes(FakeState(), log_path=lambda: Path("arvex.log"),
                                                        reports_root=Path("reports"), save=save, clock=clock)["report"])
    return app


@pytest.fixture
def saves():
    return []


async def test_a_paired_phone_saves_one_report_a_minute(saves):
    now = [100.0]

    def save(log_path, root):
        saves.append((log_path.name, root.name))
        return SimpleNamespace(folder=Path("20261127-200000"), lines=12, phone_events=3)

    async with TestClient(TestServer(app_with(save, lambda: now[0]))) as client:
        ok = await client.post("/api/report", headers={"Authorization": "Bearer good"})
        assert ok.status == 200 and (await ok.json()) == {"ok": True, "message": "Saved. I'll look at it."}
        again = await client.post("/api/report", headers={"Authorization": "Bearer good"})
        assert again.status == 429 and (await again.json())["message"] == rr.TOO_SOON
        now[0] += rr.REPORT_GAP
        assert (await client.post("/api/report", headers={"Authorization": "Bearer good"})).status == 200
    assert saves == [("arvex.log", "reports"), ("arvex.log", "reports")]


async def test_no_token_no_report(saves):
    async with TestClient(TestServer(app_with(lambda *a: saves.append(a), lambda: 0.0))) as client:
        assert (await client.post("/api/report")).status == 401
    assert saves == []


async def test_a_failed_save_still_answers():
    def broken(*args):
        raise OSError("disk full")

    async with TestClient(TestServer(app_with(broken, lambda: 0.0))) as client:
        answer = await client.post("/api/report", headers={"Authorization": "Bearer good"})
        assert answer.status == 500 and (await answer.json())["message"] == rr.FAILED
        assert answer.headers["Cache-Control"] == "no-store"


async def test_a_retry_after_a_failed_save_is_not_told_a_report_was_saved(saves):
    broken = [True]

    def save(log_path, root):
        if broken[0]:
            raise OSError("disk full")
        saves.append(root.name)
        return SimpleNamespace(folder=Path("20261127-200000"), lines=1, phone_events=0)

    async with TestClient(TestServer(app_with(save, lambda: 100.0))) as client:
        assert (await client.post("/api/report", headers={"Authorization": "Bearer good"})).status == 500
        assert (await client.post("/api/report", headers={"Authorization": "Bearer good"})).status == 500
        broken[0] = False
        retry = await client.post("/api/report", headers={"Authorization": "Bearer good"})
        assert retry.status == 200 and (await retry.json())["message"] == "Saved. I'll look at it."
        too_soon = await client.post("/api/report", headers={"Authorization": "Bearer good"})
        assert too_soon.status == 429 and too_soon.headers["Cache-Control"] == "no-store"
    assert saves == ["reports"]


async def test_the_minute_is_kept_by_token_hash_not_the_raw_token():
    handler = rr.report_routes(FakeState(), log_path=lambda: Path("arvex.log"), reports_root=Path("reports"),
                               save=lambda *a: SimpleNamespace(folder=Path("x"), lines=0, phone_events=0),
                               clock=lambda: 0.0)["report"]
    app = web.Application()
    app.router.add_post("/api/report", handler)
    async with TestClient(TestServer(app)) as client:
        assert (await client.post("/api/report", headers={"Authorization": "Bearer good"})).status == 200
    last = next(c.cell_contents for c in handler.__closure__ if isinstance(c.cell_contents, dict))
    assert list(last) == [_hash("good")]  # the raw token isn't held in one more place


async def test_the_phone_app_has_the_route_behind_the_token(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json", clock=Clock())
    async with TestClient(TestServer(create_phone_app(UIHub(), devices))) as client:
        assert (await client.post("/api/report")).status == 401


def test_the_button_sits_in_the_dashboard_and_posts_with_the_token():
    page = (PHONE / "index.html").read_text(encoding="utf-8")
    assert 'id="dash-report"' in page and page.index('id="dash-stop"') < page.index('id="dash-report"')
    dash = (PHONE / "dashboard.js").read_text(encoding="utf-8")
    assert 'deps.fetch("/api/report", { method: "POST"' in dash and 'Bearer ${deps.getToken()}' in dash
    assert 'dashboard.report()' in (PHONE / "phone-panels.js").read_text(encoding="utf-8")


# dashboard.report() itself, run in node with a fake DOM (tests/dashboard_harness.js)
@pytest.mark.parametrize(("scenario", "note", "result"), [
    ("report_saved", "Saved. I'll look at it.", True),
    ("report_too_soon", "A report was saved a moment ago.", False),
    ("report_not_json", "That didn't work. Try again.", False),
    ("report_offline", "Not connected to the PC. Try again.", False),
])
def test_the_button_shows_the_pcs_answer(scenario, note, result):
    out = run(scenario)
    assert out["note"] == note and out["result"] is result
    assert out["sent"] == [{"url": "/api/report", "auth": "Bearer tok"}]
    assert out["busyDuring"] is True and out["reportDisabled"] is False  # disabled while posting, back after


def test_a_double_tap_posts_once():
    out = run("report_double_tap")
    assert out["second"] is False and len(out["sent"]) == 1 and out["note"] == "Saved. I'll look at it."


def test_report_sits_clear_of_stop_with_a_full_touch_target():
    css = (PHONE / "phone-quick.css").read_text(encoding="utf-8")
    block = re.search(r"#dash-report \{([^}]*)\}", css).group(1)
    assert "margin-top: 12px" in block and "min-height: 44px" in block
