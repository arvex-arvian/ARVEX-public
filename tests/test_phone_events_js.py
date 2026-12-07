"""The phone page's side of phone events (#1099): web/phone/events.js driven in node, and how phone.js uses it."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR
from arvex.phone_events import EVENTS, REASONS

from .web_files import phone_parts, web_text

PAGE = web_text("phone/phone.js")  # phone.js and its phone-*.js parts (#1860), in page order


def test_events_wait_offline_at_most_50_and_go_on_reconnect_with_their_age():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("phone_events_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "events.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=30, check=True)
    out = json.loads(done.stdout)
    assert out["first"] == [
        {"type": "phone_event", "event": "audio_start", "at": 1000, "age_ms": 0},
        {"type": "phone_event", "event": "ws_reconnect", "at": 1000, "reason": "y" * 40, "code": 1006,
         "offline_s": 3, "age_ms": 0},
    ]  # "text" was never copied
    assert out["queued"] == 50
    assert [e["reason"] for e in out["flushed"]] == [f"n{i}" for i in range(10, 60)]  # the oldest 10 went
    assert out["flushed"][0]["age_ms"] == 5490 and out["flushed"][-1]["age_ms"] == 5000
    assert out["after"] == 0  # cleared on unpair: nothing outlives the pairing


def test_the_page_still_parses():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    for path in phone_parts():
        subprocess.run([node, "--check", str(path)], capture_output=True, timeout=30, check=True)


def test_every_stop_of_the_audio_says_why_with_a_listed_reason():
    calls = re.findall(r"stopAudio\(([^)]*)\)", PAGE)
    assert len(calls) == 8  # the definition and the 7 places that stop the audio
    reasons = [c for c in calls if c != "reason"]
    assert len(reasons) == 7 and all(r.strip('"') in REASONS for r in reasons)


def test_the_page_sends_only_listed_events_and_never_an_error_s_message():
    assert set(re.findall(r'events\.record\(\s*"(\w+)"', PAGE)) <= set(EVENTS)
    assert all(f'"{name}"' in PAGE for name in EVENTS)  # every event the PC knows is sent somewhere
    reasons = set(re.findall(r'reason: "([\w-]+)"', PAGE)) | set(re.findall(r'cutOff\("([\w-]+)"', PAGE))
    assert reasons - REASONS == {"track-ended"}  # fine as plain words, see _FALLBACK
    assert "err.message" not in PAGE  # a mic error's message can hold the device's label
    assert '"/static/events.js"' in (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")  # works offline too
    index = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert index.index("/static/events.js") < index.index("/static/phone.js")


def run_page(scenario: str, events_js: str | None = None) -> dict:
    """The real phone.js and its parts (and events.js) in node with a fake DOM, WebSocket and AudioContext."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("phone_page_harness.js")
    events_js = events_js or str(PHONE_WEB_DIR / "events.js")
    done = subprocess.run([node, str(harness), events_js, *map(str, phone_parts()), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_reconnect_is_logged_once_per_outage_and_only_for_a_link_that_was_up():
    out = run_page("reconnect")
    # the first socket never answered, and the 2 retries during the outage are the same outage
    assert out["events"] == [["ws_reconnect", 1006, 4.3]]


def test_unpairing_drops_what_waited_and_the_outage_it_ended():
    out = run_page("unpaired")
    assert out["sockets"] == 3  # paired again and answered, yet nothing from before the unpair went out
    assert out["events"] == []


def test_a_clip_cut_off_mid_play_says_why_once_and_does_not_also_log_audio_end():
    out = run_page("audio")
    assert out["events"] == [
        ["audio_start", None, None],
        ["session_begin", None, None], ["audio_interrupted", "audio-session", None], ["session_end", None, None],
        ["audio_start", None, None], ["audio_end", None, None],
        ["audio_interrupted", "clip-missing", None],
        ["audio_interrupted", "decode-failed", None],
        ["audio_start", None, None], ["audio_interrupted", "context-suspended", None],
        ["audio_start", None, None], ["audio_interrupted", "socket-drop", None], ["ws_reconnect", 1006, 0.0],
    ]


def test_a_refused_mic_is_logged_once_by_name_without_its_message():
    out = run_page("mic")
    assert out["events"] == [["mic_denied", "NotAllowedError", None]]
    assert "Microphone" not in json.dumps(out["raw"])  # the message can hold the mic's label


def test_hands_free_sends_each_sentence_with_the_token_and_the_rest_after_arvex_without_the_wake_word():
    out = run_page("wake")
    voice = [f for f in out["fetches"] if f[0].startswith("/api/voice")]
    # the cough sent nothing; "ARVEX" went to the wake check, and the request after it went straight in
    assert voice == [["/api/voice?listen=wake", "POST", "Bearer tok"], ["/api/voice", "POST", "Bearer tok"]]


def test_start_arvex_asks_the_starter_with_the_token_and_says_so_when_the_phone_is_unpaired():
    out = run_page("start")
    starts = [f for f in out["fetches"] if f[0] == "/starter/api/start"]
    assert starts == [["/starter/api/start", "POST", "Bearer tok"]] * 2
    # the real starting.js asked once on going offline and again right after the start (started())
    asks = [f for f in out["fetches"] if f[0] == "/starter/api/status"]
    assert asks == [["/starter/api/status", "GET", "Bearer tok"]] * 2
    assert out["sockets"] == 2  # and the page reconnected at once
    assert out["notes"] == ["Starting ARVEX on the PC. It takes about half a minute.",
                            "This phone isn't paired any more. Pair it again at the PC."]


def test_the_page_starts_without_events_js():
    # the cached shell may lack events.js while ARVEX is closed: diagnostics are optional, Start ARVEX isn't
    out = run_page("audio", events_js="none")
    assert out["sockets"] == 2 and out["events"] == []  # it ran to the end, connected and played, sending nothing
