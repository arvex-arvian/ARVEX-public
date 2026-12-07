"""Turning the other apps down while Dilshan talks, and back up after (#85), with fake volumes and a fake probe."""

import json
import threading

from arvex.tvduck import SAVED_FILE, NoSessions, TvDuck, make_volumes


class FakeVolumes:
    """App volumes keyed "exe:pid"; ARVEX's own sessions are never in here, as `others()` promises."""

    def __init__(self, apps=None, fail_list=False, fail_set=False):
        self.apps = dict(apps or {})  # key -> (level, muted)
        self.calls = []
        self.fail_list, self.fail_set = fail_list, fail_set

    def others(self):
        if self.fail_list:
            raise OSError("COM went away")
        return [(key, level, muted) for key, (level, muted) in self.apps.items()]

    def set(self, key, level):
        if self.fail_set:
            raise OSError("app closed")
        self.calls.append((key, round(level, 2)))
        self.apps[key] = (level, self.apps[key][1])


class FakeProbe:
    def __init__(self, value=True):
        self.value = value

    def playing(self):
        return self.value


def level(volumes, key):
    return round(volumes.apps[key][0], 2)


def test_duck_turns_other_apps_down_and_restore_puts_back_the_exact_level(tmp_path):
    vols = FakeVolumes({"chrome.exe:10": (0.85, False), "spotify.exe:20": (0.6, False)})
    duck = TvDuck(vols, FakeProbe(True), tmp_path / SAVED_FILE)

    assert duck.duck() == 2
    assert level(vols, "chrome.exe:10") == 0.2 and level(vols, "spotify.exe:20") == 0.2
    assert duck.restore() == 2
    assert vols.apps["chrome.exe:10"] == (0.85, False) and vols.apps["spotify.exe:20"] == (0.6, False)
    assert duck.restore() == 0  # idempotent
    assert json.loads((tmp_path / SAVED_FILE).read_text())["restore"] == []


def test_already_quiet_and_muted_apps_are_left_alone_and_never_raised(tmp_path):
    vols = FakeVolumes({"quiet.exe:1": (0.15, False), "edge.exe:2": (0.2, False), "muted.exe:3": (0.9, True)})
    duck = TvDuck(vols, FakeProbe(True), tmp_path / SAVED_FILE)

    assert duck.duck() == 0
    duck.restore()
    assert vols.calls == []


def test_percent_setting_is_the_level_and_is_kept_between_0_and_100():
    vols = FakeVolumes({"chrome.exe:1": (0.9, False)})
    TvDuck(vols, FakeProbe(True), None, percent=35).duck()
    assert level(vols, "chrome.exe:1") == 0.35
    assert TvDuck(vols, FakeProbe(True), None, percent=250).level == 1.0
    assert TvDuck(vols, FakeProbe(True), None, percent=-5).level == 0.0


def test_nothing_changes_when_nothing_plays_or_the_probe_cant_tell():
    for value in (False, None):
        vols = FakeVolumes({"chrome.exe:1": (0.9, False)})
        duck = TvDuck(vols, FakeProbe(value), None)
        assert duck.duck() == 0 and duck.restore() == 0
        assert vols.calls == []
    vols = FakeVolumes({"chrome.exe:1": (0.9, False)})
    assert TvDuck(vols, None, None).duck() == 0  # no probe handed over yet
    assert vols.calls == []


def test_switched_off_never_ducks():
    vols = FakeVolumes({"chrome.exe:1": (0.9, False)})
    duck = TvDuck(vols, FakeProbe(True), None, default_on=False)
    assert duck.duck() == 0 and vols.calls == []


def test_a_level_changed_by_hand_during_the_turn_is_not_overwritten():
    vols = FakeVolumes({"chrome.exe:1": (0.9, False), "vlc.exe:2": (0.7, False)})
    duck = TvDuck(vols, FakeProbe(True), None)
    duck.duck()
    vols.apps["chrome.exe:1"] = (0.6, False)  # Dilshan dragged the browser's slider
    vols.apps["vlc.exe:2"] = (0.2, True)  # and muted VLC

    assert duck.restore() == 0
    assert vols.apps["chrome.exe:1"] == (0.6, False) and vols.apps["vlc.exe:2"] == (0.2, True)


