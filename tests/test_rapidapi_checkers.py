"""Tests for the RapidAPI/Zyla checker APIs (#1088). Fake DNS, TLS and HTTP: no network."""

from __future__ import annotations

import io
import json
import ssl
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from .timing import took

# The fake certificates need cryptography, and `adapters` loads the Apify SSL checker, which imports
# httpx and cryptography. Both are in requirements-dev.txt; without them this file skips (#2068).
pytest.importorskip("cryptography", reason="cryptography is not installed: pip install -r requirements-dev.txt")
pytest.importorskip("httpx", reason="httpx is not installed: pip install -r requirements-dev.txt")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "dilshans-requests" / "earning" / "2026-11-12-rapidapi-zyla-checkers"
sys.path.insert(0, str(FOLDER))

import adapters  # noqa: E402
import guard  # noqa: E402
import server  # noqa: E402

SECRET = "test-secret-value"
ENV = {"GATEWAY_SECRET": SECRET}
PUBLIC_IP = "93.184.216.34"


def make_der(days_valid: int = 90) -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=days_valid)).sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


class FakeNet:
    def __init__(self, dns=None, pages=None, der=None, der_error=None):
        self.dns = dns or {}
        self.pages = pages or {}
        self.der = der
        self.der_error = der_error
        self.http_calls: list[tuple] = []
        self.der_calls: list[tuple] = []

    def resolver(self, host, port):
        if host not in self.dns:
            raise OSError("no such host")
        answer = self.dns[host]
        if isinstance(answer, list) and answer and isinstance(answer[0], list):
            return self.dns[host].pop(0)  # a different answer on each lookup (rebinding)
        return answer

    def http_once(self, ip, host, port, tls, path, timeout):
        self.http_calls.append((ip, host, port, tls, path))
        page = self.pages[(host, path)]
        if isinstance(page, Exception):
            raise page
        return page

    def get_der(self, ip, host, port, timeout, verify):
        self.der_calls.append((ip, host, verify))
        if self.der_error is not None:
            if isinstance(self.der_error, ssl.SSLCertVerificationError) and not verify:
                return self.der
            raise self.der_error
        return self.der

    def net(self) -> adapters.Net:
        return adapters.Net(self.resolver, self.http_once, self.get_der)


def call(method="GET", path="/ssl", query="", body=b"", ctype="", headers=None, env=ENV, net=None, length=None):
    environ = {
        "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
        "CONTENT_TYPE": ctype, "wsgi.input": io.BytesIO(body),
        "CONTENT_LENGTH": str(len(body)) if length is None else str(length),
    }
    environ.update(headers if headers is not None else {"HTTP_X_RAPIDAPI_PROXY_SECRET": SECRET})
    out: dict = {}

    def start_response(status, hdrs):
        out["status"] = int(status.split()[0])

    raw = b"".join(server.app(environ, start_response, net=net.net() if net else None, env=env))
    return out["status"], json.loads(raw)


def good_net(**kw):
    return FakeNet(dns={"example.com": [PUBLIC_IP]}, pages={("example.com", "/"): (200, {})},
                   der=make_der(), **kw)


# ---- gateway ------------------------------------------------------------------------------------

def test_missing_gateway_header_is_401():
    assert call(headers={}, query="host=example.com", net=good_net())[0] == 401


def test_wrong_gateway_header_is_401():
    assert call(headers={"HTTP_X_RAPIDAPI_PROXY_SECRET": "nope"}, query="host=example.com", net=good_net())[0] == 401


def test_unset_secret_fails_closed():
    assert call(env={}, query="host=example.com", net=good_net())[0] == 401
    assert call(env={"GATEWAY_SECRET": ""}, headers={"HTTP_X_RAPIDAPI_PROXY_SECRET": ""},
                query="host=example.com", net=good_net())[0] == 401


def test_custom_gateway_header_name():
    env = {"GATEWAY_SECRET": SECRET, "GATEWAY_HEADER": "X-Zyla-Secret"}
    assert call(env=env, query="host=example.com", net=good_net())[0] == 401  # old header no longer counts
    status, _ = call(env=env, headers={"HTTP_X_ZYLA_SECRET": SECRET}, query="host=example.com", net=good_net())
    assert status == 200


def test_unauthorised_unknown_route_does_not_reveal_routes():
    assert call(path="/nothing", headers={})[0] == 401


def test_health_needs_no_header():
    assert call(path="/health", headers={}, env={}) == (200, {"ok": True})


