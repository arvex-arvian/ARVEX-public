"""Keys must land in the window Dilshan meant (#868): the pure rules, no desktop."""

import pytest

from arvex import focus
from arvex.apps import App, launch_args
from arvex.focus import RECENT_OPEN, UNKNOWN, RecentOpen, front_is, refusal

CHROME = App("Google Chrome", "shortcut", "x.lnk", exe="C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe")
DISCORD = App("Discord", "shortcut", "d.lnk", exe="C:\\Users\\D\\AppData\\Local\\Discord\\Update.exe")
STORE = App("Notes", "store", "Pkg_x!App", install_dir="C:\\Program Files\\WindowsApps\\Pkg_1.0_x64__abc")
NOTEPAD = "C:\\Windows\\System32\\notepad.exe"


def opened(app=CHROME, at=100.0):
    box = RecentOpen()
    box.record(app, now=at)
    return box.current(now=at)


def test_unknown_front_window_fails_closed():
    assert refusal("", "type hello", None) == UNKNOWN
    assert refusal("", "type hello", opened()) == UNKNOWN


def test_nothing_recent_and_ordinary_window_is_allowed():
    assert refusal(NOTEPAD, "type hello", None) is None


@pytest.mark.parametrize("exe, said", [
    ("C:\\Users\\D\\AppData\\Local\\WhatsApp\\WhatsApp.exe", "WhatsApp"),
    ("C:\\Program Files\\Claude\\claude.exe", "Claude"),
    ("C:\\x\\ms-teams.exe", "Teams"),
    ("C:\\x\\Discord.exe", "Discord"),
    ("C:\\x\\ChatGPT.exe", "ChatGPT"),
])
def test_chat_app_in_front_is_refused_and_named(exe, said):
    why = refusal(exe, "type: hi there", None)
    assert why is not None and said in why


def test_chat_app_named_in_the_request_is_allowed():
    exe = "C:\\x\\WhatsApp.exe"
    assert refusal(exe, "type hello in WhatsApp", None) is None
    assert refusal("C:\\x\\ChatGPT.exe", "type hi into chat gpt", None) is None


def test_a_name_inside_another_word_does_not_count():
    assert refusal("C:\\x\\Signal.exe", "type designal", None) is not None
    assert refusal("C:\\x\\Slack.exe", "type slacker", None) is not None


def test_opening_a_chat_app_does_not_name_it():
    box = opened(App("WhatsApp", "shortcut", "w.lnk", exe="C:\\x\\WhatsApp.exe"))
    assert refusal("C:\\x\\WhatsApp.exe", "type hi", box) is not None


def test_recent_open_but_other_window_in_front_is_refused():
    assert refusal(NOTEPAD, "type cats", opened()) == "Google Chrome isn't in front, so I didn't type that."


def test_recent_open_and_right_app_in_front_is_allowed():
    assert refusal(CHROME.exe, "type cats", opened()) is None


def test_old_open_is_ignored():
    box = RecentOpen()
    box.record(CHROME, now=100.0)
    assert box.current(now=100.0 + RECENT_OPEN - 1) is not None
    assert box.current(now=100.0 + RECENT_OPEN + 1) is None
    assert refusal(NOTEPAD, "type cats", box.current(now=200.0)) is None


def test_clear_forgets_the_open():
    box = RecentOpen()
    box.record(CHROME)
    box.clear()
    assert box.current() is None


def test_front_is_matches_exe_case_insensitively():
    assert front_is(CHROME, CHROME.exe.upper())
    assert not front_is(CHROME, NOTEPAD)
    assert not front_is(CHROME, "")


def test_front_is_matches_a_launcher_apps_versioned_exe():
    assert front_is(DISCORD, "C:\\Users\\D\\AppData\\Local\\Discord\\app-1.0.9\\Discord.exe")
    assert not front_is(DISCORD, "C:\\Users\\D\\AppData\\Local\\Other\\Other.exe")


def test_shared_folders_are_not_a_launcher_folder(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\D\\AppData\\Local")
    tool = App("Paint", "shortcut", "p.lnk", exe="C:\\Windows\\System32\\mspaint.exe")
    assert not front_is(tool, NOTEPAD)
    local = App("Thing", "shortcut", "t.lnk", exe="C:\\Users\\D\\AppData\\Local\\thing.exe")
    assert not front_is(local, "C:\\Users\\D\\AppData\\Local\\other.exe")
    pf = App("Thing", "shortcut", "t.lnk", exe="C:\\Program Files\\thing.exe")
    assert not front_is(pf, "C:\\Program Files\\other.exe")


def test_front_is_matches_a_store_app_by_package_folder():
    assert front_is(STORE, "C:\\Program Files\\WindowsApps\\Pkg_1.0_x64__abc\\Notes.exe")
    assert not front_is(STORE, "C:\\Program Files\\WindowsApps\\Other_1.0\\Notes.exe")


def test_module_default_exists():
    assert isinstance(focus.recent, RecentOpen)


def test_launch_args_only_for_chrome_with_a_valid_profile():
    assert launch_args(CHROME, "Profile 1") == [CHROME.exe, "--profile-directory=Profile 1"]
    assert launch_args(CHROME, "") is None
    assert launch_args(CHROME, "--remote-debugging-port=1") is None  # no argument injection from .env
    assert launch_args(CHROME, 'Default" --incognito') is None
    assert launch_args(CHROME, "a" * 65) is None
    assert launch_args(DISCORD, "Default") is None
    assert launch_args(STORE, "Default") is None


@pytest.mark.parametrize("name", [".", "..", "...", "." * 64])
def test_chrome_profile_names_made_only_of_dots_are_refused_everywhere(name, caplog):
    from arvex.apps import RealWinApps, chrome_tab_args, chrome_window_args

    assert launch_args(CHROME, name) is None
    assert "--profile-directory" not in " ".join(
        chrome_window_args(CHROME.exe, (0, 0, 1, 1), "https://example.com/", name))
    with pytest.raises(ValueError):
        chrome_tab_args(CHROME.exe, "https://example.com/", name)
    with caplog.at_level("WARNING"):
        RealWinApps(name)
    assert "ARVEX_CHROME_PROFILE" in caplog.text


@pytest.mark.parametrize("name", ["Default", "Profile 1", "my.profile", ".hidden", "a.."])
def test_chrome_profile_names_with_dots_among_other_characters_still_pass(name):
    assert launch_args(CHROME, name) == [CHROME.exe, f"--profile-directory={name}"]
