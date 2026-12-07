"""#1570 item 2: Gitea and HQ before the job runners. office-priority.ps1 is PowerShell (no PowerShell in CI), so these
read it, like test_gitea_watchdog.py: the three groups, the only calls that change anything, -WhatIf and -Undo."""

import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "gitea" / "office-priority.ps1"


def code() -> str:
    lines = SCRIPT.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if line.strip() and not line.lstrip().startswith("#"))


def function(name: str) -> str:
    text = code()
    start = text.index(f"function {name}")
    end = text.find("\nfunction ", start + 1)
    return text[start:end if end > 0 else len(text)]


def test_it_has_whatif_undo_and_install_switches():
    assert re.search(r"^param\(\[switch\]\$WhatIf, \[switch\]\$Undo, \[switch\]\$Install\)$", code(), re.M)
    assert "[CmdletBinding" not in code()  # else -WhatIf would be PowerShell's own, not this switch


def test_the_three_groups_and_their_classes():
    text = code()
    assert '$Up, $Down = "AboveNormal", "BelowNormal"' in text
    assert re.findall(r'^Set-Group "(\w+)" \$(\w+)$', text, re.M) == [("gitea", "Up"), ("hq", "Up"), ("runner", "Down")]
    find = function("Find-Group")
    assert "Win32_Service -Filter \"Name='gitea'\"" in find
    # HQ: the python listening on 8770 and its python launcher with serve.py in its command line, never ARVEX's pythonw
    assert "$HqPort = 8770" in code() and "Get-NetTCPConnection -LocalPort $HqPort -State Listen" in find
    assert 'if (-not $p -or $p.Name -notlike "python*") { continue }' in find
    assert '$up.Name -like "python*" -and $up.CommandLine -like "*serve.py*"' in find
    assert "Name like '%act_runner%' or Name like '%gitea-runner%'" in find  # as runner_windows.find_pid


def test_task_priorities_are_3_for_hq_and_7_for_runners():
    text = code()
    assert "$WebPriority, $RunnerPriority = 3, 7" in text
    assert 'foreach ($t in @($tasks.web)) { Set-TaskPriority $t $WebPriority }' in text
    assert 'foreach ($t in @($tasks.runners)) { Set-TaskPriority $t $RunnerPriority }' in text
    assert function("Is-Ours").count('$name -eq $WebTask -or $name -like "ARVEX runner*"') == 1


def test_it_never_stops_kills_or_restarts_anything():
    text = code()
    for banned in ["Stop-Process", "Restart-Service", "Stop-Service", "Start-Service", "taskkill", "Stop-ScheduledTask",
                   "Start-ScheduledTask", "Disable-ScheduledTask", ".Kill(", "vmmem", "Invoke-Expression", "wsl"]:
        assert banned.lower() not in text.lower(), banned
    assert not re.search(r'"(High|RealTime|Realtime)"', text)


def test_every_change_goes_through_a_whatif_guard():
    text = code()
    assert text.count(".PriorityClass = ") == 1 and text.count("Set-ScheduledTask") == 1
    for name, same, change in [
        ("Set-Class", "if ($old -eq $want)", "$p.PriorityClass = $want"),
        ("Set-TaskPriority", "if ($t.Settings.Priority -eq $want)", "$now | Set-ScheduledTask"),
    ]:
        body = function(name)
        guard = body.index('if ($WhatIf) { Say "whatif" $line; return }')
        assert body.index(same) < guard < body.index(change), name  # twice is "ok:"; -WhatIf returns before a change
    task = function("Set-TaskPriority")
    assert task.index("if ($WhatIf)") < task.index('Set-Content -Encoding UTF8 "$BeforeFile.tmp"')
    assert "if (-not $WhatIf) { $script:Lines | Set-Content -Encoding UTF8 $LastFile }" in text
    assert 'if ($WhatIf) { Say "whatif" "task \'$TaskName\' removed" } else {' in text
    assert "if (-not $WhatIf -and -not $script:Failed -and (Test-Path $BeforeFile)) {" in text


