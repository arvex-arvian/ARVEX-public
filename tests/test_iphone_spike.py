"""The iPhone spike server: starts on a free loopback port, no phone, mic or API key."""

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_PATH = Path(__file__).parent.parent / "prototypes" / "iphone" / "server.py"
_spec = importlib.util.spec_from_file_location("iphone_spike_server", _PATH)
spike = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spike)


@pytest.fixture
def base_url():
    server = spike.make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    assert server.server_address[0] == "127.0.0.1"
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_ping_returns_the_fixed_json(base_url):
    with urllib.request.urlopen(base_url + "/api/ping", timeout=5) as resp:
        assert resp.headers["Content-Type"] == "application/json"
        assert json.load(resp) == {"say": "hello"}


def test_page_and_manifest_are_served(base_url):
    with urllib.request.urlopen(base_url + "/", timeout=5) as resp:
        assert b"ARVEX iPhone spike" in resp.read()
    with urllib.request.urlopen(base_url + "/manifest.json?x=1", timeout=5) as resp:
        assert json.load(resp)["display"] == "standalone"


@pytest.mark.parametrize("path", ["/server.py", "/../server.py", "/FINDINGS.md", "/nope"])
def test_nothing_else_is_served(base_url, path):
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(base_url + path, timeout=5)
    assert err.value.code == 404


def test_server_binds_loopback_only():
    assert spike.HOST == "127.0.0.1"
