"""Stay awake (#978): Windows is asked not to sleep while held, and holding or releasing twice is harmless."""

import sys

from arvex.autopilot import awake
from arvex.autopilot.awake import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, StayAwake


def test_hold_and_release_ask_windows_once_each():
    asked = []
    keeper = StayAwake(lambda flags: asked.append(flags) or True)
    assert keeper.hold() and keeper.hold()
    keeper.release()
    keeper.release()
    assert asked == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_the_screens_may_still_turn_off():
    assert not (ES_SYSTEM_REQUIRED & 0x00000002)  # ES_DISPLAY_REQUIRED is never asked for


def test_a_refused_request_is_not_held():
    keeper = StayAwake(lambda flags: False)
    assert keeper.hold() is False and keeper.held is False


def test_off_windows_it_does_nothing(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert awake._set_state(ES_CONTINUOUS) is False