def test_the_saved_priorities_are_written_whole_or_not_at_all():
    task = function("Set-TaskPriority")
    # lesson 26: a cut-off write would leave a broken file that fails every later run and -Undo
    assert task.count("Set-Content") == 1 and "Set-Content -Encoding UTF8 $BeforeFile" not in task
    write = task.index('Set-Content -Encoding UTF8 "$BeforeFile.tmp"')
    assert write < task.index('Move-Item -Force "$BeforeFile.tmp" $BeforeFile')


def test_the_task_is_read_again_just_before_its_priority_is_written():
    # lesson 30: writing back the task read at the start would re-enable one another guard disabled meanwhile
    task = function("Set-TaskPriority")
    fresh = task.index('$now = Get-ScheduledTask -TaskName $t.TaskName -TaskPath "\\"')
    assert fresh < task.index("$now.Settings.Priority = $want") < task.index("$now | Set-ScheduledTask")
    assert "$t.Settings.Priority = " not in task and "$t | Set-ScheduledTask" not in task


def test_undo_keeps_the_saved_priorities_when_a_restore_failed():
    say = function("Say")
    assert 'if ($what -eq "failed") { $script:Failed = $true }' in say
    assert code().index("$script:Failed = $false") < code().index("function Say")
    undo = code()[code().index("if ($Undo) {"):code().index("if ($Install) {")]
    assert undo.index("Set-TaskPriority $t $old") < undo.index("-not $script:Failed") < undo.index("Rename-Item")


def test_a_missing_process_or_task_is_one_line_and_the_run_goes_on():
    text = code()
    assert 'if (-not $ids) { Say "missing" "$group (no process running)"; return }' in text
    assert 'if (-not $p) { Say "missing" "$group pid=$procId (ended)"; return }' in text
    assert "if (-not $web) { Say \"missing\" \"task '$WebTask'\" }" in text
    assert 'catch { Say "failed" "${group}: can\'t list its processes' in text
    assert 'try { $p.PriorityClass = $want; Say "changed" $line } catch { Say "failed"' in text


def test_undo_removes_the_repeat_task_first_and_sets_everything_back():
    undo = code()[code().index("if ($Undo) {"):code().index("if ($Install) {")]
    assert undo.index("Unregister-ScheduledTask -TaskName $TaskName") < undo.index('Set-Group $g "Normal"')
    assert 'foreach ($g in @("gitea", "hq", "runner")) { Set-Group $g "Normal" }' in undo
    assert "$old -lt 4 -or $old -gt 10" in undo  # a saved value never raises a task above Normal
    assert undo.rstrip().endswith("exit 0\n}")  # -Undo never falls through to the apply pass


def test_install_runs_from_the_admin_only_folder_every_10_minutes_as_system():
    text = code()
    assert '$Tools = "C:\\gitea\\office-tools"' in text
    assert 'if (-not $WhatIf -and $PSScriptRoot -ne $Tools)' in text
    install = text[text.index("if ($Install) {"):text.index('Set-Group "gitea" $Up')]
    assert install.index("Assert-AdminOnly @($Tools, $self)") < install.index("Register-ScheduledTask")
    assert "-RepetitionInterval (New-TimeSpan -Minutes 10)" in install
    assert '-User "SYSTEM" -RunLevel Highest' in install and "-MultipleInstances IgnoreNew" in install
    assert 'if ($Install -and ($WhatIf -or $Undo))' in text
    assert re.findall(r"Register-ScheduledTask -TaskName (\$\w+)", text) == ["$TaskName"]
    assert re.findall(r"Unregister-ScheduledTask -TaskName (\$\w+)", text) == ["$TaskName"]


def test_it_needs_administrator():
    assert "WindowsBuiltInRole]::Administrator)) { Write-Error" in code()
