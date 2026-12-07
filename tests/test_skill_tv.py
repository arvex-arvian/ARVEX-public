"""The Hisense TV by Wake-on-LAN, DIAL and UPnP (#86), with a fake adapter and a fake network. No TV needed."""

import json
import time
from ipaddress import IPv4Address
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.skills import SkillContext, discover, find_skill, load_skills, tv
from arvex.skills.tv import (
    COULDNT_OPEN,
    DIAL_ST,
    LEFT_ALONE,
    NO_ANSWER,
    NO_APP,
    NO_VOLUME,
    NOT_SET,
    ODD_ANSWER,
    ONLY_APPS,
    PAUSED,
    SWITCHED_OFF,
    USE_REMOTE,
    WAKING,
    LanTvAdapter,
    NotConfiguredAdapter,
    TvSkill,
    TvUnavailable,
    lan_host,
    magic_packet,
    make_adapter,
    parse_mac,
    tv_command,
)
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

HOST = "192.168.1.50"
MAC = "A0:B1:C2:D3:E4:F5"


class FakeTv:
    def __init__(self, level=20, muted=False, on=True, apps=("YouTube", "Netflix")):
        self.level, self.muted, self.on, self.apps = level, muted, on, apps
        self.calls = []

    def wake(self):
        self.calls.append(("wake",))

    def is_on(self):
        return self.on

    def launch(self, app):
        self.calls.append(("launch", app))
        if app not in self.apps:
            raise TvUnavailable(NO_APP)

    def volume(self):
        return self.level, self.muted

    def set_volume(self, percent):
        self.calls.append(("set_volume", percent))
        self.level = percent

    def set_mute(self, muted):
        self.calls.append(("set_mute", muted))
        self.muted = muted


def tools_of(adapter):
    skill = TvSkill(adapter)
    skill.setup(SkillContext())
    return skill, {t.name: t for t in skill.tools()}


async def call(tools, name, **args):
    return await tools[name].run(args, ToolContext())


def test_found_with_the_other_skills_and_all_tools_are_safe():
    assert TvSkill in discover()
    _, tools = tools_of(FakeTv())
    assert set(tools) == {"tv_power", "tv_app", "tv_volume"}
    assert all(t.tier is Tier.SAFE and t.untrusted is False for t in tools.values())


# --- settings and the private-address guard --------------------------------------------------

@pytest.mark.parametrize("host", ["10.0.0.7", "172.16.0.1", "172.31.255.254", "192.168.1.50"])
def test_lan_addresses_are_allowed(host):
    assert lan_host(host) == IPv4Address(host)


@pytest.mark.parametrize("host", ["8.8.8.8", "127.0.0.1", "169.254.1.1", "100.64.0.1", "172.32.0.1", "0.0.0.0",
                                  "255.255.255.255", "tv.local", "my-tv", "192.168.1.50:80", "::1", "fd00::1", "",
                                  "192.168.001.050"])
def test_anything_else_is_refused(host):
    assert lan_host(host) is None


@pytest.mark.parametrize("mac", ["A0:B1:C2:D3:E4:F5", "a0-b1-c2-d3-e4-f5", "A0B1C2D3E4F5"])
def test_mac_forms(mac):
    assert parse_mac(mac) == bytes.fromhex("A0B1C2D3E4F5")


@pytest.mark.parametrize("mac", ["A0:B1:C2:D3:E4", "A0:B1:C2:D3:E4:G5", "A0:B1:C2:D3:E4:F5:00", "nonsense"])
def test_bad_macs_are_refused(mac):
    assert parse_mac(mac) is None


def test_wol_packet_format():
    mac = bytes.fromhex("A0B1C2D3E4F5")
    packet = magic_packet(mac)
    assert len(packet) == 102
    assert packet[:6] == b"\xff" * 6
    assert all(packet[6 + 6 * i:12 + 6 * i] == mac for i in range(16))
    with pytest.raises(ValueError):
        magic_packet(b"\x00" * 5)


