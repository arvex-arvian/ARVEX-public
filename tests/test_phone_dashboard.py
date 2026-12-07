"""The phone Dashboard (#114): the read-only /api/dashboard, its masking, and "is my phone connected?"."""

import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.actionlog import MASK, ActionLog
from arvex.hub import UIHub
from arvex.jobs import Job
from arvex.phone import PhoneDevices, create_phone_app
from arvex.phone_dashboard import build_dashboard
from arvex.skills import SkillContext
from arvex.skills.pc_health import Battery
from arvex.skills.phone import PhoneSkill, phones_line
from arvex.watch import Watcher


class FakeReader:
    def __init__(self, battery="default", cpu=12.34, memory=56.0, broken=()):
        battery = Battery(80.0, True) if battery == "default" else battery
        self._battery,self._cpu, self._memory, self.broken = battery, cpu, memory, broken

    def _get(self, name, value):
        if name in self.broken:
            raise OSError("no sensor")
        return value

    def battery(self):
        return self._get("battery", self._battery)

    def cpu(self):
        return self._get("cpu", self._cpu)

    def memory(self):
        return self._get("memory", self._memory)


class FakeJobs:
    def __init__(self, jobs):
        self.jobs, self.calls = jobs, []

    def list(self):
        return list(self.jobs)

    def cancel(self, *a):  # a read-only dashboard must never reach these
        self.calls.append("cancel")

    start_task = start_command = cancel_all = cancel


class FakeWatchList:
    def __init__(self, watchers):
        self.watchers, self.calls = watchers, []

    def list(self):
        return list(self.watchers)

    def age(self, watcher):
        return 125.0

    def cancel(self, *a):
        self.calls.append("cancel")

    add = cancel


def watcher(label):
    return Watcher(label, None, 10.0, 60.0, "done", 0.0, 10.0)


def action_log(tmp_path, entries):
    log = ActionLog(tmp_path / "actions.jsonl")
    log.path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return log


def entry(n, **extra):
    return {"time": f"2026-01-01T10:{n:02d}:00+00:00", "tool": f"tool{n}", "decision": "allowed",
            "inputs": {"query": "my secret plan"}, "result": "private result", "source": "voice", **extra}


NOW = 1_000_100.0


async def build(tmp_path, **kw):
    sources = {"reader": FakeReader(), "jobs": FakeJobs([Job("a1", "build the app", NOW - 90)]),
               "watchlist": FakeWatchList([watcher("the download")]), "paused": False}
    sources.update(kw)
    if "actions" not in sources:
        sources["actions"] = action_log(tmp_path, [entry(1)])
    return await build_dashboard(now=lambda: NOW, **sources)


async def test_the_dashboard_json_has_the_agreed_shape(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "PRIVATE")
    monkeypatch.setattr("arvex.mouse_link.read_local", lambda: "linked")
    data = await build(tmp_path)
    assert data == {
        "online": True, "paused": False,
        "battery": {"percent": 80, "plugged_in": True}, "cpu": 12.3, "memory": 56.0,
        "mouse": {"DILSHAN": "unknown", "PRIVATE": "linked"},
        "jobs": [{"label": "build the app", "status": "running", "age": 90}],
        "watchers": [{"label": "the download", "age": 125}],
        "recent_actions": [{"time": "2026-01-01T10:01:00+00:00", "tool": "tool1", "decision": "allowed",
                            "source": "voice"}],
        "speed": [],
    }


async def test_only_the_last_ten_actions_come_back_newest_first_without_arguments_or_results(tmp_path):
    entries = [entry(n) for n in range(15)]
    data = await build(tmp_path, actions=action_log(tmp_path, entries))
    shown = data["recent_actions"]
    assert [a["tool"] for a in shown] == [f"tool{n}" for n in range(14, 4, -1)]
    assert all(set(a) == {"time", "tool", "decision", "source"} for a in shown)
    text = json.dumps(data)
    assert "my secret plan" not in text and "private result" not in text


async def test_labels_and_tool_names_are_masked_like_the_action_log(tmp_path):
    secret = "sk-ant-api03-" + "a" * 30
    data = await build(tmp_path, jobs=FakeJobs([Job("a1", f"deploy {secret}", NOW)]),
                       actions=action_log(tmp_path, [entry(1, tool=f"mail me@example.com {secret}")]))
    text = json.dumps(data)
    assert secret not in text and "me@example.com" not in text
    assert MASK in data["jobs"][0]["label"]


async def test_a_desktop_has_no_battery_and_a_failing_reading_is_null_not_a_crash(tmp_path):
    data = await build(tmp_path, reader=FakeReader(battery=None, broken=("cpu",)))
    assert data["battery"] is None and data["cpu"] is None and data["memory"] == 56.0


async def test_parts_that_are_off_give_empty_lists(tmp_path):
    data = await build(tmp_path, jobs=None, watchlist=None, actions=None, reader=None)
    assert data["jobs"] == [] and data["watchers"] == [] and data["recent_actions"] == []
    assert data["battery"] is None and data["cpu"] is None


