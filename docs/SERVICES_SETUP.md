# Phone alerts and watchers: setting up outside services

Everything here is optional. Do the main [Windows setup](SETUP_WINDOWS.md) first. Each service below says where to get its key, which `.env` lines to fill, whether it costs anything, and how to test it by voice. Test in [dry-run](#test-without-sending-anything-dry-run) first if you like.

Edit your settings with `notepad .env` in the ARVEX folder, then restart ARVEX. Every name below is already listed (empty) in `.env.example`.

| Service | What it does | Free? |
| --- | --- | --- |
| [Telegram](#telegram-message-me) | "message me ..." sends a text to your phone | Free |
| [ntfy](#ntfy-urgent-alerts) | Alerts to your phone, repeated until you tap "Got it" | Free tier on ntfy.sh (*check* current limits) |
| [GitHub](#github-pr-watchers-read-only) | "tell me when PR 42's checks finish" | Token is free |
| [Claude Code hooks](#claude-code-alerts) | Tells you when a Claude Code session finishes | Local, no account |
| [Google / Microsoft](#google-and-microsoft) | YouTube sign-in only. Email and calendar are not connected yet | Not applicable |

## Security notes

- Keys go in `.env` only, never anywhere else. `.env` is git-ignored, so it is not uploaded.
- Never paste a token into a chat, an issue, a pull request or a screenshot. If you did, revoke it and make a new one.
- Treat the ntfy topic like a password: anyone who knows it can read your alerts.

## Telegram ("message me")

**Free?** Telegram and bots are free (*check* Telegram's current terms).

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, and follow the questions. It replies with a token that looks like `123456789:ABC...`.
2. Open a chat with your new bot and send it any message (for example "hi"). A bot can't write to you until you write first.
3. Find your chat id: in Telegram, message **@userinfobot**, which replies with your numeric id. (Or, in a browser, open `https://api.telegram.org/bot<TOKEN>/getUpdates` with your own token and look for `"chat":{"id":...}`. Don't share that page.)
4. Put both in `.env`:

   ```
   TELEGRAM_BOT_TOKEN=123456789:ABC...
   TELEGRAM_CHAT_ID=123456789
   ```

5. Restart ARVEX.

ARVEX only sends to that one chat and never reads Telegram.

**Voice test:** say "ARVEX, send me a test message". ("message me: test" works too.) ARVEX says "Sent to your phone." and your phone shows "Test message from ARVEX. Telegram is working."

If it isn't set up, ARVEX says: "Telegram isn't set up yet. Add the bot token and chat id to .env." If it says "I couldn't reach Telegram.", check the token, that you messaged the bot first, and your internet.

## ntfy (urgent alerts)

**Free?** ntfy.sh has a free tier with message limits (*check* [ntfy.sh](https://ntfy.sh) for the current ones). You can also run your own server.

1. Install the **ntfy** app on your phone (App Store or Google Play).
2. Choose a topic name: long and random, letters, digits, `-` and `_` only, **60 characters or fewer**. Something like `arvex-your-own-random-topic` (make your own; ARVEX warns about topics shorter than 20 characters on ntfy.sh).
3. In the app, subscribe to that topic.
4. Put it in `.env`:

   ```
   ARVEX_NTFY_TOPIC=arvex-your-own-random-topic
   ```

5. Optional: `ARVEX_NTFY_URL=` is for your own ntfy server (blank means ntfy.sh; it must start with `https://`). `ARVEX_NTFY_TOKEN=` is an access token if you protect the topic on ntfy.
6. Restart ARVEX.

**The "-ack" topic.** Urgent alerts repeat until you tap "Got it", sit down at the PC or say "I've seen it". "Got it" posts to a second topic, `<your topic>-ack`, with no token (a token on the button would be readable by anyone who can read the topic). If you lock your topics down on ntfy, keep `<topic>-ack` open for anonymous writes. A topic longer than 60 characters leaves no room for `-ack`, so there is no "Got it" button.

**Voice test:** say "ARVEX, send me a test alert". ARVEX says "Test alert sent." and your phone shows "Test alert from ARVEX. ntfy is working." If it isn't set up, ARVEX says: "ntfy isn't set up yet."

## Test without sending anything (dry-run)

Dry-run covers Telegram and ntfy: ARVEX goes through the motions and sends nothing.

1. In `.env`, set `ARVEX_ALERTS_DRY_RUN=true` and restart ARVEX.
2. Say a test command, for example "send me a test message" or "send me a test alert".
3. Open `logs\arvex.log` in the ARVEX folder and look for a line like `dry run: would send 44 characters via telegram` (or `via ntfy`). **That log line is the real check.** For ntfy, ARVEX still *says* "Test alert sent.", so the spoken reply proves nothing. (For Telegram it says "Dry run: I would have sent that, but nothing left the PC.")
4. Set `ARVEX_ALERTS_DRY_RUN=false` and restart ARVEX, or nothing will ever reach your phone.

## GitHub (PR watchers, read-only)

**Free?** A GitHub token is free.

1. On GitHub, open **Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token**.
2. Give it a name such as `arvex-read-only` and a short expiry.
3. Under **Repository access**, choose **Only select repositories** and pick the one repository you want watched.
4. Under **Permissions**, allow only what the watcher reads, all as **Read-only**: Pull requests, Checks (if offered), Commit statuses and Metadata. Leave everything else at "No access".
5. Generate the token, copy it, and put it in `.env`:

   ```
   GITHUB_TOKEN=github_pat_...
   ARVEX_GITHUB_REPO=owner/name
   ```

6. Restart ARVEX.

ARVEX only makes read requests to `api.github.com`. If checks return a 403, don't swap in a classic `repo` token: it can write. See `GITHUB_TOKEN` in [CONFIGURATION.md](CONFIGURATION.md).

**Voice test:** pick a PR that already finished its checks and say "ARVEX, tell me when PR 42's checks finish" (use its number). Without a token ARVEX says it has no GitHub access.

## Claude Code alerts

**Free?** Local only: a small script on this PC posts to ARVEX on `127.0.0.1`. No account, and nothing leaves the PC.

ARVEX can tell you when a Claude Code session finishes or stops to ask you something, and sends it to your phone if you are away. Claude Code runs `scripts\claude_hook.py` on its Stop and Notification events. The script sends only the event name and folder name. `ARVEX_CLAUDE_HOOK_TOKEN` is optional: ARVEX makes its own token on first start.

The install steps are in [CLAUDE_CODE_HOOKS.md](CLAUDE_CODE_HOOKS.md); follow them there.

**Voice commands:** "stop telling me about Claude Code" and "turn Claude Code alerts on".

## Google and Microsoft

- **Google:** the only thing connected today is the YouTube sign-in. Follow [YOUTUBE_SETUP.md](YOUTUBE_SETUP.md), then say "ARVEX, connect YouTube". It is free (*check* Google's current quotas).
- **Email and calendar (Gmail, Google Calendar, Microsoft):** **not connected yet.** No code reads a mail or calendar key, so there is nothing to set up. It is only a design note for now ([design/email-calendar.md](design/email-calendar.md)). Don't put mail keys in `.env`; nothing uses them.

**Voice test:** for YouTube, see the last steps of [YOUTUBE_SETUP.md](YOUTUBE_SETUP.md).