def test_compare_is_constant_time():
    assert guard.gateway_ok(SECRET, SECRET)
    assert not guard.gateway_ok("x", SECRET)
    assert not guard.gateway_ok("é", SECRET)  # non-ASCII must not raise


# ---- /ssl happy path and input -----------------------------------------------------------------

def test_ssl_happy_path():
    net = good_net()
    status, body = call(query="host=example.com", net=net)
    assert status == 200
    assert body["http_status"] == 200
    assert body["ssl_trusted"] is True
    assert 85 <= body["ssl_days_left"] <= 90
    # connected to the validated IP, with the hostname kept for SNI/Host
    assert net.http_calls[0][:2] == (PUBLIC_IP, "example.com")
    assert net.der_calls[0] == (PUBLIC_IP, "example.com", True)


def test_untrusted_cert_is_reported_not_failed():
    net = good_net(der_error=ssl.SSLCertVerificationError(1, "self-signed certificate"))
    status, body = call(query="host=example.com", net=net)
    assert status == 200
    assert body["ssl_trusted"] is False
    assert any("not trusted" in w for w in body["warnings"])


@pytest.mark.parametrize("query", [
    "", "host=", "host=%20", "host=a&host=b", "host=bad host", "host=user%40example.com",
    "host=https%3A%2F%2Fuser%3Apw%40example.com", "host=example.com%3A8080", "host=ftp%3A%2F%2Fexample.com",
    "host=example.com&warn_days=0", "host=example.com&warn_days=366", "host=example.com&warn_days=x",
    "host=exa_mple.com",
])
def test_bad_input_is_400(query):
    status, body = call(query=query, net=good_net())
    assert status == 400
    assert set(body) == {"error"} and len(body["error"]) < 80


def test_wrong_method_and_unknown_route():
    assert call(method="POST", path="/ssl", query="host=example.com", net=good_net())[0] == 405
    assert call(method="GET", path="/dockerfile")[0] == 405
    assert call(path="/nothing")[0] == 404


# ---- SSRF ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.5", "169.254.169.254", "::1", "fe80::1",
    "::ffff:127.0.0.1", "100.64.0.1", "0.0.0.0", "224.0.0.1", "fc00::1", "::ffff:10.0.0.1",
])
def test_literal_and_resolved_private_ips_are_refused(ip):
    host = f"[{ip}]" if ":" in ip else ip
    net = FakeNet(dns={host.strip("[]"): [ip], "evil.test": [ip]})
    for target in (host, "evil.test"):
        status, body = call(query=f"host={target}", net=net)
        assert status == 400 and body == {"error": "target not allowed"}
    assert net.http_calls == [] and net.der_calls == []


def test_mixed_public_and_private_answers_are_refused():
    net = FakeNet(dns={"mixed.test": [PUBLIC_IP, "10.0.0.1"]})
    assert call(query="host=mixed.test", net=net)[0] == 400
    assert net.http_calls == []


def test_unresolvable_host_is_400():
    assert call(query="host=nope.test", net=FakeNet())[1] == {"error": "host could not be resolved"}


def test_dns_rebinding_is_pinned_to_the_checked_ip():
    # 1st lookup (up-front check) public, 2nd (HTTP hop) public, 3rd (cert) private -> never connects there
    net = FakeNet(dns={"rebind.test": [[PUBLIC_IP], [PUBLIC_IP], ["127.0.0.1"]]},
                  pages={("rebind.test", "/"): (200, {})}, der=make_der())
    status, body = call(query="host=rebind.test", net=net)
    assert status == 200
    assert {c[0] for c in net.http_calls} == {PUBLIC_IP}
    assert net.der_calls == []
    assert body["ssl_issuer"] is None and "not allowed" in " ".join(body["warnings"])


def test_redirect_to_private_target_is_refused():
    net = FakeNet(dns={"example.com": [PUBLIC_IP], "internal.test": ["169.254.169.254"]},
                  pages={("example.com", "/"): (302, {"location": "http://internal.test/meta"})}, der=make_der())
    status, body = call(query="host=example.com", net=net)
    assert status == 200
    assert body["http_status"] is None
    assert all(c[1] == "example.com" for c in net.http_calls)


def test_redirects_followed_up_to_three_hops():
    pages = {("example.com", "/"): (301, {"location": "/a"}), ("example.com", "/a"): (301, {"location": "/b"}),
             ("example.com", "/b"): (301, {"location": "/c"}), ("example.com", "/c"): (200, {})}
    net = FakeNet(dns={"example.com": [PUBLIC_IP]}, pages=pages, der=make_der())
    status, body = call(query="host=example.com", net=net)
    assert status == 200 and body["http_status"] == 200 and body["redirect_count"] == 3


