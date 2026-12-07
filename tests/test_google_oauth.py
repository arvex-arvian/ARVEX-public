"""google_oauth: loopback sign-in with PKCE, refresh, revoke, token store. No network, no Google account."""

import asyncio
import json
import logging
from urllib.parse import parse_qs, urlsplit

import pytest

from arvex import google_oauth as g
from arvex.vault.types import SecretStr

REFRESH = "1//refresh-SECRET-0123456789abcdef"
ACCESS = "ya29.access-SECRET-0123456789abcdef"
SCOPES = ("https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/yt-analytics.readonly")
CLIENT = g.GoogleClient("id.apps.googleusercontent.com", SecretStr("client-SECRET-0123456789"))


class FakePost:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def __call__(self, url, data):
        self.calls.append((url, dict(data)))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


GOOD = (200, {"refresh_token": REFRESH, "access_token": ACCESS, "expires_in": 3600, "scope": " ".join(SCOPES)})


class Browser:
    """Stands in for webbrowser.open: remembers the URL and returns what it is told to."""

    def __init__(self, result=True):
        self.result = result
        self.url = None
        self.seen = asyncio.Event()
        self.loop = asyncio.get_running_loop()

    def __call__(self, url):
        self.url = url
        self.loop.call_soon_threadsafe(self.seen.set)
        return self.result

    @property
    def query(self):
        return {k: v[0] for k, v in parse_qs(urlsplit(self.url).query).items()}

    @property
    def port(self):
        return int(self.query["redirect_uri"].rsplit(":", 1)[1].rstrip("/"))

    def allow(self, code="the-code"):
        return hit(self.port, "/?code=" + code + "&state=" + self.query["state"])


async def hit(port, path_query, host=None):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    host = host or "127.0.0.1:" + str(port)
    writer.write(("GET " + path_query + " HTTP/1.1\r\nHost: " + host + "\r\n\r\n").encode())
    await writer.drain()
    data = await reader.read()
    writer.close()
    return data.decode()


async def start(post, browser, timeout=5.0, opened=None):
    task = asyncio.create_task(
        g.sign_in(CLIENT, SCOPES, post=post, open_browser=browser, timeout=timeout, opened=opened))
    await asyncio.wait_for(browser.seen.wait(), 5)
    return task


async def test_first_sign_in_uses_pkce_state_and_loopback_only():
    post = FakePost(GOOD)
    browser = Browser()
    task = await start(post, browser)
    page = await browser.allow()
    grant = await task
    q = browser.query
    assert q["redirect_uri"].startswith("http://127.0.0.1:") and q["code_challenge_method"] == "S256"
    assert q["access_type"] == "offline" and q["scope"] == " ".join(SCOPES) and len(q["state"]) >= 32
    assert "200 OK" in page and REFRESH not in page
    (url, data), = post.calls
    assert url == g.TOKEN_URL and data["code"] == "the-code" and data["redirect_uri"] == q["redirect_uri"]
    assert g._challenge(data["code_verifier"]) == q["code_challenge"]
    assert grant.refresh_token.get_secret_value() == REFRESH and grant.scopes == SCOPES
    with pytest.raises(OSError):  # the listener is closed after one request
        await asyncio.open_connection("127.0.0.1", browser.port)


async def test_wrong_state_fails_without_calling_google():
    post = FakePost(GOOD)
    browser = Browser()
    task = await start(post, browser)
    await hit(browser.port, "/?code=x&state=forged")
    with pytest.raises(g.SignInFailed):
        await task
    assert post.calls == []


@pytest.mark.parametrize("query", ["/other?code=x&state=S", "/?error=access_denied&state=S"])
async def test_wrong_path_or_denied_fails(query):
    post = FakePost(GOOD)
    browser = Browser()
    task = await start(post, browser)
    await hit(browser.port, query.replace("S", browser.query["state"]))
    with pytest.raises(g.SignInFailed):
        await task
    assert post.calls == []


async def test_a_wrong_host_header_is_refused():
    post = FakePost(GOOD)
    browser = Browser()
    task = await start(post, browser)
    page = await hit(browser.port, "/?code=x&state=" + browser.query["state"], host="evil.example")
    with pytest.raises(g.SignInFailed):
        await task
    assert "400" in page and post.calls == []


async def test_times_out_when_nobody_clicks():
    task = await start(FakePost(GOOD), Browser(), timeout=0.2)
    with pytest.raises(g.SignInFailed):
        await task


async def test_an_idle_connection_does_not_use_up_the_one_request():
    browser = Browser()
    task = await start(FakePost(GOOD), browser)
    _, idle = await asyncio.open_connection("127.0.0.1", browser.port)  # a browser's speculative connection
    await browser.allow()
    idle.close()
    assert (await task).refresh_token.get_secret_value() == REFRESH


async def test_unopenable_browser_prints_the_url_and_still_waits(capsys):
    opened = asyncio.get_running_loop().create_future()
    browser = Browser(result=False)
    task = await start(FakePost(GOOD), browser, opened=opened)
    assert await asyncio.wait_for(opened, 5) is False
    await browser.allow()
    await task
    assert browser.url in capsys.readouterr().out


