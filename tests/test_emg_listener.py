"""The muscle-signal switch's PC listener (#2191): off by default, signed packets only, from the sensor only, with a
fake sender and a fake network. No hardware, no socket is opened."""

import asyncio
import json
import logging

import pytest

from arvex.emg_listener import EmgListener, listener_from_env
from arvex.emg_switch import Levels
from arvex.emg_wire import (
    DEFAULT_LEVELS,
    MAX_PACKET,
    SEQ_AHEAD,
    EmgSettings,
    StreamState,
    emg_settings,
    open_packet,
    seal,
)
from scripts.emg_switch_try import packets, samples

KEY = "k" * 40
ENV = {"ARVEX_EMG_SWITCH": "on", "ARVEX_EMG_BIND": "192.168.1.20", "ARVEX_EMG_SENSOR": "192.168.1.50",
       "ARVEX_EMG_KEY": KEY}
CFG = EmgSettings("192.168.1.20", "192.168.1.50", 21420, Levels(0.5, 0.3), KEY.encode())
SENSOR = ("192.168.1.50", 50000)


def feed(listener, shape, boot=1, sender=SENSOR):
    for packet in packets(samples(shape), CFG.key, boot):
        listener.got(packet, sender)


def make():
    got = []
    return EmgListener(CFG, got.append), got


def test_off_by_default_and_every_bad_setting_is_named():
    assert emg_settings({}) == (None, "")
    assert emg_settings({**ENV, "ARVEX_EMG_SWITCH": ""}) == (None, "")
    cfg, why = emg_settings(ENV)
    assert why == "" and cfg.port == 21420 and cfg.levels == DEFAULT_LEVELS and KEY not in repr(cfg)
    for change, named in [({"ARVEX_EMG_BIND": "0.0.0.0"}, "ARVEX_EMG_BIND"), ({"ARVEX_EMG_BIND": "8.8.8.8"},
                          "ARVEX_EMG_BIND"), ({"ARVEX_EMG_SENSOR": ""}, "ARVEX_EMG_SENSOR"),
                          ({"ARVEX_EMG_KEY": "short"}, "ARVEX_EMG_KEY"), ({"ARVEX_EMG_PORT": "80"}, "ARVEX_EMG_PORT"),
                          ({"ARVEX_EMG_PORT": "²"}, "ARVEX_EMG_PORT"),
                          ({"ARVEX_EMG_LEVELS": "0.3,0.5"}, "ARVEX_EMG_LEVELS")]:
        cfg, why = emg_settings({**ENV, **change})
        assert cfg is None and named in why
    assert emg_settings({**ENV, "ARVEX_EMG_LEVELS": "0.6,0.4"})[0].levels == Levels(0.6, 0.4)


def test_an_ipv6_sensor_written_long_or_in_capitals_still_matches_the_sender():
    cfg, _ = emg_settings({**ENV, "ARVEX_EMG_BIND": "FD00:0:0::1", "ARVEX_EMG_SENSOR": "FD00:0::10"})
    assert (cfg.bind, cfg.sensor) == ("fd00::1", "fd00::10")
    assert open_packet(seal(1, 0, [0.1], cfg.key), "fd00::10", cfg, StreamState()) == ([0.1], "new boot")


def test_the_listener_binds_only_the_set_address_and_only_while_started():
    opened = []

    class Transport:
        closed = False

        def close(self):
            self.closed = True

    async def endpoint(factory, local):
        opened.append(local)
        return Transport(), factory()

    listener = listener_from_env(lambda g: None, ENV, endpoint, state_path=None)
    assert not listener.listening
    asyncio.run(listener.start())
    assert opened == [("192.168.1.20", 21420)] and listener.listening
    listener.stop()
    assert not listener.listening
    assert listener_from_env(lambda g: None, {}, endpoint) is None


def test_a_wrong_setting_is_one_warning_and_no_listener(caplog):
    with caplog.at_level(logging.WARNING, logger="arvex.emg_switch"):
        assert listener_from_env(lambda g: None, {**ENV, "ARVEX_EMG_KEY": "x"}) is None
    assert "ARVEX_EMG_KEY" in caplog.text and "x" * 2 not in caplog.text


def test_single_double_and_twitch_from_the_fake_board():
    listener, got = make()
    feed(listener, [(0.1, 1.0), (0.9, 0.05), (0.1, 1.5)])  # twitch
    assert got == []
    feed(listener, [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)], boot=2)
    assert got == ["single"]
    feed(listener, [(0.1, 1.0), (0.8, 0.25), (0.1, 0.2), (0.8, 0.25), (0.1, 1.5)], boot=3)
    assert got == ["single", "double"]


def test_lost_packets_between_two_clenches_never_make_a_double():
    listener, got = make()
    before = samples([(0.1, 1.0), (0.8, 0.3), (0.1, 0.2)])  # a clench, then a little rest
    lost = samples([(0.1, 3.0)])  # Wi-Fi drops for 3 s
    after = samples([(0.1, 0.3), (0.8, 0.3), (0.1, 1.5)])  # back, and another clench
    sent = packets(before + lost + after, CFG.key, 1)
    first, gone = len(before) // 10, len(lost) // 10
    for packet in sent[:first] + sent[first + gone:]:
        listener.got(packet, SENSOR)
    assert got == ["single"]  # the half-seen first one is forgotten, the second counts on its own
    assert listener.dropped == {}


def test_muted_while_arvex_speaks_even_across_a_new_boot():
    listener, got = make()
    listener.muted = True
    feed(listener, [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)], boot=9)
    assert got == [] and listener.muted