def test_a_second_duck_in_the_same_turn_keeps_the_first_levels():
    vols = FakeVolumes({"chrome.exe:1": (0.9, False)})
    duck = TvDuck(vols, FakeProbe(True), None)
    duck.duck()
    vols.apps["vlc.exe:2"] = (0.5, False)  # started playing during the turn
    assert duck.duck() == 1  # only the new one; chrome's 0.9 is not replaced by 0.2
    duck.restore()
    assert level(vols, "chrome.exe:1") == 0.9 and level(vols, "vlc.exe:2") == 0.5


def test_the_levels_are_saved_before_anything_is_turned_down(tmp_path):
    path = tmp_path / SAVED_FILE
    seen = []

    class Watching(FakeVolumes):
        def set(self, key, level):
            seen.append(json.loads(path.read_text())["restore"])
            super().set(key, level)

    duck = TvDuck(Watching({"chrome.exe:1": (0.9, False)}), FakeProbe(True), path)
    duck.duck()
    assert seen == [[{"app": "chrome.exe:1", "level": 0.9, "muted": False, "set": 0.2}]]
    data = json.loads(path.read_text())
    assert set(data) == {"on", "restore"}  # app names and numbers only: no audio, no text, no titles


def test_crash_mid_turn_is_put_right_at_the_next_start(tmp_path):
    path = tmp_path / SAVED_FILE
    vols = FakeVolumes({"chrome.exe:1": (0.9, False), "chrome.exe:2": (0.8, False), "vlc.exe:3": (0.7, False)})
    TvDuck(vols, FakeProbe(True), path).duck()  # then ARVEX is killed: no restore

    # After the restart the apps have new pids; Windows kept their 20%. Dilshan already turned VLC back up.
    after = FakeVolumes({"chrome.exe:41": (0.2, False), "vlc.exe:42": (0.5, False)})
    duck = TvDuck(after, FakeProbe(None), path)
    assert duck.recover() == 1
    assert level(after, "chrome.exe:41") in (0.9, 0.8) and level(after, "vlc.exe:42") == 0.5
    assert len(after.calls) == 1  # each app is put back once, even when several saved entries match it
    assert json.loads(path.read_text())["restore"] == []
    assert duck.recover() == 0
    assert TvDuck(after, FakeProbe(None), path).recover() == 0  # cleared for good


def test_recover_clears_the_file_even_when_putting_back_fails(tmp_path):
    path = tmp_path / SAVED_FILE
    TvDuck(FakeVolumes({"chrome.exe:1": (0.9, False)}), FakeProbe(True), path).duck()
    assert TvDuck(FakeVolumes(fail_list=True), None, path).recover() == 0
    assert json.loads(path.read_text())["restore"] == []


def test_com_errors_never_raise(tmp_path):
    duck = TvDuck(FakeVolumes(fail_list=True), FakeProbe(True), tmp_path / SAVED_FILE)
    assert duck.duck() == 0 and duck.restore() == 0 and duck.recover() == 0

    vols = FakeVolumes({"chrome.exe:1": (0.9, False)}, fail_set=True)
    duck = TvDuck(vols, FakeProbe(True), None)
    assert duck.duck() == 0
    assert not duck.ducked  # nothing was really turned down, so nothing is kept to put back
    vols.fail_set = False
    assert duck.restore() == 0
    assert level(vols, "chrome.exe:1") == 0.9


def test_a_corrupt_or_odd_saved_file_is_ignored(tmp_path):
    path = tmp_path / SAVED_FILE
    path.write_text("{not json")
    duck = TvDuck(FakeVolumes(), None, path, default_on=False)
    assert duck.on is False and duck.recover() == 0
    path.write_text(json.dumps({"on": "yes", "restore": [{"app": 3}, {"app": "a.exe", "level": True, "set": 0.2},
                                                       "junk"]}))
    duck = TvDuck(FakeVolumes(), None, path, default_on=True)
    assert duck.on is True and duck.recover() == 0


