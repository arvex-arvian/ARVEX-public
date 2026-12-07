import threading
import time

import numpy as np
import pytest

from arvex import aircursor
from arvex.aircursor import (
    AIR_CURSOR,
    EASE_STEPS,
    FADE_STEPS,
    MIX_STEPS,
    AirCursor,
    AirState,
    Frame,
    Look,
    LookTracker,
    look_for,
    nearest_scale,
    render_sprite,
)

ACTIVE = AirState("active")
LEFT = AirState("active", pinch="left")
RIGHT = AirState("active", pinch="right")
GRAB = AirState("active", pinch="left", grabbing=True)
PAUSED = AirState("paused")


def test_look_mapping():
    assert look_for(None) is Look.HIDDEN
    assert look_for(ACTIVE) is Look.ACTIVE
    assert look_for(LEFT) is Look.PINCH
    assert look_for(RIGHT) is Look.PINCH
    assert look_for(GRAB) is Look.GRAB
    assert look_for(AirState("active", grabbing=True)) is Look.GRAB
    assert look_for(PAUSED) is Look.PAUSED


def test_paused_never_shows_a_ring_even_with_a_pinch_flag():
    assert look_for(AirState("paused", pinch="left", grabbing=True)) is Look.PAUSED


def test_pinch_shows_the_ring_on_the_first_frame_and_pulses():
    t = LookTracker()
    t.frame(ACTIVE, 0.0)
    assert t.frame(LEFT, 1.0).look is Look.PINCH
    pulses = {t.frame(LEFT, 1.0 + i / AIR_CURSOR["fps"]).pulse for i in range(AIR_CURSOR["pulse_frames"])}
    assert len(pulses) == AIR_CURSOR["pulse_frames"]


def test_right_pinch_is_marked_dashed_and_the_side_follows_the_pinch():
    t = LookTracker()
    t.frame(ACTIVE, 0.0)
    assert t.frame(RIGHT, 1.0).right is True
    assert t.frame(LEFT, 1.1).right is False


def test_release_fades_the_ring_in_150ms_then_it_is_gone():
    t = LookTracker()
    t.frame(LEFT, 1.0)
    first = t.frame(ACTIVE, 2.0)
    assert first.look is Look.ACTIVE and first.fade == 1
    mid = t.frame(ACTIVE, 2.07)
    assert 1 < mid.fade <= FADE_STEPS
    assert t.frame(ACTIVE, 2.0 + AIR_CURSOR["release_fade_ms"] / 1000 + 0.001).fade == 0
    assert t.frame(ACTIVE, 2.3) == Frame(Look.ACTIVE)  # well inside the 0.3 s the spec allows


def test_release_fade_keeps_the_dashes_of_a_right_pinch():
    t = LookTracker()
    t.frame(RIGHT, 1.0)
    assert t.frame(ACTIVE, 2.0).right is True


def test_a_new_pinch_during_the_fade_wins():
    t = LookTracker()
    t.frame(LEFT, 1.0)
    t.frame(ACTIVE, 2.0)
    again = t.frame(LEFT, 2.05)
    assert again.look is Look.PINCH and again.fade == 0


def test_grab_eases_then_holds_steady_with_no_pulse():
    t = LookTracker()
    t.frame(LEFT, 1.0)
    start = t.frame(GRAB, 2.0)
    assert start.look is Look.GRAB and start.ease < EASE_STEPS
    held = [t.frame(GRAB, 2.5 + i * 0.033) for i in range(10)]
    assert all(f == held[0] for f in held) and held[0].ease == EASE_STEPS and held[0].pulse == 0


def test_grab_release_fades_like_a_pinch_release():
    t = LookTracker()
    t.frame(GRAB, 1.0)
    assert t.frame(ACTIVE, 2.0).fade == 1


