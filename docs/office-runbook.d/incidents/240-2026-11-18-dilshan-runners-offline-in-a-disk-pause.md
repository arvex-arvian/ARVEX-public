### Both DILSHAN runners red as offline during a disk pause (2026-11-18)

- **Looked like**: at 4:35pm the runner guard showed `offline:DILSHAN-2` and `offline:DILSHAN-3` in the same minute (#1703, #1704). The alarm did not restart either task.
- **Cause**: most likely a Docker guard pause for low disk, not an outage. The 18 Nov daily report says DILSHAN was paused from about 10am because C: was low, and that it would likely pause again. A gentle_runner drain takes one runner at a time, so it doesn't explain both. The pause disabled both tasks but listed only the runners it managed to stop, and the runner guard counted only listed runners as paused, so a runner that was already down showed red after 10 minutes. The alarm holds every runner during a pause, so it stayed quiet. **Unconfirmed**: `docker_guard_state.json`, the alarm log and `data\office_restarts.json` on DILSHAN were not readable from the build machine.
- **Fix now**: `python C:\gitea\office-tools\docker_guard.py status`. If a pause is on, free C: and let the guard resume. If not, `schtasks /Run /TN "ARVEX runner 2"` (and `"ARVEX runner 3"`).
- **Prevention**: a Docker guard pause holds both DILSHAN runners in the runner guard, as in the alarm, and the guard reads the `.bak` on a full disk (#2312). A gentle_runner drain counts as paused (#1716). A runner that is down with no pause is still red within 10 minutes.

