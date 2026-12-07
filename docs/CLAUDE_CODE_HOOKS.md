# Claude Code alerts (hooks)

ARVEX can tell you when a Claude Code session on this PC finishes ("Your Claude Code job in ARVEX has finished") or stops to ask something ("Claude Code needs your answer in ARVEX"). If you are away, the alert goes to your phone like any other.

## How it works

Claude Code runs `scripts/claude_hook.py` on its `Stop` and `Notification` events. The script posts **only** the event name and the folder name to `http://127.0.0.1:<ARVEX_PORT>/api/claude-code/hook`. It never sends the message, Claude Code's reply or the transcript, and the server refuses a request with anything else in it.

- The request needs the header `X-ARVEX-Hook-Token`. ARVEX makes the token on first start and keeps it in `data/claude_hook_token` (git-ignored). Set `ARVEX_CLAUDE_HOOK_TOKEN` in `.env` to use your own. The token is never logged, spoken, or put in Claude Code's settings.
- A request from a web page (it has an `Origin` header) is refused.
- The same alert for the same folder within 30 seconds is announced once.
- The script times out after 2 seconds and always exits 0 with no output, so Claude Code is never blocked or broken, even when ARVEX is off.

## Installing the hooks

Add this to `%USERPROFILE%\.claude\settings.json` (merge it with any hooks you already have), with your own paths:

```json
{
  "hooks": {
    "Stop": [{"hooks": [{"type": "command", "async": true, "timeout": 5,
      "command": "\"C:\\path\\to\\ARVEX\\.venv\\Scripts\\python.exe\" \"C:\\path\\to\\ARVEX\\scripts\\claude_hook.py\""}]}],
    "Notification": [{"matcher": "permission_prompt|idle_prompt|elicitation_dialog",
      "hooks": [{"type": "command", "async": true, "timeout": 5,
      "command": "\"C:\\path\\to\\ARVEX\\.venv\\Scripts\\python.exe\" \"C:\\path\\to\\ARVEX\\scripts\\claude_hook.py\""}]}]
  }
}
```

`async: true` means Claude Code never waits for ARVEX. The matcher limits alerts to "Claude Code needs you" notifications. You can also run `scripts\install-claude-hooks.ps1` (PowerShell 7). It shows the change, asks first, backs up your settings file and merges the two hooks, and running it twice adds nothing twice. `-Remove` takes out only ARVEX's hooks. It has not been run on Windows yet, so check `settings.json` after the first run.

## Turning it off

Say "stop telling me about Claude Code" (and "turn Claude Code alerts on" to get them back). The choice survives a restart. To remove the hooks, delete the two entries from `settings.json`.
