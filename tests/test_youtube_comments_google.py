"""The real YouTube comments client and the shared sign-in token, with a fake Google. No network."""

import asyncio
import json

import pytest

from arvex import google_oauth as g
from arvex.skills import SkillContext
from arvex.skills import youtube_comments as yc
from arvex.vault.types import SecretStr
from arvex.youtube import comments as cm
from arvex.youtube import comments_google as cg
from arvex.youtube import signin
from arvex.youtube.analytics import YouTubeError, YouTubeNotConnected, YouTubeUnreachable
from arvex.youtube.comments import API, GoogleComments, aiohttp_call

CHANNEL = "UCmine"


def thread(cid, video="v1", text="How do I do this?", author="UCfan", replies=0, name="@Sam"):
    return {"snippet": {"totalReplyCount": replies, "topLevelComment": {"id": cid, "snippet": {
        "videoId": video, "authorChannelId": {"value": author}, "authorDisplayName": name,
        "textOriginal": text, "publishedAt": "2026-10-27T09:00:00Z"}}}}


class FakeGoogle:
    def __init__(self, threads=(), status=None, reply=None):
        self.threads = list(threads)
        self.status = status
        self.reply = reply if reply is not None else {"id": "r1"}
        self.calls = []

    async def __call__(self, method, url, params, body, token):
        assert token.get_secret_value() == "tok"
        self.calls.append((method, url.removeprefix(API), params, body))
        if self.status:
            return self.status
        path = url.removeprefix(API)
        if path == "channels":
            return 200, {"items": [{"id": CHANNEL}]}
        if path == "commentThreads":
            return 200, {"items": self.threads}
        if path == "videos":
            return 200, {"items": [{"id": v, "snippet": {"title": f"Title {v}"}} for v in params["id"].split(",")]}
        if path == "comments":
            return 200, self.reply
        raise AssertionError(path)


async def tok():
    return SecretStr("tok")


async def test_only_unanswered_comments_from_others_with_their_video_title():
    google = FakeGoogle([thread("c1"), thread("c2", replies=1), thread("c3", author=CHANNEL),
                         thread("c4", video="v2", name="Ana")])
    client = GoogleComments(tok, call=google)
    found = await client.list_new()
    assert [(c.id, c.video_title, c.author) for c in found] == [("c1", "Title v1", "Sam"), ("c4", "Title v2", "Ana")]
    assert found[0].published.year == 2026 and found[0].text == "How do I do this?"
    _, _, params, _ = google.calls[1]
    assert params["allThreadsRelatedToChannelId"] == CHANNEL and params["textFormat"] == "plainText"
    await client.list_new()
    assert [c[1] for c in google.calls].count("channels") == 1  # the channel id is remembered
    assert await GoogleComments(tok, call=FakeGoogle()).list_new() == []


async def test_a_reply_is_posted_under_its_parent():
    google = FakeGoogle()
    assert await GoogleComments(tok, call=google).post_reply("c1", "Thanks!") == "r1"
    assert google.calls == [("POST", "comments", {"part": "snippet"},
                             {"snippet": {"parentId": "c1", "textOriginal": "Thanks!"}})]
    with pytest.raises(YouTubeUnreachable):
        await GoogleComments(tok, call=FakeGoogle(reply={})).post_reply("c1", "Thanks!")


@pytest.mark.parametrize("status,error", [
    ((401, {}), YouTubeNotConnected),
    ((403, {"error": {"errors": [{"reason": "insufficientPermissions"}]}}), YouTubeNotConnected),
    ((403, {"error": {"errors": [{"reason": "quotaExceeded"}]}}), YouTubeUnreachable),
    ((500, {}), YouTubeUnreachable)])
async def test_google_errors_become_the_spoken_ones(status, error):
    with pytest.raises(error):
        await GoogleComments(tok, call=FakeGoogle(status=status)).list_new()


async def test_network_trouble_never_leaks_the_url():
    async def boom(*args):
        raise RuntimeError(f"failed {API}comments?key=secret")

    async def slow(*args):
        await asyncio.sleep(1)

    with pytest.raises(YouTubeUnreachable) as err:
        await GoogleComments(tok, call=boom).post_reply("c1", "x")
    assert "secret" not in str(err.value) and err.value.__cause__ is None
    cg_timeout = cg.CALL_TIMEOUT
    try:
        cg.CALL_TIMEOUT = 0.01  # patched where `GoogleComments._call` reads it (#1768)
        with pytest.raises(YouTubeUnreachable, match="did not answer"):
            await GoogleComments(tok, call=slow).post_reply("c1", "x")
    finally:
        cg.CALL_TIMEOUT = cg_timeout


async def test_the_production_call_refuses_other_hosts():
    with pytest.raises(YouTubeError):
        await aiohttp_call("GET", "https://evil.example/youtube/v3/", {}, None, SecretStr("t"))


# --- the shared sign-in token ----------------------------------------------------------------------------

CLIENT = g.GoogleClient("id", SecretStr("secret"))


def source(scopes, grant_scopes, post=None, client=CLIENT):
    store = g.MemoryTokenStore()
    if grant_scopes is not None:
        store.save("youtube", g.Grant(SecretStr("refresh-x"), tuple(grant_scopes)))

    async def ok(url, data):
        return 200, {"access_token": "tok", "expires_in": 3600}

    return signin.token_source(scopes, client=lambda: client, store=lambda: store, post=post or ok), store


async def test_each_caller_needs_only_its_own_scopes():
    g._access_cache.clear()
    old = (signin.READONLY, signin.ANALYTICS)  # a grant made before the reply scope existed
    stats, _ = source(signin.STATS_SCOPES, old)
    assert (await stats()).get_secret_value() == "tok"
    replies, _ = source(signin.COMMENT_SCOPES, old)
    with pytest.raises(YouTubeNotConnected):
        await replies()
    full, _ = source(signin.COMMENT_SCOPES, signin.ALL_SCOPES)
    assert (await full()).get_secret_value() == "tok"


async def test_no_client_no_grant_expired_and_offline():
    g._access_cache.clear()
    with pytest.raises(YouTubeNotConnected):
        await source(signin.STATS_SCOPES, signin.ALL_SCOPES, client=None)[0]()
    with pytest.raises(YouTubeNotConnected):
        await source(signin.STATS_SCOPES, None)[0]()

    async def expired(url, data):
        return 400, {"error": "invalid_grant"}

    with pytest.raises(YouTubeNotConnected):
        await source(signin.STATS_SCOPES, signin.ALL_SCOPES, post=expired)[0]()

    async def down(url, data):
        return 503, {}

    with pytest.raises(YouTubeUnreachable):
        await source(signin.STATS_SCOPES, signin.ALL_SCOPES, post=down)[0]()


def test_make_client_needs_the_google_client_in_env(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    assert cm.make_client() is None
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    assert isinstance(cm.make_client(), GoogleComments)


# --- set-aside comments are not sorted twice ----------------------------------------------------------

async def test_held_comments_are_skipped_on_the_next_check(tmp_path, monkeypatch):
    held = tmp_path / "held.json"
    held.write_text(json.dumps([{"id": "c1", "author": "x", "text": "spam"}]), encoding="utf-8")
    assert cm.held_ids(held) == {"c1"} and cm.held_ids(tmp_path / "none.json") == set()
    skill = yc.YoutubeCommentsSkill()
    skill.held_file = held
    skill.client = GoogleComments(tok, call=FakeGoogle([thread("c1")]))
    lines = [line async for line in await skill.run(SkillContext(), ("check", 0))]
    assert lines[-1] == yc.SAID_NONE_NEW