def test_paused_has_no_ring_and_cross_fades_in_200ms():
    t = LookTracker()
    t.frame(LEFT, 1.0)
    f = t.frame(PAUSED, 2.0)
    assert f.look is Look.PAUSED and f.fade == 0 and f.pulse == 0  # the ring is gone at once
    assert f.from_look is None  # a pinch ending in a pause cuts the ring; no cross-fade from the ring
    t = LookTracker()
    t.frame(ACTIVE, 1.0)
    f = t.frame(PAUSED, 2.0)
    assert f.from_look is Look.ACTIVE and f.mix == 1
    assert t.frame(PAUSED, 2.0 + AIR_CURSOR["pause_fade_ms"] / 1000 + 0.001) == Frame(Look.PAUSED)
    back = t.frame(ACTIVE, 3.0)
    assert back.from_look is Look.PAUSED and 1 <= back.mix <= MIX_STEPS


def test_hidden_when_off_and_back_to_ring_free_after_off_on():
    t = LookTracker()
    t.frame(LEFT, 1.0)
    assert t.frame(None, 2.0) == Frame(Look.HIDDEN)
    assert t.frame(ACTIVE, 3.0) == Frame(Look.ACTIVE)  # no stale ring fade from before it was off


def test_reduced_motion_cuts_pulse_fade_and_cross_fade():
    t = LookTracker()
    t.frame(ACTIVE, 0.0, True)
    assert t.frame(LEFT, 1.0, True) == Frame(Look.PINCH, right=False, pulse=0)
    assert t.frame(ACTIVE, 1.01, True) == Frame(Look.ACTIVE)
    assert t.frame(PAUSED, 1.02, True) == Frame(Look.PAUSED)
    t.frame(LEFT, 2.0, True)
    assert t.frame(GRAB, 2.01, True).ease == EASE_STEPS


def test_sprite_shape_and_premultiplied_alpha():
    for look in (Look.ACTIVE, Look.PINCH, Look.GRAB, Look.PAUSED):
        s = render_sprite(Frame(look))
        assert s.shape == (96, 96, 4) and s.dtype == np.uint8
        assert (s[..., :3] <= s[..., 3:]).all()  # premultiplied: colour never exceeds alpha
    assert render_sprite(Frame(Look.ACTIVE), 1.5).shape == (144, 144, 4)


def test_sprite_looks_differ_by_shape():
    def alpha(frame, x, y):
        return int(render_sprite(frame)[y, x, 3])

    mid = 48
    ring_x = mid + AIR_CURSOR["ring_r"]
    assert alpha(Frame(Look.PINCH), ring_x, mid) > 200  # ring on the pinch
    assert alpha(Frame(Look.ACTIVE), ring_x, mid) < 120  # only glow there when active
    assert alpha(Frame(Look.PAUSED), ring_x, mid) == 0  # no ring, no glow when paused
    assert alpha(Frame(Look.PAUSED), mid, mid) == 0  # hollow: the centre is see-through
    assert alpha(Frame(Look.ACTIVE), mid, mid) == 255  # solid core


def test_right_pinch_ring_has_gaps_and_left_ring_is_closed():
    left, right = render_sprite(Frame(Look.PINCH)), render_sprite(Frame(Look.PINCH, right=True))
    ring = AIR_CURSOR["ring_r"]
    ys, xs = np.mgrid[0:96, 0:96]
    on_ring = np.abs(np.hypot(xs + 0.5 - 48, ys + 0.5 - 48) - ring) < 0.5
    assert left[..., 3][on_ring].min() > 150
    assert right[..., 3][on_ring].min() < 60 and right[..., 3][on_ring].max() > 200


def test_release_fade_sprite_ring_is_fainter_each_step():
    peaks = []
    ys, xs = np.mgrid[0:96, 0:96]
    for step in range(1, FADE_STEPS + 1):
        s = render_sprite(Frame(Look.ACTIVE, fade=step))
        peaks.append(int(s[..., 3][np.hypot(xs + 0.5 - 48, ys + 0.5 - 48) > 12].max()))
    assert peaks == sorted(peaks, reverse=True)


