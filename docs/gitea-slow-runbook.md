# Gitea slow at 12 slots: owner runbook (#1903)

On 21 Nov, 12 of 24 failed jobs were Gitea timeouts or refused calls. The burn guard now counts those apart (#1918).
This runbook is for the cause. **Every step is owner-run (Dilshan, on DILSHAN, in a quiet window). The office never
runs these, and no PR does.** Do them in order; after any step you can re-measure (step 7) and stop if Gitea is fast.

Goal: Gitea API p95 under 5 s at 12 slots. Measure with `python scripts\office-pc\gitea_p95.py` (about 20 read-only
calls, prints PASS or FAIL, no token in the output). Paths below are the usual ones in `C:\gitea`; check yours.

## Before step 0: measure the baseline (owner-run, read-only)
While the office is still at full load and Gitea is running, run `gitea_p95.py` and write down the number. Later steps
pause the runners and stop Gitea, so this is the only time it shows the real load. **Undo:** nothing changes.

## 0. Get a quiet window (owner-run)
Pause the runners first, so no job fails while Gitea is down (see "Stopping Docker on DILSHAN" in [gitea.md](gitea.md)):
`python C:\gitea\office-tools\docker_guard.py pause`.
**Undo:** `python C:\gitea\office-tools\docker_guard.py resume`.

## 1. Back up the database (owner-run)
Stop the `gitea` service, then copy `C:\gitea\data\gitea.db`, `gitea.db-wal` and `gitea.db-shm` together into a dated
folder such as `C:\gitea\backups\pre-slow-fix-<date>`. Check the copy's size matches. Do not go on without it.
**Undo:** nothing changes yet; delete the folder when you no longer need it. The nightly backup ([RESTORE.md](RESTORE.md))
is a second copy, not a replacement for this one.

## 2. Check the WAL and checkpoints (owner-run, read-only)
Gitea is stopped here, so do not measure now. Look at the size of `gitea.db-wal` (the speed guard alerts over 300 MB)
and of `gitea.db` (over 2 GB on 21 Nov). A WAL that stays large means checkpoints are falling behind.
**Undo:** nothing changes.

## 3. VACUUM in the quiet window (owner-run)
With Gitea stopped and step 1 done: `sqlite3 C:\gitea\data\gitea.db "PRAGMA wal_checkpoint(TRUNCATE);"`, check that
`gitea.db-wal` is now small, then `sqlite3 C:\gitea\data\gitea.db "VACUUM;"`. It needs free disk space of about the
size of the database. Start Gitea again.
**Undo:** stop Gitea, put the step 1 copies back (all three files together), start Gitea.

## 4. Raise the queue and database timeouts (owner-run)
In `C:\gitea\custom\conf\app.ini`, one change at a time, after copying the file to `app.ini.bak`:
- `[database]` `SQLITE_TIMEOUT` (try 5000 ms) so a busy write waits instead of failing.
- `[queue]` `LENGTH` and `WORKERS`, if the Gitea log says a queue is full.
- `[server]` `READ_TIMEOUT` / `WRITE_TIMEOUT`, if long calls are cut off.

Check Gitea's configuration cheat sheet for the exact names in your version. Restart the `gitea` service.
**Undo:** put `app.ini.bak` back and restart the `gitea` service.

## 5. Prune old action logs and artifacts (owner-run)
In `app.ini` `[actions]` set log and artifact retention (if your Gitea version has it), or delete old runs in Site
administration, Actions. Pruned logs and artifacts do not come back except from backup, so take a fresh step 1 copy
first and start with the oldest.
**Undo:** restore the step 1 copy (this also brings back anything newer that was lost); for settings, put `app.ini.bak` back.

## 6. Start everything again (owner-run)
Start the `gitea` service, then `python C:\gitea\office-tools\docker_guard.py resume`.
**Undo:** stop the service and pause again, as in step 0.

## 7. Re-measure (owner-run)
Run `python scripts\office-pc\gitea_p95.py` again while the office is at full load. PASS (p95 at or under 5 s) means
done. If it still fails, say so on #1903: lowering the 12 slots is the next thing to look at.
**Undo:** nothing changes.

## WAL push arrived (owner-run, #2357)
The push "Gitea's write log is too big" means `C:\gitea\data\gitea.db-wal` passed 500 MB and every Gitea call is slow
(1.9 GB on 2 Dec: 40 to 75 s a call, 402 failed jobs). The 2am backup normally empties it each night, while Gitea is
stopped for the dump (`checkpoint: WAL ... MB before, 0 MB after` in `C:\gitea\log\backup-<day>.log`). To fix it now:
1. Pause the runners, as in step 0, so no job fails while Gitea is down.
2. In an admin PowerShell window: `Stop-Service gitea`.
3. Run the checkpoint of step 3 (only that line, no VACUUM needed): `sqlite3 C:\gitea\data\gitea.db "PRAGMA wal_checkpoint(TRUNCATE);"`,
   and check that `gitea.db-wal` is now small.
4. `Start-Service gitea`, then resume the runners as in step 6.

In a hurry, `Restart-Service gitea` in an admin window alone usually shrinks it too. The push comes once; the next one
only after the file was back under 500 MB. If it keeps coming back during the day, Gitea's own checkpoint settings
need a look (your call, not the office's).
**Undo:** nothing to undo: the checkpoint only moves the log's writes into `gitea.db`.

## About `gitea_p95.py`
- **Owner:** devops-engineer (#1903). It is run by hand, by Dilshan; nothing schedules it.
- **Gitea down:** it prints a FAIL line and exits 1 (2 if the token file can't be read). No trace.
- **At 10x the load:** it is still 20 sequential GETs per run, so it adds next to nothing; a slow Gitea shows as a higher p95.
- **Who notices:** whoever runs it sees the output and the exit code. If it stops working, the number stops coming.