@pytest.mark.parametrize("data, sender, why", [
    (b"x" * (MAX_PACKET + 1), SENSOR, "too big"),
    (seal(1, 0, [0.1], CFG.key), ("192.168.1.99", 1), "wrong sender"),
    (b"no separator", SENSOR, "bad shape"),
    (seal(1, 0, [0.1], b"another key of forty characters........."), SENSOR, "bad signature"),
    (seal(1, 0, [1.5], CFG.key), SENSOR, "bad levels"),
    (seal(-1, 0, [0.1], CFG.key), SENSOR, "bad shape"),
    (seal(1, -1, [0.1], CFG.key), SENSOR, "bad shape"),
    (seal(10 ** 10, 0, [0.1], CFG.key), SENSOR, "bad shape"),
    (seal(1, 0, [0.1] * 26, CFG.key), SENSOR, "bad shape"),
])
def test_bad_packets_are_dropped_with_the_reason(data, sender, why):
    listener, got = make()
    listener.got(data, sender)
    assert listener.dropped == {why: 1} and got == []


def test_replays_never_move_the_stream_on():
    state = StreamState()
    first, second = seal(1, 0, [0.1], CFG.key), seal(1, 1, [0.1], CFG.key)
    assert open_packet(first, SENSOR[0], CFG, state) == ([0.1], "new boot")
    assert open_packet(second, SENSOR[0], CFG, state) == ([0.1], "")
    assert open_packet(second, SENSOR[0], CFG, state) == (None, "old seq")
    assert open_packet(seal(2, 0, [0.2], CFG.key), SENSOR[0], CFG, state)[1] == "new boot"
    assert open_packet(seal(1, 5, [0.1], CFG.key), SENSOR[0], CFG, state) == (None, "old boot")


def test_a_replayed_old_boot_never_locks_out_the_live_board():
    state = StreamState()  # ARVEX just started with nothing saved
    assert open_packet(seal(2, 7, [0.1], CFG.key), SENSOR[0], CFG, state)[1] == "new boot"  # a recorded packet
    assert open_packet(seal(3, 40, [0.1], CFG.key), SENSOR[0], CFG, state) == ([0.1], "new boot")  # the live board
    assert open_packet(seal(3, 41, [0.1], CFG.key), SENSOR[0], CFG, state) == ([0.1], "")
    assert open_packet(seal(2, 8, [0.1], CFG.key), SENSOR[0], CFG, state) == (None, "old boot")


def test_after_a_restart_recorded_packets_stay_out_and_the_live_board_gets_back_in(tmp_path):
    path = tmp_path / "data" / "emg_stream.json"
    recorded = [seal(3, n, [0.1], CFG.key) for n in range(5)]
    state = StreamState(path)
    for packet in recorded:
        assert open_packet(packet, SENSOR[0], CFG, state)[0] == [0.1]
    assert json.loads(path.read_text(encoding="utf-8")) == {"boot": 3, "seq": SEQ_AHEAD}  # once, not each packet

    restarted = StreamState(path)  # ARVEX restarts; someone replays what they recorded
    assert [open_packet(p, SENSOR[0], CFG, restarted) for p in recorded] == [(None, "old seq")] * 5
    assert open_packet(seal(2, 900, [0.1], CFG.key), SENSOR[0], CFG, restarted) == (None, "old boot")
    live = seal(3, SEQ_AHEAD + 1, [0.1], CFG.key)  # the board, a few seconds on
    assert open_packet(live, SENSOR[0], CFG, restarted) == ([0.1], "")
    assert json.loads(path.read_text(encoding="utf-8"))["seq"] == 2 * SEQ_AHEAD + 1
    assert open_packet(seal(4, 0, [0.1], CFG.key), SENSOR[0], CFG, restarted) == ([0.1], "new boot")


@pytest.mark.parametrize("text", ["not json", '{"boot": "3", "seq": 1}', "[1, 2]", '{"seq": 1}'])
def test_an_unreadable_saved_state_starts_fresh_with_a_warning(tmp_path, caplog, text):
    path = tmp_path / "emg_stream.json"
    path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.emg_switch"):
        state = StreamState(path)
    assert (state.boot, state.seq) == (-1, -1) and "emg_stream.json" in caplog.text
    assert open_packet(seal(1, 0, [0.1], CFG.key), SENSOR[0], CFG, state) == ([0.1], "new boot")


def test_a_state_file_that_cant_be_saved_is_a_warning_and_the_switch_goes_on(tmp_path, caplog):
    listener, got = make()
    (tmp_path / "data").write_text("a file where the data folder should be", encoding="utf-8")
    listener._state = StreamState(tmp_path / "data" / "emg_stream.json")  # the save fails
    with caplog.at_level(logging.WARNING, logger="arvex.emg_switch"):
        feed(listener, [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)])
    assert got == ["single"] and "couldn't save" in caplog.text and KEY not in caplog.text


def test_a_failing_action_never_stops_the_switch(caplog):
    def boom(gesture):
        raise RuntimeError("x")

    listener = EmgListener(CFG, boom)
    feed(listener, [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)])
    assert "RuntimeError" in caplog.text


def test_jitter_never_changes_a_gesture_since_times_come_from_the_sample_count():
    listener, got = make()
    clock = iter(range(1000))
    listener._clock = lambda: next(clock) * 100.0  # packets landing far apart in wall time
    feed(listener, [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)])
    assert got == ["single"]
