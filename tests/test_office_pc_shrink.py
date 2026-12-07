"""Shrink and restore after a shrink (#1650): no real Docker, diskpart, UAC, schtasks or tasklist, and a fake clock."""

import importlib.util
import pathlib
import sys

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # shrink.py imports the other two by name
    spec.loader.exec_module(module)
    return module


dg = load_module("docker_guard")
rs = load_module("restore_after_shrink")
sh = load_module("shrink")

RUNNERS = ["DILSHAN-2", "DILSHAN-3"]


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Office:
    """Docker, the runner tasks, the pushes and the log, all fake."""

    def __init__(self, docker_after=0, launch_ok=True):
        self.clock = Clock()
        self.pushed, self.logs, self.tasks, self.launched = [], [], [], 0
        self.docker_after, self.launch_ok = docker_after, launch_ok  # Docker answers this many seconds after launch

    def look(self):
        return "ok" if self.launched and self.clock() >= self.docker_after else "slow"

    def launch(self):
        self.launched += self.launch_ok
        return self.launch_ok

    def task(self, action, name):
        self.tasks.append((action, name))
        return True

    def push(self, title, msg):
        self.pushed.append(msg)

    def steps(self):
        return {"look": self.look, "run_task": self.task, "launch_docker": self.launch}

    def restore(self):
        return rs.restore(self.push, self.logs.append, clock=self.clock, sleep=self.clock.sleep, **self.steps())

    def started(self):
        runner = {task: name for name, task in dg.TASKS.items()}
        return [runner[task] for action, task in self.tasks if action == "/Run"]


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "STATE", tmp_path / "docker_guard_state.json")
    monkeypatch.setattr(rs, "CLAIM", tmp_path / "shrink_restore.claim")
    monkeypatch.setattr(sh, "RESTORE_LOG", tmp_path / "restore_after_shrink.log")
    monkeypatch.setattr(sh.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(sh, "VHDX", tmp_path / "docker_data.vhdx")  # LOCALAPPDATA is not set off Windows
    monkeypatch.setattr(sh, "DISKPART_LOG", tmp_path / "shrink_diskpart.log")
    monkeypatch.setattr(sh, "diskpart_pid", lambda: None)  # no real tasklist: no earlier diskpart runs
    return tmp_path


def planned_pause():
    dg.save({"paused_by": "plan", "since": 0, "runners": RUNNERS})


class Commands:
    """docker, wsl and the elevated diskpart. None is a command that hung past its timeout."""

    def __init__(self, docker=0, wsl=0, diskpart=0):
        self.codes = {"docker": docker, "wsl": wsl, "powershell": diskpart}
        self.ran = []

    def __call__(self, cmd, timeout):
        self.ran.append(cmd[0])
        return self.codes[cmd[0]]


def spawned(calls):
    return lambda cmd, **kw: calls.append((cmd, kw))


def run_shrink(office, commands, spawns=None, restore_now=None):
    return sh.shrink(log=office.logs.append, pause=planned_pause, run_cmd=commands,
                     spawn=spawned([] if spawns is None else spawns), wait=lambda: None,
                     restore_now=restore_now or office.restore)


def test_a_hung_docker_and_a_declined_uac_still_restore_everything_with_one_push():
    office, commands = Office(docker_after=45), Commands(docker=None, diskpart=sh.CANCELLED)
    assert run_shrink(office, commands) is False
    assert commands.ran == ["docker", "wsl", "powershell"]  # the hang didn't stop the shrink, so nothing was skipped
    assert office.launched == 1 and dg.load() == {} and office.started() == RUNNERS
    assert len(office.pushed) == 1 and office.pushed[0].startswith("Docker works. Runners DILSHAN-2, DILSHAN-3 started")
    assert any("declined at the UAC prompt" in m for m in office.logs)
    # the detached restore comes later and finds the claim: still one push
    assert rs.main(["--after", "4242"], office.push, office.logs.append, is_running=lambda **k: False,
                   clock=office.clock, sleep=office.clock.sleep, **office.steps()) == "already"
    assert len(office.pushed) == 1 and office.started() == RUNNERS


def test_wsl_that_does_not_shut_down_skips_diskpart_and_still_restores():
    office, commands = Office(), Commands(docker=None, wsl=None)
    with pytest.raises(sh.ShrinkError):
        run_shrink(office, commands)
    assert "powershell" not in commands.ran and dg.load() == {} and office.started() == RUNNERS
    assert len(office.pushed) == 1


def test_a_session_that_dies_after_the_docker_stop_is_restored_by_the_detached_entry_point():
    class Killed(BaseException):
        pass

    def session_ends():
        raise Killed  # the process is gone: its own finally restores nothing

    office, commands, spawns = Office(), Commands(), []
    with pytest.raises(Killed):
        run_shrink(office, commands, spawns, restore_now=session_ends)
    assert office.pushed == [] and dg.load()["paused_by"] == "plan"
    cmd = spawns[0][0]
    assert cmd[1].endswith("restore_after_shrink.py") and cmd[2:] == ["--after", str(sh.os.getpid())]
    alive = iter([True, True, False])  # the dead shrink process takes two polls to go
    assert rs.main(cmd[2:], office.push, office.logs.append,
                   is_running=lambda image=None, pid=None: next(alive) if pid else False,
                   clock=office.clock, sleep=office.clock.sleep, **office.steps()) == "restored"
    assert dg.load() == {} and office.started() == RUNNERS and len(office.pushed) == 1


def test_no_detached_restore_means_nothing_is_stopped():
    office, commands = Office(), Commands()

    def refuse(cmd, **kw):
        raise OSError("no")

    paused = []
    assert sh.shrink(log=office.logs.append, pause=lambda: paused.append(1), run_cmd=commands, spawn=refuse,
                     wait=lambda: None, restore_now=office.restore) is False
    assert not paused and commands.ran == [] and office.pushed == []


def test_the_detached_restore_falls_back_when_the_session_forbids_breakaway(monkeypatch):
    monkeypatch.setattr(sh, "BREAKAWAY", 0x1000000)
    calls = []

    def spawn(cmd, **kw):
        calls.append(kw["creationflags"])
        if kw["creationflags"] & 0x1000000:
            raise PermissionError("access denied")

    assert sh.start_restore(lambda m: None, spawn) is True
    assert calls == [sh.DETACHED | 0x1000000, sh.DETACHED]


def test_a_new_shrink_clears_the_last_claim():
    rs.CLAIM.write_text("", encoding="utf-8")
    office = Office()
    run_shrink(office, Commands())
    assert len(office.pushed) == 1


def test_restore_waits_for_diskpart_to_end():
    clock, polls = Clock(), iter([True, True, True, False])
    assert rs.wait_for_shrink(None, [].append, lambda image=None, pid=None: next(polls), clock, clock.sleep) is True
    assert clock() == 3 * rs.POLL


def test_restore_gives_up_waiting_after_25_minutes_and_restores_anyway():
    office, logs = Office(), []
    assert rs.main([], office.push, logs.append, is_running=lambda image=None, pid=None: True,
                   clock=office.clock, sleep=office.clock.sleep, **office.steps()) == "restored"
    assert any("still running after 25 minutes" in m for m in logs)
    assert dg.load() == {} or not dg.STATE.exists()
    assert office.started() == RUNNERS and len(office.pushed) == 1
    assert rs.WAIT_MAX <= office.clock() < rs.WAIT_MAX + rs.DOCKER_WAIT + 2 * rs.POLL


def test_a_docker_that_never_answers_still_starts_the_runners_and_says_so():
    planned_pause()
    office = Office(docker_after=10 ** 9)
    assert office.restore() == "restored"
    assert office.started() == RUNNERS and dg.load() == {}
    assert office.pushed[0].startswith("Docker was started but doesn't answer yet")


def test_docker_desktop_that_cannot_be_launched_is_pushed():
    planned_pause()
    office = Office(launch_ok=False)
    office.restore()
    assert "Docker Desktop could not be started: start it by hand" in office.pushed[0]
    assert office.clock() == 0  # no 5 minute wait for a Docker that was never started


def test_a_pause_that_cannot_be_cleared_says_so(monkeypatch):
    planned_pause()
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    office = Office()
    office.restore()
    assert "could not be cleared" in office.pushed[0] and office.started() == RUNNERS


def test_a_guard_pause_is_left_to_the_docker_guard():
    dg.save({"paused_by": "guard", "since": 0, "runners": ["DILSHAN-2"]})
    office = Office()
    office.restore()
    assert dg.load()["paused_by"] == "guard" and office.started() == ["DILSHAN-2"]


def test_the_diskpart_command_reports_a_declined_prompt_as_cancelled(files):
    cmd = sh.diskpart_command(files / "it's.txt")
    assert cmd[0] == "powershell" and "-Verb RunAs" in cmd[-1] and "-ErrorAction Stop" in cmd[-1]
    assert f"catch {{ exit {sh.CANCELLED} }}" in cmd[-1] and "it''s.txt" in cmd[-1]


@pytest.mark.parametrize("stdout, expected", [
    ('"diskpart.exe","5120","Console","1","8,000 K"\r\n', True),
    ("INFO: No tasks are running which match the specified criteria.\r\n", False),
])
def test_running_reads_tasklist(monkeypatch, stdout, expected):
    monkeypatch.setattr(rs.subprocess, "run", lambda *a, **k: rs.subprocess.CompletedProcess(a, 0, stdout, ""))
    assert rs.running(image="diskpart.exe") is expected


def test_a_hung_tasklist_counts_as_still_running(monkeypatch):
    # #1652 review: a wrong "ended" starts Docker mid-compact; a wrong "running" only waits for the deadline
    def hang(*a, **k):
        raise rs.subprocess.TimeoutExpired("tasklist", 30)

    monkeypatch.setattr(rs.subprocess, "run", hang)
    assert rs.running(pid=5120) is True


def test_a_failing_tasklist_counts_as_still_running(monkeypatch):
    monkeypatch.setattr(rs.subprocess, "run", lambda *a, **k: rs.subprocess.CompletedProcess(a, 1, "", "ERROR"))
    assert rs.running(image="diskpart.exe") is True


def test_a_slow_shrink_is_not_restored_while_diskpart_still_runs():
    # #1652 review: pause() waits 20 minutes for jobs, so diskpart only starts then and still runs at minute 25.
    # The detached restore must wait for the whole shrink, not start Docker on a disk being compacted.
    office = Office()
    diskpart = (20 * 60, 32 * 60)  # from minute 20 to minute 32
    shrink_ends = 33 * 60

    def is_running(image=None, pid=None):
        if pid:
            return office.clock() < shrink_ends
        return diskpart[0] <= office.clock() < diskpart[1]

    def look():
        assert office.clock() >= shrink_ends, "Docker was looked at while the shrink was still running"
        return office.look()

    assert rs.main(["--after", "4242"], office.push, office.logs.append, is_running=is_running, clock=office.clock,
                   sleep=office.clock.sleep, look=look, run_task=office.task, launch_docker=office.launch) == "restored"
    assert office.clock() >= shrink_ends and not any("still running after" in m for m in office.logs)
    assert office.started() == RUNNERS and len(office.pushed) == 1


def test_diskpart_gets_its_own_25_minutes_after_the_shrink_ends():
    clock, logs = Clock(), []

    def is_running(image=None, pid=None):
        return clock() < 40 * 60 if pid else True  # the shrink ends at minute 40, diskpart hangs

    assert rs.wait_for_shrink(4242, logs.append, is_running, clock, clock.sleep) is False
    assert 40 * 60 + rs.WAIT_MAX <= clock() < 40 * 60 + rs.WAIT_MAX + 2 * rs.POLL
    assert logs == ["RESTORE diskpart still running after 25 minutes; going on anyway"]


def test_a_shrink_that_never_ends_is_given_up_on_after_every_step_could_have_run():
    clock, logs = Clock(), []
    assert rs.SHRINK_MAX >= dg.WAIT_IDLE + 2 * sh.STOP_TIMEOUT + 2 * rs.WAIT_MAX
    assert rs.wait_for_shrink(4242, logs.append, lambda image=None, pid=None: bool(pid), clock, clock.sleep) is False
    assert rs.SHRINK_MAX <= clock() < rs.SHRINK_MAX + 2 * rs.POLL
    assert len(logs) == 1 and "the shrink still running" in logs[0]


def test_no_localappdata_means_nothing_is_stopped(monkeypatch):
    # security review: no hard-coded profile path; without LOCALAPPDATA there is no disk to compact
    monkeypatch.setattr(sh, "VHDX", None)
    office, commands, spawns, paused = Office(), Commands(), [], []
    assert sh.shrink(log=office.logs.append, pause=lambda: paused.append(1), run_cmd=commands,
                     spawn=spawned(spawns), wait=lambda: None, restore_now=office.restore) is False
    assert not paused and not spawns and commands.ran == [] and office.pushed == []
    assert any("LOCALAPPDATA" in m for m in office.logs)


def test_the_diskpart_script_has_a_random_name_and_is_removed(files):
    # security review: a fixed name in %TEMP% could be rewritten before the elevated diskpart reads it
    seen = []

    def run_cmd(cmd, timeout):
        script = pathlib.Path(cmd[-1].split('/s "')[1].split('"')[0].replace("''", "'"))
        seen.append((script, script.read_text(encoding="utf-8")))
        return 0

    assert sh.compact([].append, run_cmd, files / "docker_data.vhdx") is True
    script, text = seen[0]
    assert script.name != "arvex-shrink-diskpart.txt" and "compact vdisk" in text
    assert not script.exists()
    assert sh.compact([].append, lambda cmd, timeout: None, files / "docker_data.vhdx") is False
    assert list(files.glob("arvex-shrink-*")) == []


# #1645: a frozen diskpart, a clickable diskpart window and a diskpart error nobody could read

FIND_DISKPART = sh.diskpart_pid  # the real one; the fixture swaps the module's copy out


def test_an_earlier_diskpart_stops_the_shrink_before_anything_is_stopped():
    # 18 Nov: a diskpart frozen since the night before still held the disk, so the next attach failed
    office, commands, spawns, paused = Office(), Commands(), [], []
    rs.CLAIM.write_text("", encoding="utf-8")
    assert sh.shrink(log=office.logs.append, pause=lambda: paused.append(1), run_cmd=commands,
                     spawn=spawned(spawns), wait=lambda: None, restore_now=office.restore,
                     find_diskpart=lambda: "47760") is False
    assert not paused and not spawns and commands.ran == [] and office.pushed == []
    assert rs.CLAIM.exists()  # the last restore's claim is untouched too
    assert office.logs == ["SHRINK an earlier diskpart is still running (pid 47760); close it or reboot first"]


def test_a_tasklist_that_fails_stops_the_shrink_too():
    # a wrong "none running" would stop Docker for a compact that can't attach
    office, commands, spawns, paused = Office(), Commands(), [], []
    assert sh.shrink(log=office.logs.append, pause=lambda: paused.append(1), run_cmd=commands,
                     spawn=spawned(spawns), wait=lambda: None, restore_now=office.restore,
                     find_diskpart=lambda: "unknown") is False
    assert not paused and not spawns and commands.ran == [] and office.pushed == []
    assert office.logs == ["SHRINK could not check for an earlier diskpart (tasklist failed); nothing was stopped"]


@pytest.mark.parametrize("result, expected", [
    (sh.subprocess.CompletedProcess([], 0, '"diskpart.exe","47760","Console","1","8,000 K"\r\n', ""), "47760"),
    (sh.subprocess.CompletedProcess([], 0, "INFO: No tasks are running which match the specified criteria.\r\n", ""),
     None),
    (sh.subprocess.CompletedProcess([], 1, "", "ERROR"), "unknown"),
    (sh.subprocess.TimeoutExpired("tasklist", 30), "unknown"),
])
def test_finding_an_earlier_diskpart_reads_tasklist_and_a_failing_tasklist_is_not_safe(result, expected):
    def run_tasklist(cmd, **kw):
        assert cmd[:3] == ["tasklist", "/FI", "IMAGENAME eq diskpart.exe"]
        if isinstance(result, Exception):
            raise result
        return result

    assert FIND_DISKPART(run_tasklist) == expected


def test_diskpart_runs_in_a_hidden_window_and_appends_its_output_to_the_log(files):
    # 17 Nov: a click in diskpart's console turned on QuickEdit select mode and froze it
    cmd = sh.diskpart_command(files / "it's a.txt", files / "my log's.log")[-1]
    assert "-Verb RunAs" in cmd and "-WindowStyle Hidden" in cmd and "-FilePath cmd.exe" in cmd
    assert '/s /c "diskpart /s "' in cmd and "it''s a.txt" in cmd
    assert f'>> "{files}' in cmd and "my log''s.log\" 2>&1\"'" in cmd


def test_a_diskpart_error_names_its_log_and_the_log_gets_a_timestamp_line(files):
    # 18 Nov: diskpart exited 0x80070057 and only its exit code was logged
    logs, seen = [], []

    def run_cmd(cmd, timeout):
        seen.append(cmd[-1])
        return -2147024809

    assert sh.compact(logs.append, run_cmd, files / "docker_data.vhdx") is False
    assert logs[0] == "SHRINK diskpart started, waiting for UAC Yes"
    assert logs[1] == ("SHRINK diskpart failed (exit -2147024809, 0x80070057), see shrink_diskpart.log; "
                       "the disk was not compacted")
    assert f'>> "{sh.DISKPART_LOG}" 2>&1' in seen[0]
    text = sh.DISKPART_LOG.read_text(encoding="utf-8")
    assert text.startswith("== ") and text.endswith(f"compact {files / 'docker_data.vhdx'}\n")
    sh.compact([].append, run_cmd, files / "docker_data.vhdx")
    assert sh.DISKPART_LOG.read_text(encoding="utf-8").startswith(text)  # appended, not overwritten


def test_a_log_that_cannot_be_written_still_compacts_and_says_so(files, monkeypatch):
    monkeypatch.setattr(sh, "DISKPART_LOG", files / "no such dir" / "shrink_diskpart.log")
    logs, seen = [], []
    assert sh.compact(logs.append, lambda cmd, timeout: seen.append(cmd[-1]) or 0, files / "docker_data.vhdx")
    assert "could not write shrink_diskpart.log" in logs[0] and ">>" not in seen[0]


def test_the_started_line_comes_before_a_hang_so_a_hang_is_not_read_as_no_yes():
    logs = []
    assert sh.compact(logs.append, lambda cmd, timeout: None) is False
    assert logs == ["SHRINK diskpart started, waiting for UAC Yes",
                    "SHRINK diskpart hung past 25 minutes; the disk was not compacted"]


def test_no_docker_container_prune_anywhere_in_the_office_scripts():
    # Dilshan's stopped workrepo containers live on this PC and must survive
    for path in OFFICE.glob("*.py"):
        assert "container prune" not in path.read_text(encoding="utf-8"), path.name


def test_the_restore_enables_the_runner_tasks_the_pause_disabled_before_it_starts_them():
    """#1687: pause disables the tasks, so a restore that only ran /Run would leave the office stopped."""
    office = Office()
    planned_pause()
    assert office.restore() == "restored" and office.started() == RUNNERS
    assert office.tasks == [("/ENABLE", "ARVEX runner 2"), ("/ENABLE", "ARVEX runner 3"),
                            ("/Run", "ARVEX runner 2"), ("/Run", "ARVEX runner 3")]