def test_make_adapter_refuses_unset_and_public_hosts():
    assert isinstance(make_adapter("", MAC), NotConfiguredAdapter)
    assert isinstance(make_adapter("8.8.8.8", MAC), NotConfiguredAdapter)
    assert isinstance(make_adapter("tv.example.com", MAC), NotConfiguredAdapter)
    real = make_adapter(HOST, MAC)
    assert isinstance(real, LanTvAdapter) and real.host == IPv4Address(HOST) and real.mac == parse_mac(MAC)
    assert make_adapter(HOST, "").mac is None


class NoSocket:
    def __init__(self, *args, **kwargs):
        raise AssertionError("nothing may be sent")


@pytest.mark.parametrize("host", [None, "8.8.8.8", "localhost"])
async def test_without_a_usable_address_every_command_says_so_and_sends_nothing(monkeypatch, host):
    if host is None:
        monkeypatch.delenv("ARVEX_TV_HOST", raising=False)
    else:
        monkeypatch.setenv("ARVEX_TV_HOST", host)
    monkeypatch.setenv("ARVEX_TV_MAC", MAC)
    monkeypatch.setattr(tv.socket, "socket", NoSocket)
    monkeypatch.setattr(tv.socket, "create_connection", NoSocket)
    monkeypatch.setattr(tv.http.client, "HTTPConnection", NoSocket)
    skill = TvSkill()
    assert skill.setup(SkillContext()) is True
    tools = {t.name: t for t in skill.tools()}
    for name, args in [("tv_power", {"action": "on"}), ("tv_power", {"action": "status"}),
                       ("tv_app", {"app": "youtube"}), ("tv_volume", {"action": "up"}),
                       ("tv_volume", {"action": "mute"})]:
        result = await tools[name].run(args, ToolContext())
        assert (result.text, result.ok) == (NOT_SET, False)
    ctx = skill_ctx(ToolPolicy())
    assert await skill.run(ctx, tv_command("turn on the TV")) == NOT_SET


async def test_no_mac_means_wake_says_so():
    adapter = LanTvAdapter(IPv4Address(HOST), None)
    _, tools = tools_of(adapter)
    assert (await call(tools, "tv_power", action="on")).text == NOT_SET


# --- the tools, with a fake TV ------------------------------------------------------------------

async def test_power_on_wakes_and_status_answers_yes_or_no():
    fake = FakeTv(on=False)
    _, tools = tools_of(fake)
    assert (await call(tools, "tv_power", action="on")).text == WAKING
    assert fake.calls == [("wake",)]
    assert (await call(tools, "tv_power", action="status")).text == "No, the TV is off."
    fake.on = True
    assert (await call(tools, "tv_power", action="status")).text == "Yes, the TV is on."


async def test_power_off_is_honest_and_sends_nothing():
    fake = FakeTv()
    _, tools = tools_of(fake)
    result = await call(tools, "tv_power", action="off")
    assert result.text == USE_REMOTE and fake.calls == []


async def test_only_youtube_and_netflix_are_opened():
    fake = FakeTv()
    _, tools = tools_of(fake)
    assert (await call(tools, "tv_app", app="YouTube")).text == "Opening YouTube on the TV."
    assert (await call(tools, "tv_app", app="netflix")).text == "Opening Netflix on the TV."
    for other in ("disney plus", "prime video", "../YouTube", ""):
        result = await call(tools, "tv_app", app=other)
        assert (result.text, result.ok) == (ONLY_APPS, False)
    assert fake.calls == [("launch", "YouTube"), ("launch", "Netflix")]


async def test_a_missing_app_is_a_short_reason():
    _, tools = tools_of(FakeTv(apps=()))
    result = await call(tools, "tv_app", app="netflix")
    assert (result.text, result.ok) == (NO_APP, False)


async def test_volume_steps_by_five_and_clamps_to_0_100():
    fake = FakeTv(level=20)
    _, tools = tools_of(fake)
    assert (await call(tools, "tv_volume", action="up")).text == "TV volume twenty-five."
    assert (await call(tools, "tv_volume", action="down", percent=10)).text == "TV volume fifteen."
    fake.level = 98
    await call(tools, "tv_volume", action="up")
    assert fake.level == 100
    fake.level = 3
    await call(tools, "tv_volume", action="down")
    assert fake.level == 0