def test_cross_fade_sprite_runs_between_the_two_looks():
    a, b = render_sprite(Frame(Look.ACTIVE)), render_sprite(Frame(Look.PAUSED))
    mid = render_sprite(Frame(Look.PAUSED, from_look=Look.ACTIVE, mix=MIX_STEPS // 2))
    assert abs(int(mid[48, 48, 3]) - (int(a[48, 48, 3]) + int(b[48, 48, 3])) // 2) <= 2
    assert (render_sprite(Frame(Look.PAUSED, from_look=Look.ACTIVE, mix=MIX_STEPS)) == b).all()


def test_hidden_has_no_sprite():
    with pytest.raises(ValueError):
        render_sprite(Frame(Look.HIDDEN))


def test_nearest_scale():
    assert [nearest_scale(d) for d in (96, 120, 144, 168, 192, 288)] == [1.0, 1.25, 1.5, 1.5, 2.0, 2.0]


# ---- AirCursor with a fake window ----

class FakeOverlay:
    def __init__(self, opens=True, boom=False):
        self.opens, self.boom = opens, boom
        self.woke = 0
        self.closed = threading.Event()
        self.get_state = None

    def run(self, get_state, ready):
        self.get_state = get_state
        if self.boom:
            raise OSError("no window")
        ready.set()
        if self.opens:
            self.closed.wait(5)
        return self.opens

    def wake(self):
        self.woke += 1

    def close(self):
        self.closed.set()


def test_start_update_stop_with_a_fake_window():
    overlay = FakeOverlay()
    cursor = AirCursor(lambda: overlay)
    assert cursor.start() and cursor.running
    cursor.update(LEFT)
    assert overlay.woke == 1 and overlay.get_state() == LEFT  # latest wins
    cursor.update(ACTIVE)
    assert overlay.get_state() == ACTIVE
    cursor.stop()
    assert overlay.closed.is_set() and not cursor.running
    cursor.stop()  # a second stop is harmless
    cursor.update(LEFT)  # and so is an update after it


def test_update_before_start_is_ignored_and_does_not_open_anything():
    made = []
    cursor = AirCursor(lambda: made.append(1) or FakeOverlay())
    cursor.update(ACTIVE)
    assert not made and not cursor.running


def test_start_twice_opens_one_window():
    made = []
    cursor = AirCursor(lambda: made.append(1) or FakeOverlay())
    assert cursor.start() and cursor.start() and len(made) == 1
    cursor.stop()


def test_update_does_not_wait_for_a_slow_start():
    class Slow(FakeOverlay):
        def run(self, get_state, ready):
            self.closed.wait(5)  # never ready until closed
            return False

    cursor = AirCursor(Slow)
    cursor.READY_S = 1.0
    starter = threading.Thread(target=cursor.start)
    starter.start()
    time.sleep(0.1)  # start() is now waiting for the window
    began = time.monotonic()
    cursor.update(LEFT)
    assert time.monotonic() - began < 0.3
    starter.join(5)
    assert not cursor.running


def test_a_window_that_cannot_open_turns_the_cursor_off_without_raising():
    cursor = AirCursor(lambda: FakeOverlay(opens=False))
    assert cursor.start() is False and not cursor.running


def test_a_window_thread_that_raises_turns_the_cursor_off_without_raising():
    cursor = AirCursor(lambda: FakeOverlay(boom=True))
    assert cursor.start() is False and not cursor.running


def test_a_failing_factory_turns_the_cursor_off_without_raising():
    def broken():
        raise OSError("no gdi")

    assert AirCursor(broken).start() is False


def test_a_failing_wake_never_reaches_air_control():
    overlay = FakeOverlay()
    overlay.wake = lambda: (_ for _ in ()).throw(OSError("gone"))
    cursor = AirCursor(lambda: overlay)
    cursor.start()
    cursor.update(ACTIVE)  # must not raise
    cursor.stop()


def test_can_start_again_after_a_stop():
    cursor = AirCursor(FakeOverlay)
    assert cursor.start()
    cursor.stop()
    assert cursor.start()
    cursor.stop()


def test_off_windows_there_is_no_overlay(monkeypatch):
    monkeypatch.setattr(aircursor.sys, "platform", "linux")
    assert aircursor._default_overlay() is None
    assert AirCursor().start() is False


def test_tokens_are_read_only():
    with pytest.raises(TypeError):
        AIR_CURSOR["core_r"] = 99  # type: ignore[index]
