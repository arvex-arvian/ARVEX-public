"""PRIVATE's bug watch feed (#1905): host tagging, the privacy allowlist, the tailnet-only push, the ingest checks."""

import json

import pytest

from scripts import bug_watch_feed as feed
from scripts import bug_watch_privacy as privacy
from scripts import bug_watch_push as push
from scripts import hq_feed_ingest as ingest

NOW = 1_800_000_000.0
SECRET_WORDS = ("open the safe", "my password is hunter2", "Sorry I could not find that")

DIRTY = {
    "host": "dilshan",
    "beat": NOW,
    "health": {"running": True, "cpu": 12.5, "ram_free_gb": 6.0, "ram_total_gb": 16, "note": SECRET_WORDS[0]},
    "metrics": {"count": {"wakes": 2, "spoken": 5, "last_heard": SECRET_WORDS[1]}, "transcript": [SECRET_WORDS[1]]},
    "spend": {"today": 1.0},
    "transcript": SECRET_WORDS[0],
    "events": [
        {"at": NOW - 5, "kind": "ERROR",
         "line": "2026-11-21 10:00:01,000 ERROR arvex.assistant: Bad arguments for tool: open the safe", "said": "x"},
        {"at": NOW - 4, "kind": "ERROR",
         "line": "2026-11-21 10:00:02,000 ERROR arvex.brain: Reply failed: " + SECRET_WORDS[2]},
        {"at": NOW - 3, "kind": "CRASH",
         "line": "ARVEX crashed (run started 21 Nov 09:00): Fatal Python error: Aborted"},
        {"at": NOW - 2, "kind": "NO REPLY", "line": "NO REPLY 15s after: Heard check: corrected " + SECRET_WORDS[1]},
        {"at": NOW - 1, "kind": "SLOW", "line": "SLOW: text 4.0 s, voice 9.0 s"},
        {"at": NOW, "kind": "SPOKEN", "line": SECRET_WORDS[0]},
        {"at": "bad", "kind": "ERROR", "line": "x"},
    ],
}


def test_clean_feed_carries_no_spoken_or_reply_text():
    out = privacy.clean_feed(DIRTY, "private")
    text = json.dumps(out)
    for secret in SECRET_WORDS + ("hunter2", "transcript", "said", "spend"):
        assert secret not in text
    assert out["host"] == "private" and out["beat"] == NOW
    assert out["health"] == {"running": True, "cpu": 12.5, "ram_free_gb": 6.0, "ram_total_gb": 16}
    assert out["metrics"] == {"count": {"wakes": 2, "spoken": 5}}
    kinds = [e["kind"] for e in out["events"]]
    assert kinds == ["ERROR", "ERROR", "CRASH", "NO REPLY", "SLOW"]  # unknown kind and bad time are dropped


def test_clean_events_keep_the_level_logger_and_the_codes_own_words():
    first = privacy.clean_feed(DIRTY, "private")["events"][0]
    assert first["line"] == "2026-11-21 10:00:01,000 ERROR arvex.assistant: Bad arguments for tool"
    assert privacy.clean_feed(DIRTY, "private")["events"][2]["line"] == (
        "ARVEX crashed (run started 21 Nov 09:00): Fatal Python error")


def test_clean_feed_survives_garbage():
    assert privacy.clean_feed("nope", "private")["events"] == []
    assert privacy.clean_feed({"events": "x", "health": 3, "metrics": []}, "private")["health"] == {"running": False}


def test_the_feed_is_tagged_with_its_host(tmp_path):
    f = feed.build(tmp_path, tmp_path / "events.json", NOW, psutil_module=None, sample=0, host="private")
    assert f["host"] == "private"


def test_host_comes_from_the_environment_or_the_office_folder(monkeypatch):
    monkeypatch.setenv("ARVEX_WATCH_HOST", "private")
    assert feed.default_host() == "private"
    monkeypatch.setenv("ARVEX_WATCH_HOST", "bogus")  # not a known laptop: fall back to the folder check
    monkeypatch.setattr(feed, "DEFAULT_OUT", feed.Path("/definitely/missing/events.json"))
    assert feed.default_host() == "private"
    monkeypatch.setattr(feed, "DEFAULT_OUT", feed.Path(__file__))  # its folder exists
    assert feed.default_host() == "dilshan"


# ---- the push ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://dilshan.example-tailnet.ts.net/hq/api/feed/private", "https://100.101.102.103:8443/x"])
def test_tailnet_addresses_are_allowed(url):
    assert push.tailnet_url(url)


@pytest.mark.parametrize("url", [
    "http://dilshan.example-tailnet.ts.net/x", "https://192.168.1.5/x", "https://example.com/x", "https://10.0.0.2/x",
    "https://100.128.0.1/x", "https://evil.ts.net.example.com/x", "https://user:pw@a.ts.net/x", "", "ftp://a.ts.net"])
def test_lan_internet_and_plain_http_are_refused(url):
    assert not push.tailnet_url(url)


class Resp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def pusher(opener, logs):
    return push.Pusher("https://dilshan.example-tailnet.ts.net/hq/api/feed/private", opener=opener, log=logs.append)


