# Setting up ARVEX on Windows

This takes about 10 minutes. You need Windows 10 or 11, a microphone, speakers and an internet connection.

## Easiest: the one-click installer

1. Download the installer from the [latest release](https://github.com/arvex-arvian/ARVEX/releases/latest): `ARVEX-Setup-<version>.exe` under **Assets**. Double-click it. It installs for you only, so Windows doesn't ask for an administrator password. To check the download, compare `certutil -hashfile ARVEX-Setup-<version>.exe SHA256` (in Command Prompt, in your Downloads folder) with the code in `ARVEX-Setup-<version>.exe.sha256` next to it on the release page.
2. Paste your Anthropic API key when it asks (see step 2 below for how to get one), or leave it blank and add it later from **Start > ARVEX settings (.env)**.
3. Wait while it sets up Python and ARVEX's packages (a few minutes the first time). If Python isn't installed, it installs Python 3.12 for you with winget.
4. Tick **Start ARVEX now** and click **Finish**. Next time, use the ARVEX shortcut on the desktop or in the Start menu.

Installing a newer version over it keeps your settings (`.env`), memories and notes (`data\`). Uninstalling (Start > Uninstall ARVEX) removes the app but leaves `.env` and `data\` in `%LOCALAPPDATA%\Programs\ARVEX`; delete that folder to remove everything.

To build the installer yourself: install Inno Setup 6, then in your ARVEX folder run:

```bat
winget install -e --id JRSoftware.InnoSetup
```

```bat
python scripts\build_installer.py
```

It is saved as `build\installer\ARVEX-Setup-<version>.exe`. The steps below are the manual way, for developers.

### No internet: the offline installer

`ARVEX-Offline-Setup-<version>.exe` installs ARVEX on a PC with no internet at all. It carries Python 3.12, every package, the local brain (Ollama with `qwen2.5:3b`), the speech-to-text model (`small.en`) and the offline voice (Kokoro), about 4 GB in all. Copy it to the PC and run it like the normal installer:

- The key page is optional: ARVEX thinks with the local brain. Add a key later from **Start > ARVEX settings (.env)** to use Claude too.
- Setup needs about 9 GB free while it runs. When everything is installed it deletes its `offline` folder, so about 5 GB stays. If a step fails, the folder is kept so you can retry with `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Offline`.
- It sets `ARVEX_BACKUP_BRAIN=ollama` and skips the brain menu. Run `setup.ps1 -ChooseBrain` later to pick again.
- Ask **"ARVEX, can you work offline?"** to hear which of the brain, hearing and voice are ready.
- To prove it end to end, run `.venv\Scripts\python -m arvex.offline_check` (no mic or speakers needed). With every connection off the PC blocked, Kokoro speaks "ARVEX, what time is it", Whisper hears it back, the wake word catches it and the local brain answers. Each step prints PASS, FAIL or SKIP with what to do (#36).
- What works offline, what happens when the internet goes and what to do when it doesn't work: [OFFLINE.md](OFFLINE.md).
- It installs over the normal installer and the other way round (same app), keeping `.env`, `data\` and the models. Uninstalling works the same.
- Still online-only: meeting notes (they use the `base.en` model, which isn't bundled), Claude, Edge's neural voice and web tools.
- Windows or your antivirus may warn about a large unsigned installer. Choose **More info > Run anyway** if you built it yourself.

To build it, on a Windows PC where ARVEX already runs, with internet:

1. Download the Python 3.12 Windows installer (64-bit, `python-3.12.*-amd64.exe`, from <https://www.python.org/downloads/windows/>) and `OllamaSetup.exe` (from <https://ollama.com/download/windows>) into `build\installer\inputs`.
2. Run `ollama pull qwen2.5:3b`, and run ARVEX once so the speech-to-text model is downloaded.
3. Run:

```bat
python scripts\build_installer.py --offline
```

It is saved as `build\installer\ARVEX-Offline-Setup-<version>.exe`. Inno Setup can't fit much more than 4.2 GB in one file, so if the bundle is bigger than 4.0 GB the build stops and says so. Then build with `--offline --span`: you get the `.exe` plus `-1.bin`, `-2.bin` ... files, which must be copied together and kept in the same folder. Rebuild it with each release, so the packages and Ollama get their security fixes.

`qwen2.5:3b` uses the Qwen Research licence: fine for your own PC, but read it before sharing the offline installer with anyone (`licenses\THIRD-PARTY-OFFLINE.txt` in the ARVEX folder lists every bundled licence).

## 1. Install the tools

1. **Python 3.10 or newer (3.12 recommended)** from <https://www.python.org/downloads/>. On the first installer screen, tick **"Add python.exe to PATH"**.
2. **Git** from <https://git-scm.com/download/win> (default options are fine).
3. **Microsoft Edge WebView2** is already on Windows 10 and 11. ARVEX's face opens in its own app window, which uses it. If ARVEX says WebView2 is missing, install it from [Microsoft's WebView2 page](https://go.microsoft.com/fwlink/p/?LinkId=2124703).

## 2. Get an Anthropic API key

1. Sign in at <https://console.anthropic.com/>.
2. Go to **API keys**, create a key and copy it (it starts with `sk-ant-`).
3. Make sure the account has credit under **Billing**.

## 3. Download and set up ARVEX

Open **Command Prompt** or **PowerShell** (every command in this guide works in both) and run:

```bat
cd %USERPROFILE%\Documents
git clone https://github.com/arvex-arvian/ARVEX.git
cd ARVEX
scripts\setup.bat
```

(In PowerShell, use `cd $HOME\Documents` for the first line. You can also double-click `scripts\setup.bat` in File Explorer.)

`scripts\setup.bat` runs `scripts\setup.ps1` for you. Don't type `scripts\setup.ps1` on its own: Windows opens it in Notepad instead of running it. If you prefer to run it yourself, use `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`.

To install a specific release instead, download its **Source code (zip)** from the [Releases](https://github.com/arvex-arvian/ARVEX/releases) page, extract it, open Command Prompt in that folder (type `cmd` in File Explorer's address bar and press Enter) and run `scripts\setup.bat`. To test a release, follow [TESTING.md](TESTING.md).

This creates a private Python environment in `.venv`, installs everything, downloads ARVEX's voice that runs on this PC (about 450 MB, so it works without internet) and creates your settings file `.env`.

### Pick a brain

The first time (or whenever `.env` has no API key and no local brain yet), setup checks what this PC can run, shows one line about it, and asks:

```
Which brain should ARVEX use?
  1) Claude: online, best answers. Needs an Anthropic key.
  2) Free local brain: private, works offline. No key needed.
  3) Both: local first, Claude for hard questions.
