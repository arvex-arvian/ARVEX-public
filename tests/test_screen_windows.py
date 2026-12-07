"""Opening a window that fills one screen (#954)."""

import pytest

from arvex.apps import chrome_window_args
from arvex.monitors import Monitor, missing_screen, screen_by_number, window_box

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

# Dilshan's PC: 1 far left, 2 top middle, 3 bottom middle (main), 4 portrait on the right.
DILSHAN = [
    Monitor(1, -1920, 540, 1920, 1080),
    Monitor(2, 0, 0, 1920, 1080),
    Monitor(3, 0, 1080, 1920, 1080, primary=True),
    Monitor(4, 1920, 200, 1080, 1920),
]


def test_box_fills_a_normal_screen():
    assert window_box(DILSHAN[1], DILSHAN) == (0, 0, 1920, 1080)


def test_box_for_a_screen_left_of_the_main_one_has_a_negative_x():
    assert window_box(DILSHAN[0], DILSHAN) == (-1920, 540, 1920, 1080)


def test_box_for_the_portrait_screen_is_tall():
    assert window_box(DILSHAN[3], DILSHAN) == (1920, 200, 1080, 1920)


def test_box_with_scaling_uses_scaled_units():
    main = Monitor(1, 0, 0, 2880, 1620, scale=1.5, primary=True)
    side = Monitor(2, 2880, 0, 1920, 1080)
    monitors = [main, side]
    assert window_box(main, monitors) == (0, 0, 1920, 1080)
    # Position in the main display's units, size in the side screen's own units.
    assert window_box(side, monitors) == (1920, 0, 1920, 1080)


def test_box_with_no_main_display_uses_the_screen_itself():
    lone = Monitor(1, 100, 50, 2560, 1440, scale=2.0)
    assert window_box(lone, [lone]) == (50, 25, 1280, 720)


def test_screen_by_number_finds_it_or_none():
    assert screen_by_number(DILSHAN, 4) is DILSHAN[3]
    assert screen_by_number(DILSHAN, 5) is None


def test_missing_screen_wording():
    assert missing_screen(DILSHAN) == "I only see screens 1 to 4."
    assert missing_screen(DILSHAN[:1]) == "I only see one screen."
    gap = [m for m in DILSHAN if m.number != 3]
    assert missing_screen(gap) == "I only see screens 1, 2 and 4."
    assert missing_screen([]) == "I can't see your screens from here."


def test_chrome_args_place_a_new_window_on_the_screen():
    args = chrome_window_args(CHROME, window_box(DILSHAN[0], DILSHAN), "https://example.com/")
    assert args == [CHROME, "--new-window", "--window-position=-1920,540", "--window-size=1920,1080",
                    "--start-maximized", "https://example.com/"]


def test_chrome_args_with_a_profile():
    args = chrome_window_args(CHROME, (0, 0, 1920, 1080), "https://example.com/", "Profile 3")
    assert args[1] == "--profile-directory=Profile 3"
    assert args[-1] == "https://example.com/"


def test_chrome_args_ignore_a_bad_profile_name():
    args = chrome_window_args(CHROME, (0, 0, 1920, 1080), "https://example.com/", "--evil-flag")
    assert not any(a.startswith("--profile-directory") or a == "--evil-flag" for a in args)


def test_chrome_args_never_full_screen_or_kiosk():
    args = chrome_window_args(CHROME, (0, 0, 1920, 1080), "https://example.com/")
    assert "--kiosk" not in args and "--start-fullscreen" not in args


@pytest.mark.parametrize("url", ["http://example.com/", "--remote-debugging-port=9222", "file:///C:/x", "",
                                 "https://", "https:///path", "https://example.com/a b"])
def test_chrome_args_refuse_anything_but_https(url):
    with pytest.raises(ValueError):
        chrome_window_args(CHROME, (0, 0, 1920, 1080), url)