@pytest.mark.parametrize("reply,error", [
    ((200, {"access_token": ACCESS}), g.SignInFailed),  # no refresh token
    ((200, {"refresh_token": REFRESH, "scope": SCOPES[0]}), g.SignInFailed),  # one permission unticked
    ((400, {"error": "invalid_client"}), g.ClientRejected),
    ((503, {}), g.GoogleUnreachable),
    (g.GoogleUnreachable("x"), g.GoogleUnreachable),
])
async def test_code_exchange_failures(reply, error):
    browser = Browser()
    task = await start(FakePost(reply), browser)
    await browser.allow()
    with pytest.raises(error):
        await task


async def test_refresh_is_cached_until_a_minute_before_expiry():
    g._access_cache.clear()
    now = [1000.0]
    post = FakePost((200, {"access_token": ACCESS, "expires_in": 3600}))
    grant = g.Grant(SecretStr(REFRESH), SCOPES)
    first = await g.access_token(CLIENT, grant, post=post, clock=lambda: now[0])
    now[0] += 3000
    await g.access_token(CLIENT, grant, post=post, clock=lambda: now[0])
    assert len(post.calls) == 1 and first.get_secret_value() == ACCESS
    now[0] += 560  # inside the last minute
    await g.access_token(CLIENT, grant, post=post, clock=lambda: now[0])
    assert len(post.calls) == 2 and post.calls[0][1]["grant_type"] == "refresh_token"


@pytest.mark.parametrize("reply,error", [
    ((400, {"error": "invalid_grant"}), g.SignInExpired),
    (g.GoogleUnreachable("x"), g.GoogleUnreachable),
    ((401, {"error": "invalid_client"}), g.ClientRejected),
    ((200, {}), g.SignInFailed),
])
async def test_refresh_failures(reply, error):
    g._access_cache.clear()
    with pytest.raises(error):
        await g.access_token(CLIENT, g.Grant(SecretStr(REFRESH), SCOPES), post=FakePost(reply))


async def test_refresh_that_hangs_becomes_unreachable(monkeypatch):
    g._access_cache.clear()
    monkeypatch.setattr(g, "REFRESH_TIMEOUT", 0.05)

    async def hang(url, data):
        await asyncio.sleep(5)

    with pytest.raises(g.GoogleUnreachable):
        await g.access_token(CLIENT, g.Grant(SecretStr(REFRESH), SCOPES), post=hang)


async def test_revoke_true_only_when_google_confirms():
    token = SecretStr(REFRESH)
    assert await g.revoke(token, post=FakePost((200, {}))) is True
    assert await g.revoke(token, post=FakePost((400, {}))) is False
    assert await g.revoke(token, post=FakePost(g.GoogleUnreachable("x"))) is False


class FakeKeyring:
    def __init__(self):
        self.data = {}
        self.fail = None

    def get_password(self, service, account):
        if self.fail:
            raise self.fail
        return self.data.get((service, account))

    def set_password(self, service, account, value):
        if self.fail:
            raise self.fail
        self.data[(service, account)] = value

    def delete_password(self, service, account):
        if self.fail:
            raise self.fail
        if (service, account) not in self.data:
            raise type("PasswordDeleteError", (Exception,), {})("gone")
        del self.data[(service, account)]


def test_keyring_store_round_trip_and_delete():
    kr = FakeKeyring()
    store = g.KeyringTokenStore(kr)
    assert store.load("youtube") is None
    store.save("youtube", g.Grant(SecretStr(REFRESH), SCOPES))
    (service, account), raw = next(iter(kr.data.items()))
    assert (service, account) == ("ARVEX/oauth/youtube", "grant") and json.loads(raw)["scopes"] == list(SCOPES)
    loaded = store.load("youtube")
    assert loaded.refresh_token.get_secret_value() == REFRESH and loaded.scopes == SCOPES
    store.delete("youtube")
    store.delete("youtube")  # already gone is fine
    assert store.load("youtube") is None


def test_keyring_failure_names_only_the_type():
    kr = FakeKeyring()
    kr.fail = RuntimeError("broke on " + REFRESH)
    store = g.KeyringTokenStore(kr)
    for call in (lambda: store.load("youtube"), lambda: store.save("youtube", g.Grant(SecretStr(REFRESH), SCOPES)),
                 lambda: store.delete("youtube")):
        with pytest.raises(g.StoreError) as info:
            call()
        assert REFRESH not in str(info.value) and "RuntimeError" in str(info.value)


def test_unreadable_stored_value_counts_as_not_signed_in():
    kr = FakeKeyring()
    kr.data[("ARVEX/oauth/youtube", "grant")] = "not json"
    assert g.KeyringTokenStore(kr).load("youtube") is None


def test_secrets_never_show_in_reprs():
    assert REFRESH not in repr(g.Grant(SecretStr(REFRESH), SCOPES)) and "client-SECRET" not in repr(CLIENT)


async def test_logs_never_contain_the_tokens(caplog):
    caplog.set_level(logging.DEBUG)
    g._access_cache.clear()
    await g.access_token(CLIENT, g.Grant(SecretStr(REFRESH), SCOPES), post=FakePost((200, {"access_token": ACCESS})))
    assert ACCESS not in caplog.text and REFRESH not in caplog.text
