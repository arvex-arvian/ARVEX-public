"""Web Push to the iPhone web app (#112): a fake push service and fake keys, no phone, network or cryptography."""

import base64
import json
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.notify import Urgency
from arvex.notify.channels import PUSH_BODY, PushChannel
from arvex.notify.webpush import VapidKeys, clean_subscription, valid_endpoint
from arvex.phone import PhoneDevices, create_phone_app
from arvex.skills import SkillContext
from arvex.skills.phone import ALERTS_ARE_OFF, NO_ALERTS_YET, PhoneSkill

from .test_notify import Clock, FakeChannel, FakeSession, make

ENDPOINT = "https://web.push.apple.com/QSECRETENDPOINT123"
SECRET_TEXT = "the password is hunter2"


def b64(n: int) -> str:
    return base64.urlsafe_b64encode(bytes(range(n))).decode().rstrip("=")


def subscription(endpoint=ENDPOINT) -> dict:
    return {"endpoint": endpoint, "keys": {"p256dh": b64(65), "auth": b64(16)}}


class FakeKeys:
    """Stands in for VapidStore and VapidKeys: no cryptography needed."""

    def __init__(self, ok=True):
        self.ok = ok

    def get(self):
        return self if self.ok else None

    @property
    def public_b64url(self):
        return "PUBLICKEY"

    def headers(self, endpoint):
        return {"Authorization": "vapid t=JWT, k=PUBLICKEY"}


class Encoder:
    def __init__(self):
        self.seen = []

    def __call__(self, sub, payload):
        self.seen.append(payload)
        return b"ENCRYPTED:" + json.dumps(payload).encode()


class PushSession(FakeSession):
    pass


@pytest.fixture
def devices(tmp_path):
    return PhoneDevices(tmp_path / "phones.json", clock=Clock().mono)


def paired(devices, subscribed=True, endpoint=ENDPOINT):
    token = devices.pair(devices.new_code(), "iPhone")
    if subscribed:
        devices.set_push(token, clean_subscription(subscription(endpoint)))
    return token


def channel(devices, session, **kw):
    kw.setdefault("encrypt", Encoder())
    return PushChannel(devices, FakeKeys(), session_factory=lambda: session, save=devices.save, **kw)


# --- the subscribe API --------------------------------------------------------------------

@pytest.fixture
async def phone(devices):
    app = create_phone_app(UIHub(), devices, vapid=FakeKeys())
    async with TestClient(TestServer(app)) as client:
        client.devices = devices
        yield client


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def test_subscribe_and_unsubscribe_need_the_token(phone):
    for call in (phone.post("/api/push/subscribe", json=subscription()),
                 phone.delete("/api/push/subscribe"),
                 phone.get("/api/push/key"),
                 phone.post("/api/push/subscribe", json=subscription(), headers=auth("not-a-token"))):
        assert (await call).status == 401
    assert phone.devices.push_subs() == []


async def test_a_paired_phone_subscribes_once_and_can_unsubscribe(phone):
    token = paired(phone.devices, subscribed=False)
    key = await phone.get("/api/push/key", headers=auth(token))
    assert (await key.json())["key"] == "PUBLICKEY" and key.headers["Cache-Control"] == "no-store"
    assert (await phone.post("/api/push/subscribe", json=subscription(), headers=auth(token))).status == 200
    other = subscription("https://web.push.apple.com/another")
    assert (await phone.post("/api/push/subscribe", json=other, headers=auth(token))).status == 200
    assert [s["endpoint"] for s in phone.devices.push_subs()] == [other["endpoint"]]  # one per device
    saved = json.loads(phone.devices.path.read_text())
    assert saved["phones"][0]["push"]["endpoint"].endswith("/another")
    assert (await phone.delete("/api/push/subscribe", headers=auth(token))).status == 200
    assert phone.devices.push_subs() == []


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/x",  # not https
    "https://evil.example.com/x",  # not Apple's push service
    "https://push.apple.com.evil.com/x",
    "https://web.push.apple.com:8443/x",
    "https://127.0.0.1/x",
    "https://.push.apple.com/x",
    "",
])
async def test_an_endpoint_that_is_not_apples_push_service_is_refused(phone, endpoint):
    token = paired(phone.devices, subscribed=False)
    reply = await phone.post("/api/push/subscribe", json=subscription(endpoint), headers=auth(token))
    assert reply.status == 400 and phone.devices.push_subs() == []
    assert not valid_endpoint(endpoint)