```

Press **Enter** for the one it suggests (3 when this PC can run a local brain, otherwise 1), or type 1, 2 or 3.

- **1** opens `.env` in Notepad. Paste your key after `ANTHROPIC_API_KEY=` (line 12), save and close Notepad. You only ever type the key into Notepad; setup never shows or saves it anywhere else.
- **2** installs Ollama and the model that fits this PC (`scripts\setup-local-brain.bat`). No key needed: `--check` then shows the backup brain as OK and the missing key as a WARN.
- **3** does 2, turns on local first, then does 1.

If the local brain doesn't install, setup says so, shows how to use Claude instead and still finishes. Running setup again skips the question once a brain is set up; to pick again, run `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -ChooseBrain`. Later you can switch by voice: "ARVEX, use local first" or "stop using local first".

## See the face without an API key

Want to see ARVEX's face before you buy API credit? The demo needs no key.

1. Do steps 1 and 3 of this guide first (install Python, download ARVEX and run `scripts\setup.bat`). You can skip the API key.
2. In File Explorer, open your ARVEX folder (the one with `arvex`, `docs`, `scripts` and `web` inside).
3. Double-click **`demo.bat`** inside the `scripts` folder. Or open Command Prompt in the ARVEX folder (click the address bar, type `cmd`, press **Enter**), type `scripts\demo.bat` and press **Enter**.
4. A black window opens and, a few seconds later, the face opens full screen in ARVEX's own window.
5. Watch it: every 5 seconds it moves to the next state: idle (dim blue), listening (bright blue, "Go ahead"), thinking (amber) and speaking (the core in the face pulses).
6. Press **F** to leave full screen. To stop the demo, click the black window and press **Ctrl+C**.

The demo doesn't use the microphone, doesn't record anything and doesn't talk to Claude, so nothing leaves your PC.

## 4. Add your API key

Skip this if you added it when setup opened Notepad, or if you use only the free local brain.

```powershell
notepad .env
```

Paste your key after `ANTHROPIC_API_KEY=`, save and close. Everything else can stay as it is.

## 5. Check everything works

```powershell
.venv\Scripts\python -m arvex --check
```

You should see `[ OK ]` for Claude, the voice, your microphone(s) and speech recognition. The first run downloads the speech recognition model (about 150 MB), so give it a minute.

### Accent check (optional)

Close ARVEX, then run `.venv\Scripts\python -m arvex.accent record` and read the ~25 short commands it shows. Then run `.venv\Scripts\python -m arvex.accent check` (add `--models small.en` for a quick run, `--apply` to be asked about suggested words); it prints how many words each Whisper model got wrong and the `ARVEX_WHISPER_MODEL=` line to copy, and saves `data\accent\report.md`.
Recordings never leave this PC; delete the `data\accent` folder to remove them. Afterwards ask "how well do you hear me?".

## 6. Start ARVEX

Double-click `scripts\run.bat`, or run:

```powershell
.venv\Scripts\python -m arvex
```

The holographic face opens full screen. Then:

| To... | Do this |
| --- | --- |
| Talk | Say **"ARVEX"**, then your question (or all at once: "ARVEX, what's the time?") |
| Talk without the wake word | Press **Ctrl+Alt+A** anywhere, or click the face, or press **Space** |
| Ask a follow-up | Just keep talking within about 6 seconds of ARVEX finishing |
| Type instead | Press **Enter** on the face, type, press Enter |
| Stop ARVEX talking | Press **Esc**, or press the hotkey again |
| Start a fresh conversation | Press **C** on the face |
| Leave full screen | Press **F** (or F11) |
| Quit | Press **Ctrl+C** in the ARVEX terminal window. Closing the face alone leaves ARVEX running |

### Start options

Add these after `python -m arvex`:

| Option | What it does |
| --- | --- |
| `--check` | Test the API key, voice, microphones and speech model, then exit |
| `--list-mics` | List microphones with their numbers, then exit |
| `--no-mic` | Don't use the microphone. Type on the face instead |
| `--no-wake` | Turn the wake word off. Use the hotkey or click instead |
| `--no-browser` | Don't open the face. Go to http://127.0.0.1:8765/ yourself |
| `--windowed` | Open the face in a window instead of full screen |
| `--demo` | Show the face cycling its states, with no API key, microphone or Claude (`scripts\demo.bat` does this) |
| `--debug` | Show detailed logs |

ARVEX opens the face, and the side screens, in its own app windows: full screen, no frame, titled "ARVEX" with its icon, and sound plays without a click. Each window is a small process of its own (`python -m arvex.appwindow`), using the WebView2 part of Windows, so your normal browser is left alone. The face's saved choices live in `%USERPROFILE%\.arvex\webview`; you can delete that folder at any time. Close the face with Alt+F4 and the side screens close with it. The old `%USERPROFILE%\.arvex\browser-profile*` folders from the Edge windows aren't used any more and can be deleted.

### The ARVEX window

`scripts\run.bat` turns the window black with green text and shows an ARVEX banner. Normal lines are green, warnings yellow and errors red. A long error shows as one short red line in the window; the full details go to `logs\arvex.log` in the ARVEX folder (the last four files of about 1 MB each are kept). To turn the line colours off, set `NO_COLOR=1` before starting (the window itself stays black and green).

### Ports ARVEX uses

These ports on this PC belong to ARVEX. Other tools and scripts must not use them; give them a port outside 8765-8770.

| Port | What uses it | Setting |
| --- | --- | --- |
| 8765 | The face (`http://127.0.0.1:8765/`) | `ARVEX_PORT` |
| 8766 | The iPhone app's server | `ARVEX_PHONE_PORT` |
| 8767 | The starter (the phone's Start button, see [IPHONE.md](IPHONE.md)) | `ARVEX_STARTER_PORT` |
| 8770 | Kept free for ARVEX | |

If another program holds one, ARVEX names it instead of failing with a bind error: for the face it says *"Something else is using ARVEX's face address (8765): <name>, process <PID>. Close it and start me again."* and waits for a key (with a phone push if ntfy is set up, which says "a program" instead of the name); for the phone it starts without the iPhone app and says so once. ARVEX never closes the other program itself. The full command line of the other program is in `logs\arvex.log` (or `logs\starter.log`). Say "what's using your ports?" to hear who holds each one. A second starter closes by itself when one is already running.

## Phone alerts and watchers (optional)

To get messages on your phone ("message me ..."), urgent alerts, GitHub PR watchers and Claude Code alerts, follow [SERVICES_SETUP.md](SERVICES_SETUP.md). It says where each key comes from, what is free, and how to test by voice and in dry-run before anything real is sent.

## Use Bitwarden for passwords (optional)

ARVEX can use passwords you already keep in Bitwarden (free plan). It sees only the items in a folder named `ARVEX`.

1. Install the Bitwarden CLI: in Command Prompt, `winget install Bitwarden.CLI` (or download `bw.exe` from bitwarden.com/download and put it on your PATH).
2. Sign in once: `bw login`.
3. In Bitwarden, create a folder named exactly `ARVEX` and move the logins ARVEX may use into it.
4. Give each item exactly one target: one website address on the login (just the site, like `https://jira.example.com`), or a custom field named `arvex-binding` holding the site or the full path to an `.exe`. Not both, and not several.
5. Put `ARVEX_VAULT=bitwarden` in `.env`, and restart ARVEX.
6. Unlock with `python -m arvex vault unlock`. Type the master password when asked (it is hidden). It is typed, never spoken, and never put in a command.

The unlock lasts `ARVEX_VAULT_UNLOCK_MINUTES` (default 60) and is kept only in memory. ARVEX never changes or deletes Bitwarden items: to remove one, do it in Bitwarden. If you see "Bitwarden CLI not found", `bw` isn't on your PATH; ARVEX still starts and everything else works.

## Connect YouTube (optional)

Follow [YOUTUBE_SETUP.md](YOUTUBE_SETUP.md) once: a channel, a free Google Cloud project and a Desktop sign-in client. Then say "ARVEX, connect YouTube".

## Track Gumroad sales (optional)

"Any sales today?" needs a token that can only read your sales.

1. Log in to Gumroad and open Settings, then Advanced, then Applications.
2. Create an application (any name, such as ARVEX) and generate an access token. If Gumroad lets you choose permissions, pick `view_sales` only. ARVEX never changes anything on Gumroad, but a token that can't is safer.
3. Put it in `.env` as `GUMROAD_ACCESS_TOKEN=` followed by the token, and restart ARVEX. Never paste it in a chat or a screenshot.

Without it, ARVEX says "Gumroad isn't connected yet". Totals are fees from Gumroad's published rates (10% plus 50 cents, 30% for Discover sales), so treat them as close, not exact: refunds and payment processing fees are not taken off. "Draft replies to buyers" also needs a mail account connected to ARVEX, which isn't built yet.

## Track Apify earnings (optional)

"How much did Apify make this month?" and the autopilot's check on the 1st of each month read an export file you save from the Apify Console (#1250). Apify has no earnings API we could confirm, so `APIFY_TOKEN` is not needed for this yet; leave it blank.

1. Log in to the Apify Console and open Insights, then Analytics.
2. Export the data as CSV, covering at least the months you want to ask about.
3. Save the file in the `data\earning\apify\` folder of ARVEX (make the folder if it isn't there). Any `.csv` file name works; ARVEX reads the newest `.csv` file in that folder (other files are ignored), so save a fresh export each month and you can delete old ones. Save it after the month has ended: an export saved before then holds only part of that month, so ARVEX never calls it final and the check on the 1st waits for a newer one.

The export needs a `Date` (or `Month`) column, a `Revenue (USD)` column and a `Platform cost (USD)` column; other columns are ignored. With no export, ARVEX says "I don't have an Apify export yet; save it to data/earning/apify." and the monthly check is skipped quietly. If the file has other columns or odd values, ARVEX says "I couldn't read the Apify export" rather than guess; if it has no row for the month you asked about, it says "The Apify export has nothing for October yet; save a newer one." Nothing leaves the PC. The amount is what you keep after Apify's 20% and the platform cost, and it can move until Apify's payout invoice on the 14th of the next month, so ARVEX says "about".

## Run the autopilot unattended (optional)

The autopilot carries on the earning work while you're away (`docs/design/autopilot.md`). Use **one** laptop for it: your own, never a work laptop, kept plugged in.

1. In `.env` on that laptop only, set `ARVEX_AUTOPILOT=1`. On any other PC leave it off, or jobs run twice.
2. Double-click `scripts\install-autostart.bat`. ARVEX then starts in its own window each time you sign in. `install-autostart.bat remove` undoes it.
3. While the autopilot is on, ARVEX asks Windows not to sleep and lets go when it stops. The screens can still turn off. Nothing else changes in your power settings.
4. Set the power settings once (Settings > System > Power & battery):
   - **Screen and sleep**: "When plugged in, put my device to sleep after" = **Never**.
   - **Lid** (Control Panel > Power Options > Choose what closing the lid does): "When I close the lid" = **Do nothing** under **Plugged in**.
   - **Windows Update** (Settings > Windows Update > Advanced options > Active hours): set them to cover the hours the autopilot works, so Windows doesn't restart in the middle of a job.

5. **Restart after a crash** (optional): double-click `scripts\install-starter.bat` once. It puts the small ARVEX starter in your Startup folder and starts it now. Then sign out and back in (or restart the PC), so the starter reads `ARVEX_AUTOPILOT=1`. From then on, if ARVEX crashes and stays gone for 2 minutes, the starter opens it again: at most once every 10 minutes and 3 times a day, then it stops and sends one ntfy push.
   - It only counts a **real crash**: Python's own error, or a fatal report in `logs\crash.log` ("Fatal Python error", "Windows fatal exception: access violation"). Quitting ARVEX yourself, closing its window, "ARVEX, stop", or Windows shutting down never restarts it.
   - To see how the last run ended, open `data\lifeline.json` in Notepad: `"state"` is `running`, `quit`, `shutdown` or `crashed`.
   - Opening a second ARVEX while one runs does nothing to the first: the second stops with "Is ARVEX already running?" and leaves the first one's record alone.
   - `install-starter.bat remove` takes the starter away again.

To stop it all, say "stop the autopilot", or set `ARVEX_AUTOPILOT=0`.

## Daily backup (recommended)

`scripts/backup_repo.py` saves the whole repo (every branch, tag and commit) as one `git bundle` file in `C:\Users\<you>\ARVEX-backups`, and keeps the last 7. The work then survives even if GitHub is down or the account is locked. It saves only what is committed: `.env`, `data/` and other git-ignored files are not in it.

Try it once, in the ARVEX folder:

```bash
.venv\Scripts\python.exe scripts\backup_repo.py
```

To run it every day at 3 am, open Command Prompt in the ARVEX folder and run this once (it fills in this folder's path):

```bash
schtasks /Create /SC DAILY /ST 03:00 /TN "ARVEX backup" /TR "\"%CD%\.venv\Scripts\python.exe\" \"%CD%\scripts\backup_repo.py\""
```

Check it in Task Scheduler (task "ARVEX backup"), or run it now with `schtasks /Run /TN "ARVEX backup"`. To restore, clone from the newest file: `git clone C:\Users\<you>\ARVEX-backups\arvex-<date>.bundle ARVEX`. Options: `--dest D:\backups` for another folder, `--keep 14` to keep more.

## ARVEX's own browser (optional)

ARVEX can fill forms in a Chrome window of its own while you keep working (#893). It never presses Submit for you without asking, and never types passwords, card details, codes or CAPTCHAs.

1. Install the browser tools. In Command Prompt, in your ARVEX folder:

   ```bat
   .venv\Scripts\activate
   ```

   ```bat
   pip install -r requirements-browser.txt
   ```

2. Optional: in `.env`, list extra sites it may open, for example:

   ```
   ARVEX_BROWSER_SITES=upwork,fiverr,gumroad
   ```

3. Start ARVEX and say "open Upwork in your browser". A new Chrome window opens with its own profile (`data/chrome-profile`).
4. Sign in to your sites once in that window. ARVEX never signs in for you.

## Meetingport: ARVEX covers you on a video call (optional)

Say "ARVEX, cover me" during a Google Meet call and the meeting sees ARVEX's particle face with your mic muted; say "I'm back" (or press Ctrl+Alt+M) and it sees you again (#1473). Free: it uses the virtual camera that comes with OBS. Video never leaves your PC except as the camera Meet shows.

1. Install OBS Studio 26 or newer (free, https://obsproject.com). Open it once, click **Start Virtual Camera**, then **Stop Virtual Camera**, and close OBS. That installs the camera driver. OBS doesn't need to run after that.
2. In Command Prompt, in your ARVEX folder:

   ```bat
   .venv\Scripts\activate
   ```

   ```bat
   pip install -r requirements-meetingport.txt
   ```

3. In `.env` set `ARVEX_MEETINGPORT=true` (and `ARVEX_WEBCAM_INDEX` if your webcam isn't the first camera), then restart ARVEX. Your webcam light comes on: ARVEX holds the webcam while Meetingport is on.
4. In Meet, open **Settings > Video** and pick **OBS Virtual Camera**. You see yourself as normal. If Meet already had your real webcam open, pick the OBS camera first, then restart ARVEX.
5. Say "ARVEX, cover me". Within a second Meet shows ARVEX's face, and your mic is muted for the meeting only, so ARVEX still hears "I'm back".

pyvirtualcam is GPLv2. That's fine on your own PC, but it is kept out of `requirements.txt` and the installer, so don't ship it in anything you hand to others.

Good to know: while ARVEX's Chrome is open it listens on a local debugging port (127.0.0.1 only). Any program running as you on this PC could drive that window and its signed-in sites, so close it when you don't need it. Some sites limit automation in their terms; check before using it there.

## Troubleshooting

**No sound.** If the face shows "Bring ARVEX online", click once. Browsers block sound until you click, unless ARVEX opened them itself. Also check the Windows volume and output device.

**ARVEX doesn't hear me.** When ARVEX starts, and when you run `--check`, it listens to your microphone for one second. If it hears nothing at all (for example a muted headset, or one you're not wearing, is the Windows default), it says `isn't picking up any sound` and lists the microphones that do work, each with a line like `ARVEX_MIC_DEVICE=3`. To use one:

1. In Command Prompt in the ARVEX folder, type `notepad .env` and press **Enter**.
2. Find the line `ARVEX_MIC_DEVICE=` and change it to the line ARVEX showed, for example `ARVEX_MIC_DEVICE=3`.
3. Press **Ctrl+S** to save, and close Notepad.
4. Start ARVEX again with `scripts\run.bat`.

You can also run `.venv\Scripts\python -m arvex --list-mics`, then put the right number in `.env` as `ARVEX_MIC_DEVICE=2` (for example). Check Windows **Settings > Privacy & security > Microphone** allows desktop apps.

**The wake word triggers too often or not at all.** In `.env`, raise `ARVEX_VAD_THRESHOLD` (for example to `3.5`) in a noisy room, or lower it (to `1.8`) if ARVEX misses you. You can always use the hotkey instead, or turn the wake word off with `ARVEX_WAKE_ENABLED=false`.

**Speech recognition is slow.** Use `ARVEX_WHISPER_MODEL=tiny.en`. On a PC with an NVIDIA GPU it uses the GPU automatically when CUDA is installed. For better accuracy on a fast PC, try `small.en`.

**The hotkey does nothing.** Another app may already use Ctrl+Alt+A. Pick another, such as `ARVEX_HOTKEY=ctrl+shift+space`. If ARVEX is running as a normal user and the focused app runs as administrator, Windows blocks the hotkey there.

**"API key was rejected".** Check the key in `.env` has no spaces or quotes around it, and that your Anthropic account has credit.

**"Couldn't open http://127.0.0.1:8765/ ... Is ARVEX already running?"** Close the other ARVEX window, or set `ARVEX_PORT` to a free port outside 8765-8770 (see [Ports ARVEX uses](#ports-arvex-uses)).

**"I couldn't reach the voice service, so here's my answer in text."** The internet voice (Microsoft Edge) didn't answer, and the backup voice isn't downloaded yet. To get the backup voice, so ARVEX keeps talking next time:

1. Press **Ctrl+C** in the ARVEX window to stop it.
2. In Command Prompt in the ARVEX folder, type `.venv\Scripts\python -m arvex --download-voice` and press **Enter**.
3. Wait until you see `The backup voice is ready`.
4. Start ARVEX again with `scripts\run.bat`.

**Want a different voice?** Set `ARVEX_VOICE=en-GB-ThomasNeural` (another British male voice). Run `.venv\Scripts\edge-tts --list-voices` to see them all.

## Updating

ARVEX updates itself. Every 30 minutes it checks `main` and counts how many commits it is behind. When it is behind and has been idle for 10 minutes (not listening, thinking or speaking, and no question, job, notes or autopilot job running), it updates, restarts once by itself and is back on the idle face within 30 seconds. It never deletes, moves or overwrites your own files (for example `prototypes/…`), and it never runs `reset`, `clean`, `stash` or a forced checkout.

- **Ask:** "ARVEX, are you up to date?" answers "Up to date." or "3 updates behind." (or "I can't tell right now."). "ARVEX, update yourself" asks "Update now?" and, after your yes, runs the same safe update.
- **What it checks first:** the copy is on `main`, has no commits of its own, no edited tracked files, and none of your untracked or ignored files sit where `main` now has a file. If any of those fails it changes nothing and says why ("I can't update: one of your own folders is in the way (prototypes)."). Every attempt (from and to commit, result) is one line in `data/actions.jsonl`, and the last one is in `data/update_status.json`.
- **Dependencies** are reinstalled only when `requirements.lock` changed. If that fails, the old ones are put back, nothing moves and ARVEX starts on the commit it had.
- **Switch the automatic update off** with `ARVEX_AUTO_UPDATE=0` in `.env`. The voice commands still work.
- **The office knows:** its hourly self-check reports `behind:N` for the copy and pushes your phone when it is more than 10 commits or more than 24 hours behind, or says UNKNOWN when it can't tell. On the PC that runs the office alarm, `ARVEX_COPY` names the ARVEX folder to measure (default: the folder the alarm runs from).

**One-time step if it says a folder of yours is in the way.** An older copy has `prototypes/binance-bot` as an untracked folder, and `main` now tracks files with the same names, so git refuses to overwrite yours. ARVEX never moves it for you. Close ARVEX and move the folder out of the ARVEX folder once, for example:

```powershell
cd $HOME\Documents\ARVEX
Move-Item prototypes\binance-bot $HOME\Documents\binance-bot-mine
```

The next update then goes through, and your copy stays yours in `Documents\binance-bot-mine`.

**By hand** (the fallback, with ARVEX closed):

```powershell
cd $HOME\Documents\ARVEX
git fetch origin main
git merge --ff-only origin/main
.venv\Scripts\python -m pip install --require-hashes -r requirements.lock
.venv\Scripts\python -m arvex --download-voice
```

`--ff-only` stops without changing anything if your copy has changes of its own. The last line only downloads the backup voice if you don't have it yet.
