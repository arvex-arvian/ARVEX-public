"""The other office senders use office_push (#2306): usage watch, speed alarm and office alarm. No network."""

import io
import json

import office_push  # scripts/office-pc, on the path from conftest
import pytest

from arvex.notify import Urgency
from arvex.notify.channels import NtfyChannel
from arvex.watch.office_checks import Problem
from scripts import office_alarm_push, platform_safety, usage_watch
from tests.test_notify import FakeSession

TOPIC = "secret_topic-123"
LINK = "https://claude.ai/code/project/chan_X?thread=cmsg_Y"


@pytest.fixture
def pushes(monkeypatch, tmp_path):
    sent = []

    def urlopen(req, timeout=0):
        sent.append(req)
        return io.BytesIO()
    monkeypatch.setattr(office_push.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", LINK)
    (tmp_path / "push-log").mkdir()
    return sent


def logged():
    return office_push.SENT_LOG.read_text(encoding="utf-8").splitlines()


def test_usage_watch_push_opens_the_thread_and_is_logged(pushes):
    assert usage_watch.ntfy(TOPIC, "90% of the week used") is True
    assert pushes[0].get_header("Click") == LINK and pushes[0].get_header("Title") == "ARVEX usage"
    assert logged()[0].endswith(" usage_watch | ARVEX usage | 90% of the week used")


def test_speed_alarm_push_opens_the_thread_and_is_logged(pushes):
    platform_safety.ntfy(TOPIC, "ARVEX office paused by the speed alarm: 300 comments")
    assert pushes[0].get_header("Click") == LINK and pushes[0].get_header("Title") == "ARVEX speed alarm"
    assert " platform_safety | ARVEX speed alarm | ARVEX office paused" in logged()[0]


def test_speed_alarm_push_with_no_link_still_goes(monkeypatch, pushes):
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", "")
    platform_safety.ntfy(TOPIC, "paused")
    assert pushes[0].get_header("Click") is None and pushes[0].data == b"paused"


async def test_ntfy_channel_sends_click_only_when_given():
    session = FakeSession()
    assert await NtfyChannel(TOPIC, "", session_factory=lambda: session, click=LINK).send("x", Urgency.NORMAL)
    assert await NtfyChannel(TOPIC, "", session_factory=lambda: session).send("y", Urgency.NORMAL)
    assert session.calls[0][1]["headers"]["Click"] == LINK and "Click" not in session.calls[1][1]["headers"]


def test_office_alarm_channel_reads_the_thread_link(monkeypatch):
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", LINK)
    assert office_alarm_push._ntfy()._click == LINK
    monkeypatch.setenv("ARVEX_OFFICE_THREAD_URL", "")
    assert office_alarm_push._ntfy()._click == ""


class FakeChannel:
    configured = True

    def __init__(self, ok):
        self.ok = ok

    async def send(self, text, urgency):
        return self.ok


@pytest.mark.parametrize("ok", [True, False])
async def test_office_alarm_logs_only_a_push_that_went_out(monkeypatch, tmp_path, ok):
    (tmp_path / "push-log").mkdir()
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    old = {"last_run": None, "problems": {}, "cooldown": {}}
    new = {"last_run": "now", "problems": {"gitea_down": {"told": "now"}}, "cooldown": {}}
    out = await office_alarm_push._tell(tmp_path / "alarm.json", old, new, [Problem("gitea_down", True, 0)], [],
                                        "summary", lambda tell, rec: f"Gitea has stopped answering. {TOPIC}",
                                        FakeChannel(ok), False)
    log = office_push.SENT_LOG
    if ok:
        assert "push: sent" in out
        [line] = log.read_text(encoding="utf-8").splitlines()
        assert line.endswith(" office_alarm | ARVEX alert | Gitea has stopped answering. ***")
    else:
        assert "push: skipped" in out and not log.exists()
    assert json.loads((tmp_path / "alarm.json").read_text(encoding="utf-8"))
