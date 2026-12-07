"""HQ hand gestures on the CARDS tab (#1218): the rules in dashboard/hq/hq-gestures.js, run in node."""

import functools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.hq_files import hq_js

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"


@functools.cache  # the harness output is the same for every test: run it once
def _played() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("hand_harness.js")
    done = subprocess.run([node, str(harness), str(HQ / "hq-gestures.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_hand_shapes_are_told_apart():
    shapes = _played()["shapes"]
    assert shapes["open"]["open"] and not shapes["bunch"]["open"] and not shapes["fist"]["open"]
    assert shapes["bunch"]["bunch"] < 0.32 < shapes["fist"]["bunch"] and shapes["open"]["bunch"] > 0.5


def test_a_quick_flat_hand_swipe_moves_one_card_each_way():
    r = _played()
    assert r["swipeToUsersRight"] == ["step+"]  # like dragging the ring to the right
    assert r["swipeToUsersLeft"] == ["step-"]


def test_the_hand_swinging_back_is_not_a_second_swipe():
    r = _played()
    assert r["swipeAndSwingBack"] == ["step+"]
    assert r["twoSwipes"] == ["step+", "step+"]
    assert r["backAfterTheReturnTime"] == ["step+", "step-"]


def test_a_hand_coming_into_view_is_not_a_swipe():
    assert _played()["handComesIn"] == []


def test_slow_moves_up_and_down_moves_and_fists_do_not_swipe():
    r = _played()
    assert r["slowDrift"] == [] and r["upAndDown"] == [] and r["fistSwipe"] == []


def test_five_finger_pinch_selects_and_bursting_open_expands():
    r = _played()
    assert r["pinchThenBurst"] == ["select", "expand"]
    assert r["longPinchStaysPicked"] == ["select", "expand"]  # holding the pinch keeps the card picked
    assert r["openHandAlone"] == []  # an open hand without a pinch first does nothing


def test_a_late_open_hand_does_not_expand_and_a_swipe_lets_go():
    r = _played()
    assert r["pinchHeldThenLate"] == ["select"]
    assert r["pinchThenSwipe"] == ["select", "unselect", "step+"]
    assert r["pinchThenHandGone"] == ["select", "unselect"]


def test_pinching_again_closes_an_open_card():
    assert _played()["pinchWithPanelOpen"] == ["close"]


def test_the_page_loads_the_rules_before_the_hand_control():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert html.index('src="hq-gestures.js"') < html.index('src="hq-hand.js"')
    hand = (HQ / "hq-hand.js").read_text(encoding="utf-8")
    assert "HQ_GESTURES.tracker()" in hand and "HQ_CARDS" in hand and "HQ_MAP" in hand
    page = hq_js()
    assert "globalThis.HQ_CARDS" in page and "globalThis.HQ_MAP" in page


# #1223: Dilshan's first real test (3 Nov): swipe did nothing and cards opened without an open palm.

def test_his_real_gesture_video_swipes_selects_and_expands():
    # real MediaPipe landmarks from his video: swipe, swing back, five-finger pinch, burst open
    acts = _played()["realVideo"]
    # the hand coming into view must not count as a swipe (#1226 review): his first swipe is to his right
    assert acts[:2] == ["step+", "step-"] and acts[-1] == "expand" and "select" in acts


def test_a_flat_swiping_hand_moves_a_card_even_with_a_dropped_frame():
    r = _played()
    assert r["flatSwipe"] == ["step+"]
    assert r["swipeWithADroppedFrame"] == ["step+"]
    assert r["slowReturnIsNotASwipe"] == []


def test_a_flat_hand_with_fingers_together_is_not_a_pinch():
    assert _played()["flatHandIsNotAPinch"] == []


def test_relaxing_slowly_after_a_pinch_does_not_expand_but_a_quick_burst_does():
    r = _played()
    assert r["pinchThenSlowRelax"] == ["select"]
    assert r["pinchThenQuickBurst"] == ["select", "expand"]


# #1225: his iPhone retest (3 Nov): hand right up to the phone, swiping by flicking from the wrist.

def _retest(a: float, b: float) -> list:
    return [act for t, act in _played()["realRetest"] if a <= t <= b]


def test_his_wrist_flicks_move_the_cards():
    waves = _retest(19, 30) + _retest(32, 45)
    assert sum(a.startswith("step") for a in waves) >= 10
    assert not [a for a in waves if a in ("select", "expand")]  # waving never selects or opens a card


def test_his_pinch_burst_opens_the_card_and_one_pinch_closes_it():
    assert _retest(46, 47.5) == ["select", "expand"]  # on screen the card opened at 47 s
    assert _retest(47.6, 49) == ["close"]  # it took him 15 s to close it before the fix


def test_a_portrait_phone_camera_counts_distances_the_same_both_ways():
    r = _played()
    assert r["portraitShape"] == r["landscapeShape"]


# #1216: the hq-hand.js glue, driven through window.__hqHand on a fake page with a fake HandLandmarker (no camera)

@functools.cache
def _glue() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("hand_glue_harness.js")
    done = subprocess.run([node, str(harness), str(HQ / "hq-gestures.js"), str(HQ / "hq-hand.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def _case(name: str) -> dict:
    r = _glue()[name]
    assert r["errors"] == [], r["errors"]
    return r


def test_a_quick_pinch_clicks_the_element_under_the_dot_once():
    r = _case("quickPinch")
    assert r["clicks"] == 1 and r["log"].count("ring:click") == 1
    assert r["downs"] == 1 and r["ups"] == 1


def test_pinch_and_move_drags_and_never_clicks():
    r = _case("pinchDrag")
    assert r["dragging"] and r["moves"] >= 8 and r["ups"] == 1
    assert r["clicks"] == 0


def test_a_hand_leaving_mid_pinch_cancels_without_a_click():
    r = _case("handLostMidPinch")
    assert r["cancels"] == 1 and not r["pinched"]
    assert r["clicks"] == 0 and "ring:pointerup" not in r["log"]


def test_a_pointer_pinch_held_into_cards_is_cancelled():
    r = _case("pinchThenCards")
    assert r["cancels"] == 1 and not r["pinched"] and r["clicks"] == 0


def test_switching_cards_to_map_mid_pick_lets_cards_go():
    r = _case("cardsToMap")
    assert r["picked"] == 1 and r["released"] >= 1 and r["itemsIsMap"]
    assert r["log"].index("CARDS:pick(false)") > r["log"].index("CARDS:pick(true)")
    assert r["clicks"] == 0


def test_switching_cards_to_another_tab_mid_pick_lets_go_and_drops_the_glow():
    r = _case("cardsToOtherTab")
    assert r["glowWhilePicked"] and not r["pinch"]
    assert r["released"] >= 1 and r["itemsIn"] is None
    # the five-finger pinch still held on the new tab is not a pointer press, so opening the hand doesn't click
    assert r["downsWhileHeld"] == 0 and r["clicks"] == 0 and r["clicksAfterOpen"] == 0
    assert r["clicksAfterNewPinch"] == 1  # a fresh pinch after opening still taps


def test_a_pinch_held_off_cards_still_does_not_tap_after_the_hand_was_lost():
    r = _case("cardsLeftThenHandLost")
    assert r["downs"] == 0 and r["clicks"] == 0
    assert r["clicksAfterNewPinch"] == 1  # once the hand has opened, a pinch taps again


def test_hand_off_clears_the_glow_lets_go_and_frees_the_tracker():
    r = _case("stopWhilePicked")
    assert r["glowBefore"] and not r["pinch"] and not r["on"]
    assert r["log"][-1] == "CARDS:pick(false)"
    assert r["closed"] == 1 and r["tracker"] is None and r["cameraStopped"] == 1 and r["framesLeft"] == 0


def test_the_hand_leaving_keeps_the_map_drawer_open():
    r = _case("mapDrawerHandLeaves")
    assert r["openedDrawer"] == 1 and r["drawerOpen"] and r["closes"] == 0
    assert r["clicks"] == 0


def test_a_tracker_that_loads_after_hand_went_off_is_closed_not_kept():
    r = _case("staleAfterOff")
    assert r["loading"] and not r["on"]
    assert r["closed"] == 1 and r["tracker"] is None and r["framesLeft"] == 0


def test_tapping_off_and_on_quickly_keeps_only_the_newest_tracker():
    r = _case("staleTappedTwice")
    assert r["loads"] == 2 and r["on"]
    assert r["closedA"] == 1 and r["closedB"] == 0 and r["kept"] == "b"


def test_a_model_that_cannot_load_turns_hand_off_and_says_so():
    r = _case("loadFails")
    assert not r["on"] and r["tracker"] is None and r["tip"] == "hand model could not load"
