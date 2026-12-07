## Office pushes: the thread link and the sent log (#2306)

Every office push (`notify.py`, `heartbeat.py`, `office_alarm.py`, `usage_watch.py`, `platform_safety.py` and the backup's `backup-push.ps1`) goes out through `scripts/office-pc/office_push.py` or its PowerShell twin. **Owner: the integrations-engineer.**

- **Tapping opens the office thread.** The push carries ntfy's `Click` header with `ARVEX_OFFICE_THREAD_URL` from `.env`. Blank, or not an `https://` link, sends it without one.
- **What was sent: `C:\gitea\log\ntfy-sent.log`.** One line per push that went out: local time, sender, title and message (cut to 500 characters, line breaks shown as ` / `). Never the topic, a token or the link. When Dilshan asks "what was that alert?" in the thread, read the last lines of this file. A line that can't be written is lost; the push still goes. A failed push writes no line.
- **Copies.** `office_push.py` sits next to `notify.py` and `state_file.py` in `C:\gitea\office-tools` and next to `heartbeat.py` on PRIVATE; copy it there with them after a merge. The PC copies in `C:\gitea` (`backup.ps1` and the `backup-push.ps1` it dot-sources) are updated by hand. PRIVATE has no `C:\gitea\log`, so its heartbeat pushes are only in `heartbeat_watch_state.log`.

