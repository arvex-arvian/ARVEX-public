"""youtube_auth skill: connect, status, disconnect with a fake Google, fake browser and in-memory token store."""

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex import google_oauth as g
from arvex.skills import SkillContext, discover, find_skill, run_skill
from arvex.skills import youtube_auth as ya
from arvex.vault.types import SecretStr

from .test_google_oauth import ACCESS, REFRESH, Browser, FakePost, hit

SCOPES = ya.SCOPES  # numbers (#848), comment replies (#849) and uploads (approved Shorts only, always private)
GOOD = (200, {"refresh_token": REFRESH, "access_token": ACCESS, "expires_in": 3600, "scope": " ".join(SCOPES)})


class Notifier:
    def __init__(self):
        self.lines = []

    async def notify(self, text, urgency=None):
        self.lines.append(text)


def build(post, store=None, client=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "id.apps" if client else "")
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-SECRET-0123456789" if client else "")
    g._access_cache.clear()
    skill = ya.YouTubeAuthSkill()
    ctx = SkillContext(notifier=Notifier())
    assert skill.setup(ctx) is True
    skill.store = store or g.MemoryTokenStore()
    skill.post = post
    return skill, ctx


async def say(skill, ctx, request, speaker=None):
    ctx.speaker = speaker
    return "".join([p async for p in run_skill(skill, ctx, request)])


def signed_in(store):
    store.save("youtube", g.Grant(SecretStr(REFRESH), SCOPES))


def test_found_automatically_and_offers_no_tool_to_claude():
    assert ya.YouTubeAuthSkill in discover()
    assert ya.YouTubeAuthSkill().tools() == []


@pytest.mark.parametrize("text,kind", [
    ("ARVEX, connect YouTube", "connect"), ("Connect to YouTube please", "connect"),
    ("sign in to YouTube", "connect"), ("link my YouTube account", "connect"),
    ("Is YouTube connected?", "status"), ("ARVEX, am I signed in to YouTube", "status"),
    ("disconnect YouTube", "disconnect"), ("ARVEX, sign out of YouTube.", "disconnect"),
])
def test_phrases(text, kind):
    skill = ya.YouTubeAuthSkill()
    assert skill.match(text) == kind
    assert find_skill([skill], text) == (skill, kind)


@pytest.mark.parametrize("text", [
    "connect to YouTube and upload my video", "what's on YouTube", "open YouTube", "play something on YouTube",
    "is YouTube down", "disconnect the speakers", "connect the wifi", "how do I connect YouTube to my TV",
])
def test_near_misses_go_to_claude(text):
    assert ya.YouTubeAuthSkill().match(text) is None


async def test_status_with_no_token(monkeypatch):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    assert await say(skill, ctx, "status") == ya.SAID_NOT_CONNECTED
    assert skill.post.calls == []


async def test_status_with_a_valid_token_refreshes_once(monkeypatch):
    post = FakePost((200, {"access_token": ACCESS, "expires_in": 3600}))
    skill, ctx = build(post, monkeypatch=monkeypatch)
    signed_in(skill.store)
    assert await say(skill, ctx, "status") == ya.SAID_CONNECTED
    assert await say(skill, ctx, "status") == ya.SAID_CONNECTED
    assert len(post.calls) == 1  # the second answer comes from memory


async def test_status_after_refresh_failure_says_sign_in_again_and_drops_the_grant(monkeypatch):
    skill, ctx = build(FakePost((400, {"error": "invalid_grant"})), monkeypatch=monkeypatch)
    signed_in(skill.store)
    assert await say(skill, ctx, "status") == ya.SAID_RECONNECT
    assert skill.store.load("youtube") is None
    assert ctx.notifier.lines == []  # and nothing opened a browser by itself


async def test_status_when_google_is_unreachable_keeps_the_grant(monkeypatch):
    skill, ctx = build(FakePost(g.GoogleUnreachable("x")), monkeypatch=monkeypatch)
    signed_in(skill.store)
    assert await say(skill, ctx, "status") == ya.SAID_OFFLINE
    assert skill.store.load("youtube") is not None


async def test_status_with_missing_scope_asks_to_reconnect(monkeypatch):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    skill.store.save("youtube", g.Grant(SecretStr(REFRESH), SCOPES[:1]))
    assert await say(skill, ctx, "status") == ya.SAID_RECONNECT


@pytest.mark.parametrize("kind", ["connect", "status"])
async def test_missing_client_config_says_which_step(kind, monkeypatch):
    skill, ctx = build(FakePost(GOOD), client=False, monkeypatch=monkeypatch)
    assert skill.client is None
    assert await say(skill, ctx, kind) == ya.SAID_NO_CLIENT


async def test_connect_opens_the_browser_then_announces_the_result(monkeypatch):
    post = FakePost(GOOD)
    skill, ctx = build(post, monkeypatch=monkeypatch)
    skill.open_browser = browser = Browser()
    line = await say(skill, ctx, "connect")
    assert line == ya.SAID_OPENED and browser.url.startswith(g.AUTH_URL)
    assert set(browser.query["scope"].split()) == set(ya.SCOPES)
    assert "https://www.googleapis.com/auth/youtube" not in browser.query["scope"].split()  # never full control
    assert await say(skill, ctx, "connect") == ya.SAID_RUNNING  # a second one is not started
    await browser.allow()
    await asyncio.wait_for(skill._task, 5)
    assert ctx.notifier.lines == [ya.SAID_NOW_CONNECTED]
    saved = skill.store.load("youtube")
    assert saved.refresh_token.get_secret_value() == REFRESH and saved.scopes == SCOPES


