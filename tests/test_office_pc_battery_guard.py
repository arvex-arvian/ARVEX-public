"""Battery guard (#1655): DILSHAN slept on battery on 14 Nov with no warning. A fake battery, no real one needed."""

import importlib.util
import json
import pathlib
import sys
import types

spec = importlib.util.spec_from_file_location(
    "battery_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "battery_guard.py")
bg = importlib.util.module_from_spec(spec)
sys.modules["battery_guard"] = bg  # dataclasses look their module up by name
spec.loader.exec_module(bg)

NOW = 1_800_000_000.0


class Office:
    """One laptop: a fake battery reading, a push that can fail, runners that drain and start again."""

    def __init__(self, tmp_path, pause=True):
        self.reading = None
        self.pushed, self.log, self.calls = [], [], []
        self.push_fails = False
        self.state = tmp_path / "battery_guard_state.json"
        self.docker = tmp_path / "docker_guard_state.json"
        self.can_pause = pause

    def push(self, title, text):
        if self.push_fails:
            raise OSError("ntfy down")
        self.pushed.append(text)

    def pause(self):
        self.calls.append("drain")
        return ["DILSHAN-2", "DILSHAN-3"]

    def resume(self, names):
        self.calls.append(("undrain", tuple(names)))
        return list(names)

    def round(self, on_ac, pct, dry_run=False):
        self.reading = None if pct is None else bg.Power(on_ac, pct)
        before = len(self.pushed)
        bg.check(self.push, self.log.append, "DILSHAN", read=lambda: self.reading,
                 pause=self.pause if self.can_pause else None, resume=self.resume if self.can_pause else None,
                 state_path=self.state, dry_run=dry_run, now=NOW, docker_state=self.docker)
        return self.pushed[before:]

    def saved(self):
        return json.loads(self.state.read_text(encoding="utf-8"))


def test_plugged_in_does_nothing(tmp_path):
    office = Office(tmp_path)
    assert office.round(True, 100) == [] and office.round(True, 40) == []
    assert office.calls == [] and office.saved()["last"]["ac"] is True


def test_unplugging_pushes_once_with_the_name_and_percent(tmp_path):
    office = Office(tmp_path)
    office.round(True, 90)
    assert office.round(False, 62) == ["Plug in DILSHAN: on battery, 62%."]
    assert office.round(False, 58) == [] and office.round(False, 51) == []


def test_60_45_20_14_pushes_at_50_and_25_then_pauses(tmp_path):
    office = Office(tmp_path)
    office.round(False, 60)
    assert office.round(False, 45) == ["Plug in DILSHAN: battery at 45%."]
    assert office.round(False, 40) == []
    assert office.round(False, 20) == ["Plug in DILSHAN: battery at 20%."]
    assert office.calls == []
    [paused] = office.round(False, 14)
    assert "14%" in paused and "DILSHAN-2, DILSHAN-3 go to light mode (fewer jobs at once)" in paused
    assert office.calls == ["drain"]
    assert office.round(False, 10) == [] and office.calls == ["drain"]
    assert office.saved()["paused_by"] == "battery"


def test_replugging_resumes_its_runners_and_says_back_on_power_once(tmp_path):
    office = Office(tmp_path)
    office.round(False, 14)
    [back] = office.round(True, 15)
    assert back.startswith("DILSHAN is back on power (15%).") and "take jobs again" in back
    assert office.calls == ["drain", ("undrain", ("DILSHAN-2", "DILSHAN-3"))]
    assert office.round(True, 30) == [] and office.saved()["paused_by"] is None
    # the levels are reset: the next unplug pushes again, and so does 50%
    assert office.round(False, 70) == ["Plug in DILSHAN: on battery, 70%."]
    assert office.round(False, 50) == ["Plug in DILSHAN: battery at 50%."]


def test_back_on_power_only_after_a_battery_push_went_out(tmp_path):
    office = Office(tmp_path)
    office.push_fails = True
    office.round(False, 80)
    office.push_fails = False
    assert office.round(True, 81) == []


def test_a_first_reading_already_low_is_one_push_that_says_so(tmp_path):
    office = Office(tmp_path)
    assert office.round(False, 22) == ["Plug in DILSHAN: on battery, 22%."]
    assert office.saved()["told"] == [50, 25]
    assert office.round(False, 21) == []


def test_a_jump_past_two_levels_is_one_push(tmp_path):
    office = Office(tmp_path)
    office.round(False, 60)
    assert office.round(False, 24) == ["Plug in DILSHAN: battery at 24%."]
    assert office.round(False, 23) == []


def test_no_battery_or_unknown_values_do_nothing(tmp_path):
    office = Office(tmp_path)
    assert office.round(None, None) == [] and office.calls == []
    assert office.saved()["last"] is None
    assert bg.parse(1, 128, 255) is None  # a desktop: no system battery
    assert bg.parse(255, 8, 40) is None  # AC line unknown (some drivers while docking)
    assert bg.parse(0, 255, 40) is None and bg.parse(0, 2, 255) is None
    assert bg.parse(0, 2, 40) == bg.Power(False, 40) and bg.parse(1, 8, 99) == bg.Power(True, 99)


def test_an_unknown_reading_mid_discharge_changes_nothing(tmp_path):
    office = Office(tmp_path)
    office.round(False, 60)
    assert office.round(None, None) == []
    assert office.round(False, 59) == []  # not a second "on battery" push


def test_read_off_windows_is_no_battery_not_an_error():
    if sys.platform == "win32":
        return  # the real read is for the PC; here only the no-windll path is checked
    assert bg.read() is None


def test_ntfy_down_the_round_completes_and_the_push_is_tried_again(tmp_path):
    office = Office(tmp_path)
    office.round(False, 60)
    office.push_fails = True
    assert office.round(False, 45) == []
    assert any("push failed (OSError)" in line for line in office.log)
    assert not any("ntfy" in line.lower() for line in office.log)  # no topic or address in the log
    office.push_fails = False
    assert office.round(False, 44) == ["Plug in DILSHAN: battery at 44%."]


def test_a_failed_push_at_15_keeps_the_pause_and_does_not_drain_twice(tmp_path):
    office = Office(tmp_path)
    office.round(False, 20)
    office.push_fails = True
    office.round(False, 14)
    assert office.calls == ["drain"] and office.saved()["paused_by"] == "battery"
    office.push_fails = False
    [again] = office.round(False, 13)
    assert "13%" in again and "still paused" in again and office.calls == ["drain"]


def test_a_crash_inside_is_logged_and_never_raised(tmp_path):
    def broken():
        raise RuntimeError("driver")

    log = []
    assert bg.check(lambda t, m: None, log.append, "DILSHAN", read=broken, state_path=tmp_path / "s.json") == []
    assert log == ["battery guard skipped: RuntimeError"]


def test_without_a_pause_helper_15_percent_pushes_pausing_needed(tmp_path):
    office = Office(tmp_path, pause=False)
    office.round(False, 20)
    [needed] = office.round(False, 14)
    assert "Pausing needed" in needed and "still taking jobs" in needed
    assert office.saved().get("paused_by") is None
    assert office.round(True, 30)[0].startswith("DILSHAN is back on power")


def test_a_pause_that_drains_nothing_says_so(tmp_path):
    office = Office(tmp_path)
    office.pause = lambda: []
    office.round(False, 20)
    [failed] = office.round(False, 14)
    assert "could not be paused" in failed and office.saved().get("paused_by") is None


def test_a_planned_docker_pause_is_never_undone(tmp_path):
    office = Office(tmp_path)
    office.round(False, 14)
    office.docker.write_text('{"paused_by": "plan", "since": 1, "runners": ["DILSHAN-2"]}', encoding="utf-8")
    [back] = office.round(True, 20)
    assert "stay paused" in back and office.calls == ["drain"]
    assert office.saved()["paused_by"] == "battery"
    assert office.round(True, 25) == []  # quiet while it waits
    office.docker.write_text("{}", encoding="utf-8")  # Dilshan resumed his pause
    assert office.round(True, 30) == []  # resumed quietly, only logged
    assert office.calls[-1] == ("undrain", ("DILSHAN-2", "DILSHAN-3")) and office.saved()["paused_by"] is None


def test_a_pause_left_from_before_a_sleep_is_resumed_on_wake(tmp_path):
    office = Office(tmp_path)
    office.state.write_text(json.dumps({"on_battery": True, "told": [50, 25, 15], "paused_by": "battery",
                                        "runners": ["DILSHAN-2"]}), encoding="utf-8")
    [back] = office.round(True, 5)
    assert "back on power" in back and office.calls == [("undrain", ("DILSHAN-2",))]


def test_a_resume_helper_taken_away_while_drained_says_start_them_by_hand(tmp_path):
    office = Office(tmp_path)
    office.round(False, 14)
    office.resume = None
    office.can_pause = False
    [back] = office.round(True, 20)
    assert "Start runners DILSHAN-2, DILSHAN-3 by hand" in back and office.saved()["paused_by"] is None


def test_a_failed_start_them_by_hand_push_keeps_the_runners_and_is_sent_next_round(tmp_path):
    office = Office(tmp_path)
    office.round(False, 14)
    office.resume = None
    office.can_pause = False
    office.push_fails = True
    assert office.round(True, 20) == []
    assert office.saved()["paused_by"] == "battery" and office.saved()["runners"] == ["DILSHAN-2", "DILSHAN-3"]
    office.push_fails = False
    [back] = office.round(True, 21)
    assert "back on power" in back and "Start runners DILSHAN-2, DILSHAN-3 by hand" in back
    assert office.saved()["paused_by"] is None


def test_a_runner_that_would_not_start_is_tried_again(tmp_path):
    office = Office(tmp_path)
    office.round(False, 14)
    office.resume = lambda names: ["DILSHAN-2"]
    [back] = office.round(True, 20)
    assert "DILSHAN-3 could not be started" in back
    assert office.saved()["paused_by"] == "battery" and office.saved()["runners"] == ["DILSHAN-3"]
    office.resume = lambda names: list(names)
    office.round(True, 21)
    assert office.saved()["paused_by"] is None


def load_delivery_lead():
    sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
    dl_spec = importlib.util.spec_from_file_location(
        "delivery_lead", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "delivery_lead.py")
    dl = importlib.util.module_from_spec(dl_spec)
    dl_spec.loader.exec_module(dl)
    return dl


def test_the_delivery_lead_drains_both_runners_through_light_mode_or_has_no_pause(monkeypatch):
    dl = load_delivery_lead()
    monkeypatch.setitem(sys.modules, "gentle_runner", None)  # not copied to the PC yet (#1617)
    assert dl.runner_drain() == (None, None)
    drained = []
    gentle = types.SimpleNamespace(drain=lambda names: drained.append(names) or names, undrain=lambda names: names)
    monkeypatch.setitem(sys.modules, "gentle_runner", gentle)
    monkeypatch.setitem(sys.modules, "docker_guard", types.SimpleNamespace(TASKS={"DILSHAN-2": "a", "DILSHAN-3": "b"}))
    pause, resume = dl.runner_drain()
    assert pause() == ["DILSHAN-2", "DILSHAN-3"] and resume is gentle.undrain


def test_the_real_gentle_runner_gives_the_battery_guard_a_drain_that_does_not_wait(monkeypatch, tmp_path):
    # #2289 PR 2b: gentle_runner.py now has the non-blocking drain/undrain, so runner_drain is no longer (None, None)
    real_spec = importlib.util.spec_from_file_location(
        "gentle_runner", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "gentle_runner.py")
    real = importlib.util.module_from_spec(real_spec)
    real_spec.loader.exec_module(real)
    dl = load_delivery_lead()
    monkeypatch.setitem(sys.modules, "gentle_runner", real)
    monkeypatch.setitem(sys.modules, "docker_guard", types.SimpleNamespace(TASKS={"DILSHAN-2": "a", "DILSHAN-3": "b"}))
    ram = sys.modules["runner_mode_async"]
    started = []
    monkeypatch.setattr(real, "STATE", tmp_path / "light_mode_state.json")
    monkeypatch.setattr(ram, "LOG", tmp_path / "mode.log")
    monkeypatch.setattr(ram.runner_pause, "runners_may_run", lambda: (True, ""))
    monkeypatch.setattr(ram.subprocess, "Popen", lambda cmd, **kw: started.append(cmd[2:]))
    monkeypatch.setattr(ram, "time", types.SimpleNamespace(time=lambda: NOW))  # Friday 7pm Melbourne: full allowed
    pause, resume = dl.runner_drain()
    assert (pause, resume) != (None, None)
    office = Office(tmp_path)
    bg.check(office.push, office.log.append, "DILSHAN", read=lambda: bg.Power(False, 14), pause=pause, resume=resume,
             state_path=office.state, now=NOW, docker_state=office.docker)
    assert started == [["light", "--capacity", "3", "--runners", "DILSHAN-2,DILSHAN-3"]]
    assert office.saved()["paused_by"] == "battery" and office.saved()["runners"] == ["DILSHAN-2", "DILSHAN-3"]
    bg.check(office.push, office.log.append, "DILSHAN", read=lambda: bg.Power(True, 20), pause=pause, resume=resume,
             state_path=office.state, now=NOW + 60, docker_state=office.docker)
    assert started[1] == ["full", "--capacity", "10", "--runners", "DILSHAN-2,DILSHAN-3"]
    assert office.saved()["paused_by"] is None
    assert not any("skipped" in line or "failed" in line for line in office.log)


def test_the_delivery_lead_push_says_whether_it_went_out(monkeypatch):
    dl = load_delivery_lead()
    def notify(returncode):  # notify.py as a process that answers at once (#2080: push waits with a timeout)
        return lambda *a, **k: types.SimpleNamespace(wait=lambda timeout: returncode)

    monkeypatch.setattr(dl.subprocess, "Popen", notify(1))
    assert dl.push("t", "m") is False
    monkeypatch.setattr(dl.subprocess, "Popen", notify(0))
    assert dl.push("t", "m") is True


def test_dry_run_says_what_it_would_do_and_changes_nothing(tmp_path):
    office = Office(tmp_path)
    office.round(False, 20)
    before = office.state.read_text(encoding="utf-8")
    lines = bg.check(office.push, office.log.append, "DILSHAN", read=lambda: bg.Power(False, 14), pause=office.pause,
                     state_path=office.state, dry_run=True, now=NOW)
    assert lines[0] == "reading: Power(on_ac=False, percent=14)"
    assert lines[1].startswith("would pause: Plug in DILSHAN: battery at 14%")
    assert office.calls == [] and office.pushed == ["Plug in DILSHAN: on battery, 20%."]
    assert office.state.read_text(encoding="utf-8") == before


def test_start_them_by_hand_is_pushed_even_when_the_battery_push_never_went_out(tmp_path):
    office = Office(tmp_path)
    office.push_fails = True
    assert office.round(False, 14) == []  # drained, but the push failed: on_battery is rolled back, paused_by kept
    assert office.saved()["paused_by"] == "battery" and not office.saved().get("on_battery")
    office.push_fails = False
    office.resume = None
    office.can_pause = False
    [back] = office.round(True, 20)
    assert back == "DILSHAN: Start runners DILSHAN-2, DILSHAN-3 by hand."


def test_runners_that_could_not_be_started_are_pushed_even_without_a_battery_push(tmp_path):
    office = Office(tmp_path)
    office.state.write_text(json.dumps({"on_battery": False, "told": [], "paused_by": "battery",
                                        "runners": ["DILSHAN-2", "DILSHAN-3"]}), encoding="utf-8")
    office.resume = lambda names: ["DILSHAN-2"]
    [back] = office.round(True, 30)
    assert "DILSHAN-3 could not be started" in back and "back on power" not in back
    assert office.round(True, 31) == []  # said once for this set, not every retry round
    assert office.saved()["runners"] == ["DILSHAN-3"]
