# Bring ARVEX back on a new laptop

For the day every device is lost. You need: a Windows 10 or 11 laptop, the ARVEX Google account, and your
**backup password**.

**Your backup password** lives in your password manager or on paper, nowhere else: never in Google Drive, the
repo, an email or a chat. Without it nobody can open the backups, not even you. Turn on 2-step sign-in for the
Google account, because the backups sit there.

## 1. Get ready (10 minutes)

1. Sign in to Windows and connect to the internet.
2. Install **Tailscale** (tailscale.com/download) and sign in with your Tailscale account. Gitea needs it.
   In the Tailscale admin page remove the lost PC, then rename this laptop to the lost PC's name. Gitea, git and
   the runners use that name; without it they point at a machine that is gone.
3. In a browser open drive.google.com with the ARVEX account, folder `ARVEX-backups`, then `restore-kit`.
   Download all eight files (`RESTORE-ARVEX.bat`, `restore.ps1`, `restore-helpers.ps1`, `backup_private.py`,
   `backup_common.py`, `backup_night.py`, `backup_restore.py`, `RESTORE.md`) into one folder, for example
   `Downloads\restore-kit`. If Drive gives you a `.zip`, right-click it, **Extract All**, and use the extracted
   folder: run from inside the zip, the `.bat` can't find `restore.ps1` and its helper files.

## 2. Restore (one double-click)

1. Double-click `RESTORE-ARVEX.bat`. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.
2. It installs what's missing (Git, Python, age, rclone). Say **Yes** if Windows asks.
3. Your browser opens: sign in with the ARVEX Google account and click **Allow** (read-only access).
4. It downloads the newest good night and asks: `Enter passphrase`. Type your backup password and press **Enter**.
   Nothing shows while you type.
5. It puts back Gitea (code, issues, pull requests), `C:\gitea\secrets`, the office tools, ARVEX's code, `.env`,
   `data\` and Claude Code's memory. If any of them is already on this laptop it asks first and keeps a `.bak` copy.
6. Windows asks "Allow changes?" for the Gitea service: click **Yes**.
7. It runs the ARVEX check and starts ARVEX. If the check shows `[FAIL]`, fix that line and double-click
   `ARVEX\scripts\run.bat`.

Safe to run again if anything stops halfway. A different night: `RESTORE-ARVEX.bat -Day 2026-11-05`.

## 3. Sign in again by hand (can't be backed up)

- [ ] **Backups:** in the ARVEX folder run `powershell -ExecutionPolicy Bypass -File scripts\gitea\backup-setup.ps1`,
      answer **N** (keep the key) and type your backup password once.
- [ ] **Runners:** in Gitea, Site administration, Actions, Runners: delete the old ones, then on each laptop run
      `scripts\gitea\join-runner.ps1` (docs/gitea.md, "Add a laptop as a runner").
- [ ] **Phone:** pair the iPhone again (docs/IPHONE.md).
- [ ] **Claude Code:** run `claude` once and sign in; for the office, a new `CLAUDE_CODE_OAUTH_TOKEN` in the
      repo's Actions secrets.
- [ ] **YouTube** (Windows Credential Manager), **Gumroad, Fiverr, Upwork**: sign in again in ARVEX's browser.
- [ ] **Tailscale** on the phone and other laptops, if they were lost too.

## 4. Practice (monthly drill)

On any PC: `RESTORE-ARVEX.bat -Drill D:\drill` (an empty folder). It restores into that folder only, never touches
the live ARVEX or Gitea, prints the repos, issues and data files restored against what the backup recorded, runs the
ARVEX check there, and ends with `DRILL PASS` or `DRILL FAIL: <reason>`. Then it deletes the copy (add `-Keep` to look;
a kept copy holds your secrets in plain text, so delete the folder when you are done).

## After the first good encrypted night

Nights before #1030 still have an unencrypted `gitea-dump-*.zip` on Drive. Once a night with `.age` files exists
**and** a drill passed, delete those old files for good (the normal delete only moves them to the Drive trash):
`C:\gitea\tools\rclone.exe --config C:\gitea\secrets\rclone.conf delete gdrive:ARVEX-backups --include "*.zip" --include "*.bundle" --drive-use-trash=false`
