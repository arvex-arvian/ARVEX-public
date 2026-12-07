## The iPhone app

Setup steps for beginners: [IPHONE.md](IPHONE.md).

| Setting | Meaning |
| --- | --- |
| `ARVEX_PHONE` | `on` starts the iPhone app's server. Off by default. |
| `ARVEX_PHONE_PORT` | Its port, on `127.0.0.1` only. Default `8766`. Point `tailscale serve --bg <port>` at the same number. |
| `ARVEX_PHONE_HOST` | The PC's own Tailscale name (for example `my-pc.tail1234.ts.net`). Recommended. When set, the iPhone app and the starter answer only that name (plus `127.0.0.1` and `localhost` on the PC), so a page on someone else's `*.ts.net` site can't reach them (#1404). Blank (the default) accepts any `*.ts.net` name and logs a warning at start. When set, the "Short ready" push and "show me the preview" also carry a link to the Short's preview page (#1052); blank leaves the link out. |
| `ARVEX_MEETINGS` | `off` turns off "when am I free?" and the 10-minute meeting warnings (#88). On by default. "Stop warning me about meetings" turns just the warnings off, remembered in `data/meetings.json`. |
| `ARVEX_WORK_START`, `ARVEX_WORK_END` | The hours "when am I free?" looks at, as whole hours. Defaults `9` and `18`. |
| `ARVEX_BRIEFING` | `off` turns off the morning briefing ("good morning", "brief me", #91). On by default. It uses `ARVEX_CITY` for the weather. |
| `ARVEX_PUSH_CONTACT` | Contact for Apple's push service, as `mailto:you@example.com` or an `https://` address. Blank uses a placeholder, which Apple accepts. Phone alerts (Web Push, #112) need no other setting: the key pair is made on first run in `data/vapid_private.pem` (git-ignored, never logged or sent to the phone). Alerts carry only "ARVEX has an update" or "ARVEX needs your attention", never the alert text. `ARVEX_ALERTS_DRY_RUN` also covers them. Turn them off with "turn phone alerts off" (kept across restarts) |
| `ARVEX_STARTER_PORT` | Port of the always-on starter that lets the iPhone app start ARVEX when it's closed (`scripts\install-starter.bat`), on `127.0.0.1` only. Default `8767`. Run `install-starter.bat` again after changing it. |
| `ARVEX_FILE_ROOTS` | Folders ARVEX may search for files, separated by `;` (like `PATH`). Blank = Desktop, Documents and Downloads. Only local drive folders count; UNC paths, missing folders and folders inside another root are dropped. |
| `ARVEX_FILE_SEARCH` | `off` turns file search off. On by default. |
| `ARVEX_VAULT` | `windows` (Credential Manager) or `bitwarden`. Anything else logs one line and uses `windows`. For Bitwarden, see "Use Bitwarden for passwords" in [SETUP_WINDOWS.md](SETUP_WINDOWS.md). |
| `ARVEX_VAULT_UNLOCK_MINUTES` | Minutes a Bitwarden unlock lasts (default 60). After that, or on "lock the vault", the session key is gone and you type the master password again. |
| `ARVEX_FILE_READ` | `off` stops ARVEX reading file text (and sending it to Claude) while search stays on. On by default. Only `.txt`, `.md`, `.pdf` and `.docx` inside the allowed folders, the first ~30,000 characters. |
| `ARVEX_FILE_CHANGES` | `off` removes moving, copying, renaming, new folders and delete (#80). On by default. They only act on a file from the latest search, only inside the allowed folders, never overwrite, ask first, and delete only sends to the Recycle Bin after "yes, do it". |

Paired phones are kept in `data/phones.json` (hashes of their tokens only; git-ignored).