@pytest.mark.parametrize(("asked", "got"), [(20, 20), (150, 100), (-5, 0)])
async def test_volume_set_is_clamped(asked, got):
    fake = FakeTv()
    _, tools = tools_of(fake)
    result = await call(tools, "tv_volume", action="set", percent=asked)
    assert result.ok and fake.level == got


async def test_volume_set_without_a_number_changes_nothing():
    fake = FakeTv()
    _, tools = tools_of(fake)
    assert not (await call(tools, "tv_volume", action="set")).ok
    assert fake.calls == []


async def test_mute_and_unmute():
    fake = FakeTv()
    _, tools = tools_of(fake)
    assert (await call(tools, "tv_volume", action="mute")).text == "TV muted."
    assert (await call(tools, "tv_volume", action="unmute")).text == "TV unmuted."
    assert fake.calls == [("set_mute", True), ("set_mute", False)]


async def test_a_tv_that_hangs_gets_a_short_reason_and_never_blocks(monkeypatch):
    class Slow(FakeTv):
        def volume(self):
            time.sleep(0.5)
            return 10, False

    monkeypatch.setattr(tv, "CALL_TIMEOUT", 0.05)
    _, tools = tools_of(Slow())
    started = time.monotonic()
    result = await call(tools, "tv_volume", action="up")
    assert (result.text, result.ok) == (NO_ANSWER, False)
    assert time.monotonic() - started < 0.4


async def test_a_network_error_from_any_adapter_is_a_short_reason():
    class Broken(FakeTv):
        def is_on(self):
            raise OSError("unreachable")

    _, tools = tools_of(Broken())
    assert (await call(tools, "tv_power", action="status")).text == NO_ANSWER


async def test_the_tool_timeout_is_longer_than_its_own_limit():
    _, tools = tools_of(FakeTv())
    assert all(t.timeout > tv.CALL_TIMEOUT for t in tools.values())


# --- the voice fast path -------------------------------------------------------------------

@pytest.mark.parametrize(("said", "want"), [
    ("Turn on the TV", ("tv_power", {"action": "on"})),
    ("ARVEX, turn the telly on", ("tv_power", {"action": "on"})),
    ("switch on the television please", ("tv_power", {"action": "on"})),
    ("wake up the TV", ("tv_power", {"action": "on"})),
    ("Is the TV on?", ("tv_power", {"action": "status"})),
    ("Open YouTube on the TV", ("tv_app", {"app": "youtube"})),
    ("put Netflix on the telly", ("tv_app", {"app": "netflix"})),
    ("open the Netflix app on the TV", ("tv_app", {"app": "netflix"})),
    ("open Disney Plus on the TV", ("tv_app", {"app": "disney plus"})),
    ("TV volume down", ("tv_volume", {"action": "down"})),
    ("turn the TV up", ("tv_volume", {"action": "up"})),
    ("turn down the TV", ("tv_volume", {"action": "down"})),
    ("TV volume to 20", ("tv_volume", {"action": "set", "percent": 20})),
    ("set the TV volume to twenty five", ("tv_volume", {"action": "set", "percent": 25})),
    ("set the TV's volume to 30 percent", ("tv_volume", {"action": "set", "percent": 30})),
    ("TV volume to twenty percent", ("tv_volume", {"action": "set", "percent": 20})),
    ("set the TV volume to twenty five percent", ("tv_volume", {"action": "set", "percent": 25})),
    ("Mute the TV.", ("tv_volume", {"action": "mute"})),
    ("unmute the telly", ("tv_volume", {"action": "unmute"})),
    ("turn off the TV", ("tv_power", {"action": "off"})),
    ("shut the TV down", ("tv_power", {"action": "off"})),
    ("pause the TV", ("tv_power", {"action": "pause"})),
    ("resume the TV", ("tv_power", {"action": "play"})),
    ("switch the TV to HDMI 2", ("remote", {})),
    ("switch the TV to HDMI2", ("remote", {})),
    ("change the TV input", ("remote", {})),
])
def test_tv_phrases(said, want):
    assert tv_command(said) == want


