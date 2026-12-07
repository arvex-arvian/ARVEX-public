"""The room show's signed packets (#1719 part C2): sealing, every drop reason, the nonce store and the link
settings. Pure code: no socket."""

import json
import logging

import pytest

from arvex.skills._show_wire import (
    DEFAULT_PORT,
    MAX_PACKET,
    DropNote,
    NonceStore,
    link_settings,
    open_packet,
    seal,
    stamp,
    tailnet,
)

from .show_link_helpers import FOLLOWER_IP, KEY, LEADER_IP

NOW = 1_700_000_000_000


def opened(data, sender=LEADER_IP, key=KEY, now=NOW, nonces=None):
    return open_packet(data, sender, LEADER_IP, key, now, nonces if nonces is not None else NonceStore())


def hello_packet(now=NOW, **extra):
    return seal(stamp({"type": "show_hello", "sha256": "a" * 64, "runner": "c2.1", **extra}, now), KEY)


def test_a_sealed_packet_opens_with_its_fields():
    msg, why = opened(hello_packet())
    assert why == "" and msg["type"] == "show_hello" and msg["sha256"] == "a" * 64 and msg["ts"] == NOW
    assert len(msg["nonce"]) == 24


def test_each_copy_gets_its_own_nonce():
    assert stamp({"type": "show_stop"}, NOW)["nonce"] != stamp({"type": "show_stop"}, NOW)["nonce"]


def forged(text, sig="0" * 64):
    return json.dumps({"b": text, "s": sig}).encode()


@pytest.mark.parametrize("data, sender, want", [
    (b"x" * (MAX_PACKET + 1), LEADER_IP, "too big"),
    (None, "100.100.9.9", "wrong sender"),
    (None, "192.168.1.5", "wrong sender"),
    (b"{not json", LEADER_IP, "bad shape"),
    (b'{"b": 1, "s": "x"}', LEADER_IP, "bad shape"),
    (forged('{"type": "show_hello", "ts": 1, "nonce": "n"}'), LEADER_IP, "bad signature"),
    (forged('{"type": "show_hello", "ts": "now", "nonce": "n"}'), LEADER_IP, "bad shape"),
    (forged('{"type": "show_hello", "ts": 1, "nonce": "n"}', "é" * 64), LEADER_IP, "bad signature"),
])
def test_bad_packets_are_dropped_with_the_reason(data, sender, want):
    assert opened(data or hello_packet(), sender=sender) == (None, want)


def test_a_packet_signed_with_another_key_is_dropped():
    assert opened(hello_packet(), key=b"z" * 40) == (None, "bad signature")


def test_an_unsigned_body_is_dropped():
    body = json.dumps(stamp({"type": "show_play"}, NOW)).encode()
    assert opened(body) == (None, "bad shape")


def test_a_stale_or_future_packet_is_dropped():
    assert opened(hello_packet(NOW - 5001)) == (None, "stale")
    assert opened(hello_packet(NOW + 5001)) == (None, "stale")
    assert opened(hello_packet(NOW - 4999))[1] == ""


def test_a_replayed_packet_is_dropped():
    nonces, data = NonceStore(), hello_packet()
    assert opened(data, nonces=nonces)[1] == ""
    assert opened(data, nonces=nonces) == (None, "replayed")


def test_an_unknown_type_is_dropped_after_the_signature():
    assert opened(seal(stamp({"type": "run_command"}, NOW), KEY)) == (None, "unknown type")


def test_the_nonce_store_is_capped_and_forgets_old_nonces():
    store = NonceStore(cap=3)
    for i in range(5):
        assert store.add(f"n{i}", NOW, NOW)
    assert len(store) == 3 and store.add("n0", NOW, NOW)  # the oldest went out first
    assert not store.add("n4", NOW, NOW)
    assert store.add("late", NOW + 10_000, NOW + 10_000) and len(store) == 1  # the rest expired


def test_only_signed_packets_reach_the_nonce_store():
    store = NonceStore()
    for _ in range(50):
        opened(forged(json.dumps({"type": "show_hello", "ts": NOW, "nonce": "n"})), nonces=store)
    assert len(store) == 0


GOOD = {"ARVEX_SHOW_ROLE": "leader", "ARVEX_SHOW_BIND": LEADER_IP, "ARVEX_SHOW_PEER": FOLLOWER_IP,
        "ARVEX_SHOW_KEY": "s" * 32}


def test_good_settings_and_the_default_port():
    cfg, why = link_settings(GOOD)
    assert why == "" and (cfg.role, cfg.bind, cfg.peer, cfg.port) == ("leader", LEADER_IP, FOLLOWER_IP, DEFAULT_PORT)
    assert DEFAULT_PORT == 21401 and "s" * 32 not in repr(cfg)
    assert link_settings({**GOOD, "ARVEX_SHOW_PORT": "21500", "ARVEX_SHOW_ROLE": "Follower"})[0].port == 21500


def test_a_blank_role_is_solo_without_a_word():
    assert link_settings({}) == (None, "")
    assert link_settings({**GOOD, "ARVEX_SHOW_ROLE": " "}) == (None, "")


@pytest.mark.parametrize("change, named", [
    ({"ARVEX_SHOW_ROLE": "boss"}, "ARVEX_SHOW_ROLE"),
    ({"ARVEX_SHOW_BIND": ""}, "ARVEX_SHOW_BIND"), ({"ARVEX_SHOW_BIND": "0.0.0.0"}, "ARVEX_SHOW_BIND"),
    ({"ARVEX_SHOW_BIND": "192.168.1.20"}, "ARVEX_SHOW_BIND"), ({"ARVEX_SHOW_BIND": "::"}, "ARVEX_SHOW_BIND"),
    ({"ARVEX_SHOW_PEER": "127.0.0.1"}, "ARVEX_SHOW_PEER"), ({"ARVEX_SHOW_PEER": "pc.local"}, "ARVEX_SHOW_PEER"),
    ({"ARVEX_SHOW_KEY": ""}, "ARVEX_SHOW_KEY"), ({"ARVEX_SHOW_KEY": "s" * 31}, "ARVEX_SHOW_KEY"),
    ({"ARVEX_SHOW_PORT": "80"}, "ARVEX_SHOW_PORT"), ({"ARVEX_SHOW_PORT": "abc"}, "ARVEX_SHOW_PORT"),
])
def test_a_missing_or_wrong_setting_is_named(change, named):
    cfg, why = link_settings({**GOOD, **change})
    assert cfg is None and named in why and "s" * 31 not in why


def test_tailnet_addresses_only():
    assert tailnet("100.64.0.1") and tailnet("100.127.255.254") and tailnet("fd7a:115c:a1e0::5")
    assert not tailnet("100.128.0.1") and not tailnet("10.0.0.1") and not tailnet("fd7a:115c:a1e1::5")


def test_drops_are_quiet_and_the_clock_hint_comes_once(caplog):
    caplog.set_level(logging.DEBUG, logger="arvex.room_show")
    t = [0.0]
    note = DropNote(mono=lambda: t[0])
    for _ in range(5):
        note("bad signature")
    note("stale")
    note("stale")
    infos = [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO]
    assert infos == ["Room show: dropped a show packet (bad signature)",
                     "Room show: a signed show packet was more than 5 s off; check this PC's clock"]
    t[0] = 61.0
    note("replayed")
    assert caplog.records[-1].levelno == logging.INFO
