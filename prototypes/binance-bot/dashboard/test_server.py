import http.client
import json
import threading
from http.server import ThreadingHTTPServer

import analyst
import pytest
import server


@pytest.fixture
def port():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def get(port, path, host, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.putrequest("GET", path, skip_host=True)
    c.putheader("Host", host)
    for k, v in headers.items():
        c.putheader(k.replace("_", "-"), v)
    c.endheaders()
    r = c.getresponse()
    return r.status, r.read()


@pytest.mark.parametrize("host", ["127.0.0.1:8790", "localhost:8790"])
def test_ask_allows_local_host(port, monkeypatch, host):
    monkeypatch.setattr(analyst, "ask", lambda q: {"text": "ok " + q})
    status, body = get(port, "/api/ask?q=hi", host)
    assert status == 200 and json.loads(body) == {"text": "ok hi"}


@pytest.mark.parametrize("host", ["evil.example:8790", "evil.example", "127.0.0.1:9999", "127.0.0.1"])
@pytest.mark.parametrize("path", ["/api/ask?q=hi", "/api/data", "/"])
def test_foreign_host_is_rejected(port, monkeypatch, host, path):
    monkeypatch.setattr(analyst, "ask", lambda q: pytest.fail("ask must not run"))
    monkeypatch.setattr(server, "payload", lambda: pytest.fail("payload must not run"))
    assert get(port, path, host)[0] == 403


@pytest.mark.parametrize("exc", [json.JSONDecodeError("bad", "x", 0), KeyError("price"), IndexError("empty")])
def test_ask_survives_bad_binance_reply(port, monkeypatch, exc):
    def boom(q):
        raise exc
    monkeypatch.setattr(analyst, "ask", boom)
    status, body = get(port, "/api/ask?q=hi", "localhost:8790")
    assert status == 200 and "could not read" in json.loads(body)["text"]


@pytest.mark.parametrize("path", ["/api/ask?q=hi", "/api/data", "/"])
@pytest.mark.parametrize("hdr", [{"Origin": "https://evil.example"}, {"Origin": "null"},
                                 {"Origin": "http://127.0.0.1:9999"}, {"Sec_Fetch_Site": "cross-site"},
                                 {"Sec_Fetch_Site": "same-site"}])
def test_foreign_origin_or_cross_site_is_rejected(port, monkeypatch, path, hdr):
    monkeypatch.setattr(analyst, "ask", lambda q: pytest.fail("ask must not run"))
    monkeypatch.setattr(server, "payload", lambda: pytest.fail("payload must not run"))
    assert get(port, path, "127.0.0.1:8790", **hdr)[0] == 403


@pytest.mark.parametrize("hdr", [{"Origin": "http://localhost:8790"}, {"Sec_Fetch_Site": "same-origin"},
                                 {"Sec_Fetch_Site": "none"}])
def test_same_origin_requests_still_work(port, monkeypatch, hdr):
    monkeypatch.setattr(analyst, "ask", lambda q: {"text": "ok"})
    assert get(port, "/api/ask?q=hi", "127.0.0.1:8790", **hdr)[0] == 200