@pytest.mark.parametrize("said", ["volume down", "mute", "open YouTube", "turn on the lights", "turn off the PC",
                                  "what's on TV tonight", "TV volume to loud", "set the volume to 20",
                                  "can you tell me why my TV keeps turning itself on every night at nine"])
def test_not_for_the_tv(said):
    assert tv_command(said) is None


@pytest.mark.parametrize("said", ["turn on the TV", "open YouTube on the TV", "put Netflix on the telly",
                                  "TV volume down", "mute the TV", "is the TV on?", "switch the TV to HDMI 2",
                                  "turn off the TV"])
def test_no_other_skill_takes_a_tv_command_first(monkeypatch, said):
    monkeypatch.delenv("ARVEX_TV_HOST", raising=False)
    found = find_skill(load_skills(SkillContext()), said)
    assert found is not None and found[0].name == "tv"


@pytest.mark.parametrize("said", ["volume down", "mute"])
def test_pc_volume_words_are_not_the_tvs(monkeypatch, said):
    monkeypatch.delenv("ARVEX_TV_HOST", raising=False)
    found = find_skill(load_skills(SkillContext()), said)
    assert found is None or found[0].name != "tv"


def skill_ctx(policy, paused=False):
    brain = SimpleNamespace(policy=policy, confirm=deny_all, pause=SimpleNamespace(paused=paused))
    return SkillContext(assistant=SimpleNamespace(brain=brain))


async def test_voice_command_runs_through_the_gate_and_reaches_the_action_log(tmp_path):
    fake = FakeTv()
    skill, _ = tools_of(fake)
    path = tmp_path / "actions.jsonl"
    said = await skill.run(skill_ctx(ToolPolicy(actions=ActionLog(path))), tv_command("open YouTube on the TV"))
    assert said == "Opening YouTube on the TV." and fake.calls == [("launch", "YouTube")]
    line = json.loads(path.read_text().splitlines()[-1])
    assert (line["tool"], line["decision"], line["ok"], line["tier"]) == ("tv_app", "allowed", True, "safe")


async def test_a_refused_app_is_logged_as_not_ok(tmp_path):
    skill, _ = tools_of(FakeTv())
    path = tmp_path / "actions.jsonl"
    said = await skill.run(skill_ctx(ToolPolicy(actions=ActionLog(path))), tv_command("open Disney Plus on the TV"))
    assert said == ONLY_APPS
    assert json.loads(path.read_text().splitlines()[-1])["ok"] is False


async def test_a_tool_switched_off_by_policy_is_not_run():
    fake = FakeTv()
    skill, _ = tools_of(fake)
    said = await skill.run(skill_ctx(ToolPolicy(enabled=frozenset({"tv_power"}))), tv_command("mute the TV"))
    assert said == SWITCHED_OFF and fake.calls == []


async def test_a_raised_tier_asks_and_a_no_leaves_the_tv_alone():
    fake = FakeTv()
    skill, _ = tools_of(fake)
    policy = ToolPolicy(overrides={"tv_power": Tier.CONFIRM})
    said = await skill.run(skill_ctx(policy), tv_command("turn on the TV"))
    assert said == LEFT_ALONE and fake.calls == []


async def test_paused_tools_leave_the_tv_alone():
    fake = FakeTv()
    skill, _ = tools_of(fake)
    assert await skill.run(skill_ctx(ToolPolicy(), paused=True), tv_command("TV volume up")) == PAUSED
    assert fake.calls == []


async def test_off_and_hdmi_are_answered_without_sending_anything(tmp_path):
    fake = FakeTv()
    skill, _ = tools_of(fake)
    path = tmp_path / "actions.jsonl"
    ctx = skill_ctx(ToolPolicy(actions=ActionLog(path)))
    for said in ("turn off the TV", "switch the TV to HDMI 2"):
        assert await skill.run(ctx, skill.match(said)) == USE_REMOTE
    assert fake.calls == [] and not path.exists()


# --- the real adapter, on a fake network ----------------------------------------------------------

