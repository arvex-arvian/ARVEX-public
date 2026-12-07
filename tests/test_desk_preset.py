"""`press_preset` (#1945, the one preset path for voice, show and game mode #1944): a wake tap, then the preset tap
1 s later start to start;
no second tap after a stop in the gap or a failed first tap. A fake clock and press: no desk."""

from arvex.skills._desk_bridge import PRESET_GAP, PRESET_MS, press_preset


class Desk:
    def __init__(self, ok=True, takes=0.0):
        self.ok, self.takes, self.t, self.presses, self.slept = ok, takes, 100.0, [], []

    async def press(self, button, ms):
        self.presses.append((button, ms, self.t))
        self.t += self.takes  # the bridge's answer took this long
        return self.ok

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


async def test_two_taps_of_the_preset_one_second_apart_start_to_start():
    desk = Desk(takes=0.2)
    assert await press_preset(desk.press, "m2", clock=lambda: desk.t, sleep=desk.sleep) is True
    assert [(b, ms) for b, ms, _ in desk.presses] == [("m2", PRESET_MS)] * 2
    assert desk.presses[1][2] - desk.presses[0][2] == PRESET_GAP


async def test_a_stop_in_the_gap_means_no_second_tap():
    desk = Desk()
    stopped = []
    real_sleep = desk.sleep

    async def sleep(seconds):
        await real_sleep(seconds)
        stopped.append(True)  # "ARVEX, stop" or /stop came in the gap

    assert await press_preset(desk.press, "m2", lambda: bool(stopped), lambda: desk.t, sleep) is False
    assert len(desk.presses) == 1


async def test_a_failed_wake_tap_sends_no_second_tap():
    desk = Desk(ok=False)
    assert await press_preset(desk.press, "m2", clock=lambda: desk.t, sleep=desk.sleep) is False
    assert len(desk.presses) == 1 and desk.slept == []
