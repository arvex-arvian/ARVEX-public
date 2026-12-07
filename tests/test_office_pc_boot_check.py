"""boot_check.py (#1519): one line per piece, a summary, exit 0 only on all PASS, read-only. A fake reader."""

import json
import pathlib
import re
import sys
from datetime import datetime, timedelta, timezone

import pytest

from arvex.skills._office_status_boot import BOOT_CHECK_FILE, SPOKEN

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE_PC))
import boot_check as bc  # noqa: E402
import boot_pieces as bp  # noqa: E402
import boot_rules as br  # noqa: E402

BOOT = datetime(2026, 11, 21, 6, 0, tzinfo=timezone.utc)
NOW = BOOT + timedelta(minutes=9)
N_OFFICE = len(bp.pieces_for(bp.OFFICE))
SETUP = (OFFICE_PC / "install-boot.ps1").read_text(encoding="utf-8")


def good(kind, target):
    return {bp.SERVICE: "Running", bp.HTTP: 200, bp.PROCESS: True, bp.DOCKER: True,
            bp.FILE_FRESH: NOW - timedelta(minutes=1),
            bp.TASK_RUNNING: br.TaskSeen("Running", BOOT + timedelta(minutes=2), br.TASK_STILL_RUNNING),
            bp.TASK_RAN: br.TaskSeen("Ready", BOOT + timedelta(minutes=5), 0)}[kind]


class Fake:
    def __init__(self, boot=BOOT, elevated=True, **bad):
        self.boot, self.is_admin, self.bad, self.reads = boot, elevated, bad, []

    def boot_at(self):
        return self.boot

    def elevated(self):
        return self.is_admin

    def read(self, kind, target):
        self.reads.append((kind, target))
        return self.bad[target] if target in self.bad else good(kind, target)


def run(capsys, laptop="office", reader=None, extra=()):
    code = bc.main(["--laptop", laptop, *extra], reader or Fake(), NOW)
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("laptop", bp.LAPTOPS)
def test_all_pass_exits_0_with_one_line_per_piece_and_a_summary(capsys, laptop):
    code, out = run(capsys, laptop)
    pieces = bp.pieces_for(laptop)
    assert code == 0
    assert out[0] == "booted 2026-11-21 06:00 UTC, 9 min ago"
    assert out[1:-1] == [f"PASS {p.key}" for p in pieces]
    assert out[-1] == f"{len(pieces)}/{len(pieces)} pass"


def test_one_failure_exits_1_and_names_the_piece_and_reason(capsys):
    code, out = run(capsys, reader=Fake(docker=False))
    assert code == 1
    assert "FAIL docker no answer" in out and out[-1] == f"{N_OFFICE - 1}/{N_OFFICE} pass"


@pytest.mark.parametrize("task", ["ARVEX office alarm", "ARVEX merge queue"])
def test_an_office_task_that_didnt_come_back_fails_the_check(capsys, task):
    code, out = run(capsys, reader=Fake(**{task: br.TaskSeen("Ready", BOOT - timedelta(hours=1), 0)}))
    key = next(p.key for p in bp.pieces_for(bp.OFFICE) if p.target == task)
    assert code == 1 and f"FAIL {key} not run since boot" in out


def test_an_unreadable_piece_is_fail_unknown_and_exits_1(capsys):
    code, out = run(capsys, reader=Fake(**{"ARVEX delivery lead": None}))
    assert code == 1 and "FAIL delivery-lead unknown" in out


def test_without_administrator_the_runners_are_unknown_and_never_read(capsys):
    reader = Fake(elevated=False)
    code, out = run(capsys, reader=reader)
    assert code == 1
    assert "NOTE not run as administrator: the runners are unknown" in out
    assert {"FAIL runner:DILSHAN-2 unknown", "FAIL runner:DILSHAN-3 unknown"} <= set(out)
    assert not any("runner" in target for _, target in reader.reads)


def test_no_boot_time_makes_every_piece_unknown_and_saves_nothing(capsys, tmp_path):
    code, out = run(capsys, reader=Fake(boot=None), extra=("--state", str(tmp_path)))
    assert code == 1 and out[-1] == f"0/{N_OFFICE} pass"
    assert all(line.endswith(" unknown") for line in out if line.startswith(("PASS", "FAIL")))
    assert not (tmp_path / bc.STATE_FILE).exists()


def test_state_holds_keys_only(capsys, tmp_path):
    run(capsys, reader=Fake(runner3=False, **{"ARVEX HQ refresh": None}), extra=("--state", str(tmp_path)))
    state = json.loads((tmp_path / bc.STATE_FILE).read_text(encoding="utf-8"))
    assert state == {"boot_at": BOOT.isoformat(), "checked_at": NOW.isoformat(), "laptop": "office",
                     "total": N_OFFICE, "failing": ["runner:DILSHAN-3", "hq-refresh"], "unchecked": []}