class FakeResponse:
    def __init__(self, status, body=b"", headers=None):
        self.status, self.body, self.headers = status, body, headers or {}

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]

    def getheaders(self):
        return list(self.headers.items())


class FakeNet:
    """Stands in for http.client.HTTPConnection: answers by (method, port, path), records every request."""

    def __init__(self, routes):
        self.routes, self.requests = routes, []

    def __call__(self, host, port, timeout):
        net = self

        class Conn:
            def request(self, method, path, body=None, headers=None):
                net.requests.append((host, port, method, path, body, headers))
                self.key = (method, port, path)

            def getresponse(self):
                answer = net.routes[self.key]
                if isinstance(answer, list):  # one answer per request, in order
                    answer = answer.pop(0)
                if isinstance(answer, BaseException):
                    raise answer
                return answer

            def close(self):
                pass

        return Conn()


DESC_URL = f"http://{HOST}:8008/dd.xml"
RC_DESC = b"""<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device><serviceList>
<service><serviceType>urn:schemas-upnp-org:service:ConnectionManager:1</serviceType><controlURL>/cm</controlURL></service>
<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1</serviceType>
<controlURL>/upnp/control/rc</controlURL></service></serviceList></device></root>"""


def soap_answer(field, value):
    return (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
            f'<u:R xmlns:u="urn:schemas-upnp-org:service:RenderingControl:1"><{field}>{value}</{field}></u:R>'
            f'</s:Body></s:Envelope>').encode()


def real(monkeypatch, routes, location=DESC_URL):
    adapter = LanTvAdapter(IPv4Address(HOST), parse_mac(MAC))
    net = FakeNet(routes)
    monkeypatch.setattr(tv.http.client, "HTTPConnection", net)
    monkeypatch.setattr(adapter, "_search", lambda st: location)
    return adapter, net


@pytest.mark.parametrize("status", [200, 201])
def test_dial_launch_success(monkeypatch, status):
    adapter, net = real(monkeypatch, {
        ("GET", 8008, "/dd.xml"): FakeResponse(200, headers={"Application-URL": f"http://{HOST}:8008/apps/"}),
        ("POST", 8008, "/apps/YouTube"): FakeResponse(status)})
    adapter.launch("YouTube")
    assert [(r[0], r[2], r[3]) for r in net.requests] == [(HOST, "GET", "/dd.xml"), (HOST, "POST", "/apps/YouTube")]
    adapter.launch("YouTube")  # the Application-URL is cached
    assert len(net.requests) == 3


@pytest.mark.parametrize(("status", "said"), [(404, NO_APP), (503, COULDNT_OPEN), (302, COULDNT_OPEN)])
def test_dial_launch_failures(monkeypatch, status, said):
    adapter, _ = real(monkeypatch, {
        ("GET", 8008, "/dd.xml"): FakeResponse(200, headers={"Application-URL": f"http://{HOST}:8008/apps"}),
        ("POST", 8008, "/apps/Netflix"): FakeResponse(status, headers={"Location": "http://8.8.8.8/"})})
    with pytest.raises(TvUnavailable) as e:
        adapter.launch("Netflix")
    assert str(e.value) == said and adapter._apps_url is None


def test_dial_refuses_an_app_off_the_list_without_sending(monkeypatch):
    adapter, net = real(monkeypatch, {})
    with pytest.raises(TvUnavailable, match=ONLY_APPS):
        adapter.launch("Hulu")
    assert net.requests == []


@pytest.mark.parametrize("location", ["http://8.8.8.8:8008/dd.xml", "https://192.168.1.50/dd.xml",
                                      "http://192.168.1.51:8008/dd.xml", "http://x@192.168.1.50/dd.xml",
                                      "file:///C:/Windows/win.ini", "http://192.168.1.50.evil.com/"])
def test_a_location_that_is_not_the_tv_is_refused(monkeypatch, location):
    adapter, net = real(monkeypatch, {}, location)
    with pytest.raises(TvUnavailable, match=ODD_ANSWER):
        adapter.launch("YouTube")
    assert net.requests == []