def test_a_push_sends_only_the_cleaned_feed():
    sent = []

    def opener(req, timeout):
        sent.append((req.data, timeout, req.get_header("Content-type")))
        return Resp()

    assert pusher(opener, []).push(DIRTY)
    body, timeout, ctype = sent[0]
    assert timeout == 5.0 and ctype == "application/json"
    assert json.loads(body)["host"] == "private" and not any(s.encode() in body for s in SECRET_WORDS)


def test_a_failed_push_never_raises_and_says_so_once_per_outage():
    logs = []

    def down(req, timeout):
        raise TimeoutError

    p = pusher(down, logs)
    assert not p.push(DIRTY) and not p.push(DIRTY)
    assert len(logs) == 1 and "TimeoutError" in logs[0] and "stays local" in logs[0]
    p._open = lambda req, timeout: Resp()
    assert p.push(DIRTY) and "reachable again" in logs[-1]


def test_a_refusing_server_counts_as_not_sent():
    logs = []
    assert not pusher(lambda req, timeout: Resp(403), logs).push(DIRTY) and "refused" in logs[0]


def test_nothing_is_sent_to_a_non_tailnet_url():
    def opener(req, timeout):
        raise AssertionError("must not connect")

    logs = []
    assert not push.Pusher("https://example.com/x", opener=opener, log=logs.append).push(DIRTY) and logs


def test_a_round_writes_the_local_file_even_when_the_push_fails(tmp_path):
    def down(req, timeout):
        raise OSError

    p = pusher(down, [])
    out = tmp_path / "events.json"
    f = feed.run_once(tmp_path, out, None, sample=0, host="private", pusher=p)
    assert json.loads(out.read_text())["host"] == "private" and f["host"] == "private" and p.down


# ---- the ingest -------------------------------------------------------------------------------------------------

HEADERS = {"Tailscale-User-Login": "dilshan@example.com", "Host": "dilshan.example-tailnet.ts.net",
           "Content-Type": "application/json"}


def post(tmp_path, body=None, headers=None, login="dilshan@example.com", path=ingest.PATH):
    raw = body if isinstance(body, bytes) else json.dumps(body if body is not None else privacy.clean_feed(
        DIRTY, "private")).encode()
    out = tmp_path / "events-private.json"
    status, reply = ingest.ingest(path, HEADERS if headers is None else headers, raw, out=out, now=NOW + 7,
                                  login=login)
    return status, json.loads(reply), out


def test_ingest_writes_one_clean_file_stamped_with_the_servers_time(tmp_path):
    status, reply, out = post(tmp_path, {**DIRTY, "host": "private", "beat": 5})
    assert status == 200 and reply == {"ok": True}
    data = json.loads(out.read_text())
    assert data["beat"] == NOW + 7 and data["host"] == "private"
    assert not any(s in out.read_text() for s in SECRET_WORDS)  # filtered again on arrival


@pytest.mark.parametrize("headers", [
    {k: v for k, v in HEADERS.items() if k != "Tailscale-User-Login"},  # not through tailscale serve
    {**HEADERS, "Tailscale-User-Login": "someone@else.com"},
    {**HEADERS, "Host": "evil.example.com"},
])
def test_ingest_rejects_other_senders_and_writes_nothing(tmp_path, headers):
    status, _, out = post(tmp_path, headers=headers)
    assert status == 403 and not out.exists()


def test_ingest_is_closed_when_no_login_is_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("OFFICE_TAILSCALE_LOGIN", raising=False)
    status, _, out = post(tmp_path, login=None)
    assert status == 403 and not out.exists()


@pytest.mark.parametrize("body,headers,want", [
    (b"x" * (ingest.MAX_BYTES + 1), None, 413),
    (b"{not json", None, 400),
    (b"\xff\xfe", None, 400),
    ([1, 2], None, 400),
    ({"host": "dilshan", "events": []}, None, 400),  # only PRIVATE may be written here
    ({"host": "private", "events": "x"}, None, 400),
    (None, {**HEADERS, "Content-Type": "text/plain"}, 400),
])
def test_ingest_rejects_oversize_malformed_and_wrong_shape(tmp_path, body, headers, want):
    status, _, out = post(tmp_path, body=body, headers=headers)
    assert status == want and not out.exists()


def test_deeply_nested_json_is_a_400_not_a_crash(tmp_path):
    status, _, out = post(tmp_path, body=b"[" * 200_000)
    assert status == 400 and not out.exists()


def test_a_message_head_with_any_unknown_word_sends_only_the_logger_and_level():
    line = "2026-11-21 10:00:01,000 ERROR arvex.brain: Could not answer play some jazz"
    got = privacy.clean_events([{"at": NOW, "kind": "ERROR", "line": line}])[0]["line"]
    assert got == "2026-11-21 10:00:01,000 ERROR arvex.brain" and "jazz" not in got


def test_ingest_only_answers_its_own_path(tmp_path):
    status, _, out = post(tmp_path, path="/hq/api/feed/dilshan")
    assert status == 404 and not out.exists()