async def test_bad_keys_and_bodies_are_refused(phone):
    token = paired(phone.devices, subscribed=False)
    bad_keys = {"endpoint": ENDPOINT, "keys": {"p256dh": b64(10), "auth": b64(16)}}
    bad_auth = {"endpoint": ENDPOINT, "keys": {"p256dh": b64(65), "auth": "not base64!"}}
    for body in (bad_keys, bad_auth, {"endpoint": ENDPOINT}, [1], {"endpoint": ENDPOINT, "keys": {"p256dh": 1}}):
        assert (await phone.post("/api/push/subscribe", json=body, headers=auth(token))).status == 400
    assert (await phone.post("/api/push/subscribe", data=b"{nope", headers=auth(token))).status == 400
    big = {**subscription(), "padding": "x" * 5000}
    assert (await phone.post("/api/push/subscribe", json=big, headers=auth(token))).status == 413
    assert phone.devices.push_subs() == []


async def test_a_subscription_that_cannot_be_saved_is_taken_back(phone, monkeypatch):
    token = paired(phone.devices, subscribed=False)

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(phone.devices, "save", broken)
    reply = await phone.post("/api/push/subscribe", json=subscription(), headers=auth(token))
    assert reply.status == 500 and phone.devices.push_subs() == []


async def test_no_key_means_the_phone_is_told_alerts_are_unavailable(devices):
    app = create_phone_app(UIHub(), devices, vapid=FakeKeys(ok=False))
    async with TestClient(TestServer(app)) as client:
        token = paired(devices, subscribed=False)
        assert (await client.get("/api/push/key", headers=auth(token))).status == 503


def test_push_on_and_subscriptions_survive_a_reload(devices):
    paired(devices)
    devices.push_on = False
    devices.save()
    again = PhoneDevices(devices.path)
    again.load()
    assert again.push_on is False and len(again.push_subs()) == 1
    assert "token_sha256" in devices.path.read_text()


def test_forgetting_the_phones_deletes_every_subscription(devices):
    paired(devices)
    paired(devices, endpoint="https://web.push.apple.com/second")
    assert len(devices.push_subs()) == 2
    devices.forget_all()
    assert devices.push_subs() == []


# --- sending ---------------------------------------------------------------------------

async def test_a_push_is_encrypted_signed_and_generic(devices):
    paired(devices)
    session, encoder = PushSession(status=201), Encoder()
    push = channel(devices, session, encrypt=encoder)
    assert push.configured
    assert await push.send(SECRET_TEXT, Urgency.URGENT)
    url, kwargs = session.calls[0]
    assert url == ENDPOINT and kwargs["allow_redirects"] is False
    assert encoder.seen == [{"title": "ARVEX", "body": "ARVEX needs your attention"}]
    assert SECRET_TEXT.encode() not in kwargs["data"]
    headers = kwargs["headers"]
    assert headers["Authorization"].startswith("vapid ") and headers["Urgency"] == "high"
    assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == "3600"
    assert await push.send(SECRET_TEXT, Urgency.NORMAL)
    assert encoder.seen[1]["body"] == "ARVEX has an update" == PUSH_BODY[Urgency.NORMAL]
    assert session.calls[1][1]["headers"]["Urgency"] == "normal"


async def test_a_gone_subscription_is_deleted_on_404_and_410(devices):
    for status in (404, 410):
        paired(devices)
        push = channel(devices, PushSession(status=status))
        assert await push.send("x", Urgency.NORMAL) is False
        assert devices.push_subs() == []
        assert not push.configured
        assert "QSECRETENDPOINT123" not in devices.path.read_text()
        devices.forget_all()