async def test_an_unreadable_action_log_still_answers(tmp_path):
    data = await build(tmp_path, actions=ActionLog(tmp_path / "missing" / "actions.jsonl"))
    assert data["recent_actions"] == []


# --- the route --------------------------------------------------------------------------

@pytest.fixture
async def office(tmp_path):
    hub = UIHub()
    devices = PhoneDevices(tmp_path / "phones.json")
    jobs, watchlist = FakeJobs([Job("a1", "build", NOW - 5)]), FakeWatchList([watcher("download")])

    async def dashboard():
        return await build_dashboard(reader=FakeReader(), jobs=jobs, watchlist=watchlist,
                                     actions=action_log(tmp_path, [entry(1)]), paused=hub.paused, now=lambda: NOW)

    async with TestClient(TestServer(create_phone_app(hub, devices, dashboard=dashboard))) as client:
        client.hub, client.devices, client.jobs, client.watchlist = hub, devices, jobs, watchlist
        client.token = devices.pair(devices.new_code(), "iPhone")
        yield client


def auth(client):
    return {"Authorization": f"Bearer {client.token}"}


async def test_the_dashboard_needs_a_paired_token(office):
    assert (await office.get("/api/dashboard")).status == 401
    assert (await office.get("/api/dashboard", headers={"Authorization": "Bearer nope"})).status == 401
    response = await office.get("/api/dashboard", headers=auth(office))
    assert response.status == 200 and response.headers["Cache-Control"] == "no-store"
    assert (await response.json())["jobs"][0]["label"] == "build"


async def test_the_dashboard_only_reads_and_never_changes_anything(office):
    for method in (office.post, office.put, office.delete):
        assert (await method("/api/dashboard", headers=auth(office))).status == 405
    before = (list(office.jobs.jobs), list(office.watchlist.watchers), office.hub.paused)
    for _ in range(3):
        await office.get("/api/dashboard", headers=auth(office))
    assert (list(office.jobs.jobs), list(office.watchlist.watchers), office.hub.paused) == before
    assert office.jobs.calls == [] and office.watchlist.calls == []
    await office.hub.set_paused(True)
    assert (await (await office.get("/api/dashboard", headers=auth(office))).json())["paused"] is True
    assert office.hub.paused is True  # reading it never resumed anything


async def test_a_failing_dashboard_is_a_503_the_page_shows_as_offline(tmp_path):
    async def broken():
        raise RuntimeError("boom")

    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(UIHub(), devices, dashboard=broken))) as client:
        token = devices.pair(devices.new_code(), "iPhone")
        response = await client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
        assert response.status == 503
        none = create_phone_app(UIHub(), devices)  # no provider wired
    async with TestClient(TestServer(none)) as client:
        response = await client.get("/api/dashboard", headers={"Authorization": f"Bearer {token}"})
        assert response.status == 503


async def test_a_stranger_host_is_refused(office):
    response = await office.get("/api/dashboard", headers={**auth(office), "Host": "evil.example.com"})
    assert response.status == 403


# --- "is my phone connected?" ------------------------------------------------------------

@pytest.mark.parametrize("text", ["ARVEX, is my phone connected?", "is my iPhone online", "are my phones connected",
                                  "is my phone connected to ARVEX"])
def test_the_connected_question_matches(text):
    assert PhoneSkill().match(text) == "connected"


@pytest.mark.parametrize("text", ["is my phone charged", "is the phone number connected to my bank",
                                  "is my phone connected to the wifi"])
def test_other_phone_questions_go_to_claude(text):
    assert PhoneSkill().match(text) is None


@pytest.mark.parametrize("paired, online, line", [
    (0, 0, "No phone is paired."),
    (1, 1, "One phone paired, and it's online."),
    (1, 0, "One phone paired, but it isn't online right now."),
    (2, 2, "Two phones paired, and all are online."),
    (2, 1, "Two phones paired, and one online now."),
    (3, 0, "Three phones paired, but none are online right now."),
])
def test_the_answer_counts_phones(paired, online, line):
    assert phones_line(paired, online) == line


async def test_the_skill_counts_the_phones_with_an_open_socket(tmp_path):
    hub = UIHub()
    skill = PhoneSkill()
    skill.devices = devices = PhoneDevices(tmp_path / "phones.json")
    first = devices.pair(devices.new_code(), "iPhone")
    devices.pair(devices.new_code(), "iPad")
    assert skill.tier_for("connected").name == "SAFE"
    async with TestClient(TestServer(create_phone_app(hub, devices))) as client:
        assert await skill.run(SkillContext(), "connected") == "Two phones paired, but none are online right now."
        ws = await client.ws_connect("/api/ws")
        await ws.send_json({"type": "hello", "token": first})
        await ws.receive_json(timeout=2)
        assert await skill.run(SkillContext(), "connected") == "Two phones paired, and one online now."
        await ws.close()