async def test_connect_denied_announces_failure_and_saves_nothing(monkeypatch):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    skill.open_browser = browser = Browser()
    await say(skill, ctx, "connect")
    await hit(browser.port, "/?code=x&state=forged")
    await asyncio.wait_for(skill._task, 5)
    assert ctx.notifier.lines == [ya.SAID_NOT_FINISHED] and skill.store.load("youtube") is None


async def test_connect_when_the_browser_cannot_open_points_at_the_console(monkeypatch, capsys):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    skill.open_browser = Browser(result=False)
    assert await say(skill, ctx, "connect") == ya.SAID_NO_BROWSER
    await skill.close()


async def test_close_cancels_a_waiting_sign_in(monkeypatch):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    skill.open_browser = Browser()
    await say(skill, ctx, "connect")
    await skill.close()
    assert skill._task is None and ctx.notifier.lines == []


async def test_connect_and_disconnect_are_refused_from_the_phone_but_status_is_not(monkeypatch):
    skill, ctx = build(FakePost((200, {"access_token": ACCESS})), monkeypatch=monkeypatch)
    signed_in(skill.store)
    phone = SimpleNamespace(trigger="remote")
    assert await say(skill, ctx, "connect", phone) == ya.SAID_AT_THE_PC
    assert await say(skill, ctx, "disconnect", phone) == ya.SAID_AT_THE_PC
    assert skill.store.load("youtube") is not None and skill._task is None
    assert await say(skill, ctx, "status", phone) == ya.SAID_CONNECTED
    assert ya.YouTubeAuthSkill.needs_speaker is True


async def test_disconnect_deletes_locally_then_revokes(monkeypatch):
    post = FakePost((200, {}))
    skill, ctx = build(post, monkeypatch=monkeypatch)
    signed_in(skill.store)
    assert await say(skill, ctx, "disconnect") == ya.SAID_DISCONNECTED
    assert skill.store.load("youtube") is None
    assert post.calls == [(g.REVOKE_URL, {"token": REFRESH})]


async def test_disconnect_offline_still_deletes_locally(monkeypatch):
    skill, ctx = build(FakePost(g.GoogleUnreachable("x")), monkeypatch=monkeypatch)
    signed_in(skill.store)
    assert await say(skill, ctx, "disconnect") == ya.SAID_DISCONNECTED_LOCAL
    assert skill.store.load("youtube") is None


async def test_disconnect_when_not_connected(monkeypatch):
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    assert await say(skill, ctx, "disconnect") == ya.SAID_NOTHING_TO_REMOVE
    assert skill.post.calls == []


async def test_credential_manager_failure_is_one_sentence(monkeypatch):
    class Broken(g.MemoryTokenStore):
        def load(self, product):
            raise g.StoreError("Credential Manager failed (OSError).")

    skill, ctx = build(FakePost(GOOD), store=Broken(), monkeypatch=monkeypatch)
    for kind in ("status", "disconnect"):
        assert await say(skill, ctx, kind) == ya.SAID_STORE


async def test_nothing_secret_is_logged_or_spoken(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    skill, ctx = build(FakePost(GOOD), monkeypatch=monkeypatch)
    skill.open_browser = browser = Browser()
    spoken = [await say(skill, ctx, "connect")]
    await browser.allow(code="auth-code-SECRET-123456")
    await asyncio.wait_for(skill._task, 5)
    spoken += [await say(skill, ctx, "status"), await say(skill, ctx, "disconnect")] + ctx.notifier.lines
    text = caplog.text + " ".join(spoken)
    for secret in (REFRESH, ACCESS, "auth-code-SECRET-123456", "client-SECRET-0123456789", browser.query["state"]):
        assert secret not in text


async def test_a_phone_request_is_turned_down_through_the_assistant_with_voice_lock_off(monkeypatch):
    # Voice lock is off by default, so no speaker check runs. The phone must still be turned down (#840 review).
    from arvex.assistant import Assistant, Event

    from .fakes import FakeBrain, FakeSynth, RecordingHub

    post = FakePost((200, {}))
    skill, ctx = build(post, monkeypatch=monkeypatch)
    signed_in(skill.store)
    synth = FakeSynth()
    assistant = Assistant(RecordingHub(), FakeBrain("Chat reply."), synth, follow_up_seconds=0,
                          skills=[skill], skill_context=ctx)
    await assistant._handle(Event("ask", "disconnect YouTube", trigger="remote"))
    assert ya.SAID_AT_THE_PC in synth.texts
    assert skill.store.load("youtube") is not None and post.calls == []  # nothing deleted, nothing revoked
    await assistant._handle(Event("ask", "disconnect YouTube", trigger="typed"))
    assert skill.store.load("youtube") is None and post.calls