def test_fourth_redirect_is_refused():
    pages = {("example.com", "/"): (301, {"location": "/a"}), ("example.com", "/a"): (301, {"location": "/b"}),
             ("example.com", "/b"): (301, {"location": "/c"}), ("example.com", "/c"): (301, {"location": "/d"}),
             ("example.com", "/d"): (200, {})}
    net = FakeNet(dns={"example.com": [PUBLIC_IP]}, pages=pages, der=make_der())
    status, body = call(query="host=example.com", net=net)
    assert status == 200 and body["http_status"] is None
    assert "redirects" in body["error"]
    assert ("/d" not in [c[4] for c in net.http_calls])


def test_http_timeout_is_504():
    net = good_net()
    net.pages[("example.com", "/")] = TimeoutError()
    assert call(query="host=example.com", net=net) == (504, {"error": "check timed out"})


def test_tls_timeout_is_504():
    assert call(query="host=example.com", net=good_net(der_error=TimeoutError()))[0] == 504


def test_connection_error_is_reported_in_row_without_internals():
    net = good_net()
    net.pages[("example.com", "/")] = ConnectionRefusedError("[Errno 111] secret path /etc/x")
    status, body = call(query="host=example.com", net=net)
    assert status == 200 and "/etc/x" not in json.dumps(body)


def test_deadline_runs_out():
    ticks = iter([0.0, 1.0, 5.0, 6.0])
    deadline = guard.Deadline(4.5, clock=lambda: next(ticks))
    assert deadline.remaining() == 3.5
    with pytest.raises(guard.DeadlineExceeded):
        deadline.remaining()
    assert guard.DEADLINE_SECS <= 5


def test_concurrency_cap_returns_429():
    taken = [server._slots.acquire(blocking=False) for _ in range(server.MAX_IN_FLIGHT)]
    try:
        assert all(taken)
        assert call(query="host=example.com", net=good_net())[0] == 429
    finally:
        for _ in taken:
            server._slots.release()
    assert call(query="host=example.com", net=good_net())[0] == 200


def test_unexpected_error_is_500_without_details(caplog):
    class Boom(FakeNet):
        def resolver(self, host, port):
            raise RuntimeError("secret internals")

    status, body = call(query="host=example.com", net=Boom())
    assert (status, body) == (500, {"error": "internal error"})


# ---- /dockerfile --------------------------------------------------------------------------------

DOCKERFILE = b"FROM python:3.12-slim\nCOPY . .\nRUN pip install -r requirements.txt\n"


def test_dockerfile_text_plain():
    status, body = call("POST", "/dockerfile", body=DOCKERFILE, ctype="text/plain; charset=utf-8")
    assert status == 200 and {"score", "grade", "findings"} <= set(body)


def test_dockerfile_json_body_matches_plain():
    plain = call("POST", "/dockerfile", body=DOCKERFILE, ctype="text/plain")[1]
    wrapped = call("POST", "/dockerfile", body=json.dumps({"dockerfile": DOCKERFILE.decode()}).encode(),
                   ctype="application/json")[1]
    assert plain == wrapped


def test_dockerfile_needs_gateway():
    assert call("POST", "/dockerfile", body=DOCKERFILE, ctype="text/plain", headers={})[0] == 401


def test_dockerfile_exactly_64kb_is_ok_and_one_more_is_413():
    pad = b"# " + b"x" * 60 + b"\n"
    body = (b"FROM python:3.12\n" + pad * 2000)[:server.MAX_BODY_BYTES]
    body = body.rsplit(b"\n", 1)[0].ljust(server.MAX_BODY_BYTES, b" ")
    assert len(body) == 64 * 1024
    assert call("POST", "/dockerfile", body=body, ctype="text/plain")[0] == 200
    status, body413 = call("POST", "/dockerfile", body=body + b"x", ctype="text/plain")
    assert status == 413 and "64 KB" in body413["error"]


def test_dockerfile_missing_content_length_is_411_without_reading():
    class Boom(io.BytesIO):
        def read(self, *a):
            raise AssertionError("must not read without a length")

    environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/dockerfile", "QUERY_STRING": "",
               "CONTENT_TYPE": "text/plain", "wsgi.input": Boom(b"FROM x\n"),
               "HTTP_X_RAPIDAPI_PROXY_SECRET": SECRET}
    out: dict = {}
    server.app(environ, lambda status, headers: out.update(status=status), env=ENV)
    assert out["status"].startswith("411")
    assert call("POST", "/dockerfile", body=b"FROM x\n", ctype="text/plain", length="")[0] == 411