def test_an_application_url_elsewhere_is_refused(monkeypatch):
    adapter, net = real(monkeypatch, {
        ("GET", 8008, "/dd.xml"): FakeResponse(200, headers={"Application-URL": "http://203.0.113.9/apps/"})})
    with pytest.raises(TvUnavailable, match=ODD_ANSWER):
        adapter.launch("YouTube")
    assert len(net.requests) == 1


def test_no_ssdp_answer_means_no_answer(monkeypatch):
    adapter, net = real(monkeypatch, {}, None)
    with pytest.raises(TvUnavailable, match=NO_ANSWER):
        adapter.launch("YouTube")


def test_a_network_timeout_is_no_answer_and_forgets_the_cache(monkeypatch):
    adapter, _ = real(monkeypatch, {
        ("GET", 8008, "/dd.xml"): FakeResponse(200, headers={"Application-URL": f"http://{HOST}:8008/apps"}),
        ("POST", 8008, "/apps/YouTube"): TimeoutError("timed out")})
    with pytest.raises(TvUnavailable, match=NO_ANSWER):
        adapter.launch("YouTube")
    assert adapter._apps_url is None and adapter._port is None


def rc_routes(*answers):
    return {("GET", 8008, "/dd.xml"): FakeResponse(200, RC_DESC), ("POST", 8008, "/upnp/control/rc"): list(answers)}


def test_upnp_volume_read_and_set(monkeypatch):
    adapter, net = real(monkeypatch, rc_routes(FakeResponse(200, soap_answer("CurrentVolume", "37")),
                                               FakeResponse(200, soap_answer("CurrentMute", "1")),
                                               FakeResponse(200, b"")))
    assert adapter.volume() == (37, True)
    adapter.set_volume(150)
    posts = [r for r in net.requests if r[2] == "POST"]
    assert len(posts) == 3 and all(r[3] == "/upnp/control/rc" for r in posts)
    assert b"<DesiredVolume>100</DesiredVolume>" in posts[-1][4]
    assert b"<InstanceID>0</InstanceID><Channel>Master</Channel>" in posts[-1][4]
    assert posts[-1][5]["SOAPACTION"] == '"urn:schemas-upnp-org:service:RenderingControl:1#SetVolume"'
    assert [r[2] for r in net.requests].count("GET") == 1  # the controlURL is cached


def test_a_soap_fault_says_the_tv_wont_change_volume(monkeypatch):
    adapter, _ = real(monkeypatch, rc_routes(FakeResponse(500)))
    with pytest.raises(TvUnavailable, match=NO_VOLUME):
        adapter.set_mute(True)
    assert adapter._control_url is None


def test_a_tv_without_rendering_control_says_so(monkeypatch):
    adapter, _ = real(monkeypatch, {("GET", 8008, "/dd.xml"): FakeResponse(200, b"<root><device/></root>")})
    with pytest.raises(TvUnavailable, match=NO_VOLUME):
        adapter.volume()
    adapter, _ = real(monkeypatch, {}, None)
    with pytest.raises(TvUnavailable, match=NO_VOLUME):
        adapter.volume()


def test_a_control_url_elsewhere_is_refused(monkeypatch):
    body = RC_DESC.replace(b"/upnp/control/rc", b"http://198.51.100.4/rc")
    adapter, net = real(monkeypatch, {("GET", 8008, "/dd.xml"): FakeResponse(200, body)})
    with pytest.raises(TvUnavailable, match=ODD_ANSWER):
        adapter.set_volume(10)
    assert [r[2] for r in net.requests] == ["GET"]


@pytest.mark.parametrize("body", [b'<!DOCTYPE x [<!ENTITY a "aaaa">]><root>&a;</root>', b"<root><unclosed>",
                                  b"<root>" + b"a" * (tv.MAX_REPLY + 1) + b"</root>"])
def test_hostile_or_broken_xml_is_refused(monkeypatch, body):
    adapter, _ = real(monkeypatch, {("GET", 8008, "/dd.xml"): FakeResponse(200, body)})
    with pytest.raises(TvUnavailable, match=ODD_ANSWER):
        adapter.volume()