async def test_other_errors_keep_the_subscription_and_return_false(devices, caplog):
    paired(devices)
    caplog.set_level(logging.DEBUG)
    for session in (PushSession(status=500), PushSession(status=429),
                    PushSession(error=ConnectionError(f"boom {ENDPOINT}"))):
        assert await channel(devices, session).send("x", Urgency.NORMAL) is False
        assert len(devices.push_subs()) == 1
    assert "QSECRETENDPOINT123" not in caplog.text and "boom" not in caplog.text
    assert "HTTP 500" in caplog.text and "ConnectionError" in caplog.text


async def test_encryption_failing_is_false_not_a_crash(devices):
    paired(devices)

    def broken(sub, payload):
        raise ValueError("bad key")

    session = PushSession(status=201)
    assert await channel(devices, session, encrypt=broken).send("x", Urgency.NORMAL) is False
    assert session.calls == []


async def test_missing_push_key_is_false(devices):
    paired(devices)
    session = PushSession(status=201)
    push = PushChannel(devices, FakeKeys(ok=False), encrypt=Encoder(), session_factory=lambda: session)
    assert await push.send("x", Urgency.NORMAL) is False and session.calls == []


async def test_a_stored_non_apple_endpoint_is_never_posted_to(devices):
    token = paired(devices)
    devices._entry(token)["push"]["endpoint"] = "https://evil.example.com/x"  # edited data/phones.json
    session = PushSession(status=201)
    assert await channel(devices, session).send("x", Urgency.NORMAL) is False
    assert session.calls == []


async def test_dry_run_sends_nothing(devices, caplog):
    paired(devices)
    caplog.set_level(logging.INFO)
    session = PushSession(status=201)
    assert await channel(devices, session, dry_run=True).send(SECRET_TEXT, Urgency.NORMAL)
    assert session.calls == []
    assert "dry run" in caplog.text and "hunter2" not in caplog.text


def test_configured_needs_a_subscription_and_push_on(devices):
    push = channel(devices, PushSession())
    assert not push.configured
    paired(devices, subscribed=False)
    assert not push.configured
    paired(devices)
    assert push.configured
    devices.push_on = False
    assert not push.configured


def test_each_phone_with_a_subscription_gets_one(devices):
    paired(devices)
    paired(devices, endpoint="https://web.push.apple.com/second")
    assert len(devices.push_subs()) == 2


# --- the notifier's order --------------------------------------------------------------

def notifier_with(push_ok=True, push_configured=True, at_pc=False):
    push = FakeChannel("push", ok=push_ok, configured=push_configured)
    notifier, chans, _ = make(at_pc=at_pc, push=push)
    return notifier, chans


async def test_away_normal_alert_goes_to_push_and_stops_there():
    notifier, chans = notifier_with()
    await notifier.notify("hello")
    assert len(chans["push"].sent) == 1 and chans["telegram"].sent == []


async def test_away_normal_alert_falls_back_to_telegram_when_push_fails():
    notifier, chans = notifier_with(push_ok=False)
    await notifier.notify("hello")
    assert chans["telegram"].sent == [("hello", Urgency.NORMAL)]


async def test_order_is_unchanged_when_push_is_not_configured():
    notifier, chans = notifier_with(push_configured=False)
    await notifier.notify("hello")
    assert chans["push"].sent == [] and chans["telegram"].sent == [("hello", Urgency.NORMAL)]
    await notifier.notify("fire", Urgency.URGENT)
    assert chans["ntfy"].sent and chans["push"].sent == []


async def test_urgent_alert_pushes_and_still_runs_ntfy_and_telegram():
    notifier, chans = notifier_with()
    await notifier.notify("fire", Urgency.URGENT)
    assert len(chans["push"].sent) == 1 and chans["push"].sent[0][1] is Urgency.URGENT
    assert chans["ntfy"].sent and chans["telegram"].sent
    await notifier.close()


async def test_at_the_pc_push_is_not_used():
    notifier, chans = notifier_with(at_pc=True)
    await notifier.notify("hello")
    assert chans["push"].sent == [] and chans["spoken"].sent


async def test_push_has_an_hourly_limit():
    notifier, chans = notifier_with()
    for _ in range(12):
        await notifier.notify("hello")
    assert len(chans["push"].sent) == 10