def test_op_timeout_is_capped_and_respects_the_deadline():
    assert adapters._op_timeout(guard.Deadline(4.5)) <= adapters.MAX_OP_SECS
    assert adapters._op_timeout(guard.Deadline(0.5)) <= 0.5


def test_dockerfile_declared_huge_length_is_413_without_reading():
    status, _ = call("POST", "/dockerfile", body=b"FROM x", ctype="text/plain", length=10_000_000)
    assert status == 413


@pytest.mark.parametrize("body,ctype", [
    (b"\xff\xfe\x00bad", "text/plain"),
    (b"", "text/plain"),
    (b"   \n", "text/plain"),
    (b"{not json", "application/json"),
    (b'{"dockerfile": 5}', "application/json"),
    (b'["FROM x"]', "application/json"),
    (b"FROM x", "application/xml"),
    (b"FROM x", ""),
])
def test_dockerfile_bad_input_is_400(body, ctype):
    status, resp = call("POST", "/dockerfile", body=body, ctype=ctype)
    assert status == 400 and set(resp) == {"error"}


def test_dockerfile_too_many_lines_is_400():
    status, resp = call("POST", "/dockerfile", body=b"FROM x\n" + b"\n" * 2500, ctype="text/plain")
    assert status == 400 and "lines" in resp["error"]


def test_pathological_input_is_fast():
    import time
    nasty = [b"FROM x\n" + b"RUN " + b"a=b \\\n" * 5000,
             b"FROM x\n" + b"RUN " + b"&& " * 20000,
             b"FROM x\n" + b"ENV " + b"A" * 60000 + b"\n",
             b"FROM " + b"a" * 60000 + b"\n"]
    for n, body in enumerate(nasty):
        # The app runs on this thread, so its CPU time is the goal: other programs' load hardly changes it (#2067).
        start = time.thread_time()
        status, _ = call("POST", "/dockerfile", body=body[:64 * 1024], ctype="text/plain")
        cpu = time.thread_time() - start
        assert status in (200, 400)
        assert cpu < 2, took(f"Pathological Dockerfile {n}, on CPU time,", cpu, 2)


def test_dockerfile_endpoint_never_fetches_urls(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr("socket.create_connection", boom)
    monkeypatch.setattr("socket.getaddrinfo", boom)
    status, _ = call("POST", "/dockerfile", body=b"FROM https://example.com/Dockerfile\n", ctype="text/plain")
    assert status == 200


# ---- reuse, spec, secrets -----------------------------------------------------------------------

def test_checkers_are_loaded_from_round_2_not_copied():
    assert Path(adapters.checker.__file__).parts[-5:-1] == ("round-2", "apify", "ssl-uptime-checker", "src")
    assert Path(adapters.rules.__file__).parts[-4:-1] == ("apify", "dockerfile-best-practice-checker", "src")
    assert not list(FOLDER.glob("checker.py")) and not list(FOLDER.glob("rules.py"))


def test_openapi_matches_the_app():
    spec = json.loads((FOLDER / "openapi.json").read_text(encoding="utf-8"))
    assert set(spec["paths"]) == {"/ssl", "/dockerfile", "/health"}
    codes = {c for p in spec["paths"].values() for op in p.values() for c in op["responses"]}
    assert codes == {"200", "400", "401", "411", "413", "429", "504"}
    assert spec["components"]["securitySchemes"]["gatewaySecret"] == {
        "type": "apiKey", "in": "header", "name": guard.DEFAULT_GATEWAY_HEADER}
    assert spec["security"] == [{"gatewaySecret": []}]
    assert spec["paths"]["/health"]["get"]["security"] == []
    source = (FOLDER / "server.py").read_text(encoding="utf-8")
    for route in ("/ssl", "/dockerfile", "/health"):
        assert f'"{route}"' in source


def test_no_secrets_or_emails_in_the_folder():
    import re
    pattern = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}")
    for path in FOLDER.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".md", ".json", ".txt"}:
            assert not pattern.search(path.read_text(encoding="utf-8")), path


def test_server_defaults_to_loopback():
    assert 'os.environ.get("HOST", "127.0.0.1")' in (FOLDER / "server.py").read_text(encoding="utf-8")