class FakeSocket:
    sent: list = []
    bound: list = []
    replies: list = []

    def __init__(self, *args):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def setsockopt(self, *args):
        pass

    def settimeout(self, t):
        pass

    def connect(self, addr):
        self.peer = addr

    def getsockname(self):
        return ("192.168.1.10", 50000)

    def bind(self, addr):
        FakeSocket.bound.append(addr)

    def sendto(self, data, addr):
        FakeSocket.sent.append((data, addr))

    def recvfrom(self, n):
        if not FakeSocket.replies:
            raise TimeoutError("timed out")
        return FakeSocket.replies.pop(0)


@pytest.fixture
def fake_socket(monkeypatch):
    FakeSocket.sent, FakeSocket.bound, FakeSocket.replies = [], [], []
    monkeypatch.setattr(tv.socket, "socket", FakeSocket)
    return FakeSocket


def test_wake_broadcasts_three_magic_packets_from_the_route_to_the_tv(fake_socket):
    LanTvAdapter(IPv4Address(HOST), parse_mac(MAC)).wake()
    assert fake_socket.sent == [(magic_packet(parse_mac(MAC)), ("255.255.255.255", 9))] * 3
    assert fake_socket.bound == [("192.168.1.10", 0)]


def test_wake_that_cannot_send_is_a_short_reason(monkeypatch, fake_socket):
    monkeypatch.setattr(FakeSocket, "sendto", lambda self, data, addr: (_ for _ in ()).throw(OSError("no route")))
    with pytest.raises(TvUnavailable, match=NO_ANSWER):
        LanTvAdapter(IPv4Address(HOST), parse_mac(MAC)).wake()


def test_ssdp_is_one_unicast_query_and_ignores_other_senders(fake_socket):
    fake_socket.replies = [(b"HTTP/1.1 200 OK\r\nLOCATION: http://8.8.8.8/x.xml\r\n\r\n", ("192.168.1.99", 1900)),
                           (b"HTTP/1.1 200 OK\r\nLocation: http://192.168.1.50:8008/dd.xml\r\n\r\n", (HOST, 1900))]
    adapter = LanTvAdapter(IPv4Address(HOST), None)
    assert adapter._search(DIAL_ST) == DESC_URL
    (query, addr), = fake_socket.sent
    assert addr == (HOST, 1900) and b"ST: " + DIAL_ST.encode() in query


def test_ssdp_query_is_the_unicast_form(fake_socket):
    LanTvAdapter(IPv4Address(HOST), None)._search(DIAL_ST)
    (query, _), = fake_socket.sent
    assert query == (b'M-SEARCH * HTTP/1.1\r\nHOST: 192.168.1.50:1900\r\nMAN: "ssdp:discover"\r\n'
                     b"ST: " + DIAL_ST.encode() + b"\r\n\r\n")
    assert b"239.255.255.250" not in query and b"MX:" not in query


def test_a_call_still_holding_the_lock_makes_the_next_one_give_up(monkeypatch):
    adapter, net = real(monkeypatch, {})
    monkeypatch.setattr(tv, "CALL_TIMEOUT", 0.05)
    adapter._apps_url = f"http://{HOST}:8008/apps"
    adapter._lock.acquire()  # a timed-out call whose thread is still talking to the TV
    try:
        for call in (lambda: adapter.launch("YouTube"), lambda: adapter.set_volume(10), adapter.is_on):
            started = time.monotonic()
            with pytest.raises(TvUnavailable, match=NO_ANSWER):
                call()
            assert time.monotonic() - started < 1
    finally:
        adapter._lock.release()
    assert net.requests == [] and adapter._apps_url is not None  # the other call's cache is left alone


def test_is_on_is_false_when_the_tv_is_silent(fake_socket):
    assert LanTvAdapter(IPv4Address(HOST), None).is_on() is False
    fake_socket.replies = [(b"HTTP/1.1 200 OK\r\nLOCATION: " + DESC_URL.encode() + b"\r\n\r\n", (HOST, 1900))]
    assert LanTvAdapter(IPv4Address(HOST), None).is_on() is True