def test_without_administrator_the_state_leaves_the_runners_unchecked_not_failing(capsys, tmp_path):
    code, _ = run(capsys, reader=Fake(elevated=False, docker=False), extra=("--state", str(tmp_path)))
    state = json.loads((tmp_path / bc.STATE_FILE).read_text(encoding="utf-8"))
    assert code == 1
    assert state["total"] == N_OFFICE - 2 and state["failing"] == ["docker"]
    assert state["unchecked"] == ["runner:DILSHAN-2", "runner:DILSHAN-3"]


def test_the_voice_reads_the_file_the_check_writes_and_can_say_every_piece():
    assert BOOT_CHECK_FILE == bc.STATE_FILE
    assert {p.key for p in bp.PIECES if not p.key.startswith("runner:")} <= set(SPOKEN)


def test_a_state_that_cant_be_saved_is_said_and_the_exit_still_follows_the_pieces(capsys, tmp_path):
    code, out = run(capsys, extra=("--state", str(tmp_path / "no-such-folder")))
    assert code == 0 and "NOTE could not save the result for ARVEX" in out


@pytest.mark.parametrize("out, seen", [
    ("Running|2026-11-21 06:03:00|267009", br.TaskSeen("Running", BOOT + timedelta(minutes=3), 267009)),
    ("Ready||267011", br.TaskSeen("Ready", None, 267011)),
    ("missing", br.MISSING), (None, None), ("Access is denied", None), ("Ready|garbage|0", None),
])
def test_task_output_is_parsed_or_unknown(out, seen):
    assert bc.Windows()._task(out) == seen


def _ps_list(pattern):
    return set(re.findall(r'"([^"]+)"', re.search(pattern, SETUP, re.MULTILINE).group(1)))


@pytest.mark.parametrize("laptop", bp.LAPTOPS)
def test_setup_gives_every_task_piece_a_sign_in_run(laptop):
    ran = [p for p in bp.pieces_for(laptop) if p.kind == bp.TASK_RAN]
    assert _ps_list(rf"^\s*{laptop} = @\((.*)\)\s*$") == {p.target for p in ran if not p.optional}
    assert _ps_list(r"^\$optionalTasks = @\((.*)\)\s*$") == {p.target for p in ran if p.optional}


def test_setup_checks_sc_exe_and_keeps_going_past_a_refused_piece():
    code = [line for line in SETUP.splitlines() if not line.lstrip().startswith("#")]
    sc_calls = [i for i, line in enumerate(code) if re.search(r"sc\.exe (config|failure)", line)]
    assert len(sc_calls) == 4
    for i in sc_calls:  # the exit code is read on the same line or the next
        assert "Sc-Said" in code[i] or "Sc-Said" in code[i + 1], code[i]
    assert not any('Say "changed" "gitea' in line for line in code)
    for call in ("Set-ScheduledTask", "Register-ScheduledTask -Xml", "Register-ScheduledTask -TaskName $checkTask"):
        at = next(i for i, line in enumerate(code) if call in line)
        assert any("try {" in line for line in code[max(0, at - 8):at]), call


def test_the_sign_in_check_is_not_elevated_and_undo_puts_back_only_our_tasks():
    assert "-RunLevel Highest" not in SETUP and "-RunLevel Limited" in SETUP
    assert 'if (-not (Is-Ours $key))' in SETUP


def test_runner_setup_restarts_3_times_after_a_2_minute_start_delay_and_takes_no_token():
    setup = SETUP
    join = (OFFICE_PC.parent / "gitea" / "join-runner.ps1").read_text(encoding="utf-8")
    assert "$s.RestartCount = 3" in setup and '$s.RestartInterval = "PT1M"' in setup and '"PT2M"' in setup
    assert "-RestartCount 3 " in join and "999" not in join and '$trg.Delay = "PT2M"' in join
    assert "[switch]$Undo" in setup and "boot-setup-before.json" in setup
    code = "\n".join(line for line in setup.splitlines() if not line.lstrip().startswith("#"))
    assert "token" not in code.lower() and "Restart-Computer" not in code


def test_the_reads_never_start_stop_or_change_anything():
    text = (OFFICE_PC / "boot_check.py").read_text(encoding="utf-8")
    for verb in ("Start-", "Stop-", "Set-", "Enable-", "Disable-", "Register-", "Restart-", "/Run", "/End", "Kill"):
        assert verb not in text, verb