def test_set_on_persists_and_says_when_nothing_changed(tmp_path):
    path = tmp_path / SAVED_FILE
    duck = TvDuck(FakeVolumes(), None, path, default_on=True)
    assert duck.set_on(True) is False
    assert duck.set_on(False) is True
    assert TvDuck(FakeVolumes(), None, path, default_on=True).on is False  # the voice choice wins over the setting
    assert TvDuck(FakeVolumes(), None, path).set_on(True) is True
    assert TvDuck(FakeVolumes(), None, path, default_on=False).on is True


def test_an_unwritable_data_folder_still_works_until_restart(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    duck = TvDuck(FakeVolumes({"chrome.exe:1": (0.9, False)}), FakeProbe(True), blocker / SAVED_FILE)
    assert duck.set_on(False) is True and duck.on is False
    duck.set_on(True)
    assert duck.duck() == 1 and duck.restore() == 1


def test_duck_and_restore_run_one_at_a_time():
    entered, release = threading.Event(), threading.Event()

    class Slow(FakeVolumes):
        def set(self, key, level):
            entered.set()
            release.wait(2)
            super().set(key, level)

    vols = Slow({"chrome.exe:1": (0.9, False)})
    duck = TvDuck(vols, FakeProbe(True), None)
    ducking = threading.Thread(target=duck.duck)
    ducking.start()
    assert entered.wait(2)
    restoring = threading.Thread(target=duck.restore)
    restoring.start()
    restoring.join(0.1)
    assert restoring.is_alive()  # waits for the duck instead of reading a half-done list
    release.set()
    ducking.join(2)
    restoring.join(2)
    assert level(vols, "chrome.exe:1") == 0.9


def test_a_stuck_com_call_never_hangs_later_calls_or_the_voice_toggle(tmp_path, monkeypatch):
    monkeypatch.setattr("arvex.tvduck.LOCK_WAIT", 0.05)
    entered, release = threading.Event(), threading.Event()

    class Stuck(FakeVolumes):
        def set(self, key, level):
            entered.set()
            release.wait(5)
            super().set(key, level)

    duck = TvDuck(Stuck({"chrome.exe:1": (0.9, False)}), FakeProbe(True), tmp_path / SAVED_FILE)
    stuck = threading.Thread(target=duck.duck, daemon=True)
    stuck.start()
    try:
        assert entered.wait(2)
        results = []
        calls = [duck.duck, duck.restore, duck.recover, lambda: duck.set_on(False)]
        threads = [threading.Thread(target=lambda c=c: results.append(c()), daemon=True) for c in calls]
        for t in threads:
            t.start()
        for t in threads:
            t.join(2)
        assert not any(t.is_alive() for t in threads)  # each gave up or answered; none waits for the hang
        assert sorted(results, key=str) == [0, 0, 0, True]
        assert json.loads((tmp_path / SAVED_FILE).read_text())["on"] is False
    finally:
        release.set()
        stuck.join(2)


def test_two_sessions_of_one_app_are_each_put_back_to_their_own_level():
    vols = FakeVolumes({"chrome.exe:1": (0.8, False), "chrome.exe:1#2": (0.5, False)})
    duck = TvDuck(vols, FakeProbe(True), None)
    assert duck.duck() == 2
    assert duck.restore() == 2
    assert level(vols, "chrome.exe:1") == 0.8 and level(vols, "chrome.exe:1#2") == 0.5


def test_off_windows_there_is_nothing_to_turn_down(monkeypatch):
    monkeypatch.setattr("arvex.tvduck.sys.platform", "linux")
    assert isinstance(make_volumes(), NoSessions)
    assert NoSessions().others() == [] and NoSessions().set("x:1", 0.5) is None