async def test_send_to_push_reports_not_configured_when_alerts_are_off():
    notifier, _ = notifier_with(push_configured=False)
    assert await notifier.send_to("push", "Test") == "not_configured"


# --- the voice commands ----------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("send a test alert to my phone", "push test"),
    ("Send a test alert to my iPhone, please", "push test"),
    ("turn phone alerts off", "push off"),
    ("turn off phone alerts", "push off"),
    ("ARVEX, turn phone alerts on.", "push on"),
    ("turn my phone notifications on", "push on"),
    ("send me a test alert", None),  # that one is the ntfy test, in the alerts skill
    ("turn the lights off", None),
])
def test_skill_matches_the_push_commands(text, want):
    assert PhoneSkill().match(text) == want


class FakeNotifier:
    def __init__(self, outcome="sent"):
        self.outcome, self.sent = outcome, []

    async def send_to(self, name, text):
        self.sent.append((name, text))
        return self.outcome


@pytest.fixture
def skill(devices):
    skill = PhoneSkill()
    skill.devices = devices
    return skill


async def test_test_alert_says_so_when_no_phone_has_alerts(skill):
    notifier = FakeNotifier()
    assert await skill.run(SkillContext(notifier=notifier), "push test") == NO_ALERTS_YET
    assert notifier.sent == []


async def test_test_alert_goes_through_the_notifier(skill):
    paired(skill.devices)
    notifier = FakeNotifier()
    assert await skill.run(SkillContext(notifier=notifier), "push test") == "Test alert sent."
    assert notifier.sent[0][0] == "push"
    for outcome, words in (("failed", "couldn't reach"), ("held", "Quiet hours"), ("limited", "limit")):
        said = await skill.run(SkillContext(notifier=FakeNotifier(outcome)), "push test")
        assert words in said
    assert "can't send" in await skill.run(SkillContext(), "push test")


async def test_alerts_off_and_on_are_kept_across_restarts(skill):
    paired(skill.devices)
    assert await skill.run(SkillContext(), "push off") == ALERTS_ARE_OFF
    again = PhoneDevices(skill.devices.path)
    again.load()
    assert again.push_on is False and len(again.push_subs()) == 1  # still subscribed, just off
    assert await skill.run(SkillContext(notifier=FakeNotifier()), "push test") == ALERTS_ARE_OFF
    assert await skill.run(SkillContext(), "push on") == "Phone alerts are on."
    again.load()
    assert PhoneDevices(skill.devices.path).push_on is True


async def test_alerts_on_without_a_subscription_says_none_yet(skill):
    said = await skill.run(SkillContext(), "push on")
    assert NO_ALERTS_YET in said


async def test_alerts_setting_that_cannot_be_saved_says_so(skill, monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(skill.devices, "save", broken)
    assert "couldn't save" in await skill.run(SkillContext(), "push off")


async def test_forget_my_phones_also_deletes_the_subscriptions(skill):
    paired(skill.devices)
    assert await skill.run(SkillContext(), "forget") == "Done. I've unpaired your phone."
    assert skill.devices.push_subs() == []
    assert "QSECRETENDPOINT123" not in skill.devices.path.read_text()


# --- the real keys (needs pywebpush, which CI installs) ------------------------------------

def test_vapid_keys_are_made_once_signed_per_origin_and_never_logged(tmp_path, caplog):
    pytest.importorskip("py_vapid")
    pytest.importorskip("cryptography")
    caplog.set_level(logging.DEBUG)
    path = tmp_path / "data" / "vapid_private.pem"
    keys = VapidKeys.load_or_create(path)
    assert path.exists() and b"PRIVATE KEY" in path.read_bytes()
    again = VapidKeys.load_or_create(path)
    assert again.public_b64url == keys.public_b64url  # the same pair, not a new one
    assert len(base64.urlsafe_b64decode(keys.public_b64url + "==")) == 65
    header = keys.headers(ENDPOINT)["Authorization"]
    assert header.startswith("vapid t=") and keys.public_b64url in header
    assert keys.headers(ENDPOINT) == keys.headers("https://web.push.apple.com/other")  # cached by origin
    assert "PRIVATE" not in caplog.text
