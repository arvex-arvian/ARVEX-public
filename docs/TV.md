# ARVEX on your TV

Put the ARVEX face on your Hisense TV (65U6QAU, VIDAA) in about 10 minutes, and move it there and back by voice. To Windows the TV is just one more screen, so you don't need any extra apps.

## What you need

- The TV and the ARVEX PC in the same room.
- **Either** an HDMI cable from the PC to the TV (best: sharp 4K and no lag), **or** the PC and the TV on the same Wi-Fi (Miracast, no cable).
- ARVEX set up and working on the PC ([SETUP_WINDOWS.md](SETUP_WINDOWS.md)).

Connect the TV **before** you start ARVEX. ARVEX reads your screens when it starts, so it doesn't see a TV you plug in later until you restart it.

## Path A: HDMI cable (best)

1. Plug one end of the HDMI cable into the PC and the other into a free HDMI port on the TV. Note the port number printed next to it (HDMI 1, HDMI 2...).
2. On the TV remote, press the **Input** (or Source) button and pick that HDMI port.
3. On the PC, press **Win+P** and pick **Extend**. Don't pick Duplicate: with Duplicate, Windows shows the same picture twice and ARVEX can't put the face on the TV alone.
4. Open **Settings > System > Display**. The TV is now one of the numbered boxes. Note its number (see "Find the TV's number" below).

## Path B: wireless (Miracast)

1. Turn on the TV and make sure it's on the same Wi-Fi as the PC.
2. On the PC, press **Win+K** and pick the TV from the list.
3. When it connects, click **Change projection mode** (or press Win+P) and pick **Extend**.
4. Open **Settings > System > Display** and note the TV's number.

Wireless is often less sharp than HDMI and can lag a little behind the voice. Use the HDMI cable when you can.

## Find the TV's number

- In **Settings > System > Display**, click **Identify**. A big number shows on each screen for a few seconds. The one on the TV is its number.
- Or, in the ARVEX folder, run:

  ```bat
  .venv\Scripts\python -m arvex --list-monitors
  ```

  It lists each screen with its number, size and place. The TV is usually the biggest one, often 3840 x 2160.

If the numbers ARVEX lists don't match the ones Settings shows, set `ARVEX_SCREEN_NUMBERS` in `.env` so they do. See [CONFIGURATION.md](CONFIGURATION.md) for how.

## Move the face by voice

Start ARVEX (`scripts\run.bat`), then say, with your TV's number (here, 3):

| Say | What happens |
| --- | --- |
| "Arvex, move to screen 3" | The face opens on the TV |
| "Arvex, move to screen 2" | The face goes back to screen 2 (use your usual screen's number) |
| "Arvex, which screen are you on?" | "I'm on screen 3." |
| "Arvex, single screen" | Only the face shows: the other screens, the TV too, don't get ARVEX's black side windows |
| "Arvex, use all screens" | The black side windows come back on the other screens |
| "Arvex, close all screens" | Closes every ARVEX window, the face too. ARVEX keeps listening, and "Arvex" opens them again |

ARVEX remembers your choice in `data/screens.json`, so next time it starts on the same screen. If the TV isn't connected then, the face opens on your main display instead.

Prefer a setting? Put `ARVEX_FACE_SCREEN=3` in `.env` to start on the TV. A spoken "move to screen N" wins over this setting. All the words are in [VOICE_COMMANDS.md](VOICE_COMMANDS.md).

## Sound

ARVEX's voice plays on whatever Windows uses for sound.

- **Keep it on the PC speakers:** click the speaker icon on the taskbar, then the arrow next to the volume, and pick your PC speakers.
- **Send it to the TV:** pick the TV there instead (with HDMI it's usually called "Hisense" or the graphics card's audio). Miracast sends sound to the TV by itself.

Two things to know:

- **The TV can wake ARVEX by mistake.** A show that says something like "Arvex", or anyone talking while ARVEX answers, can start or cut off a turn. If that happens, keep ARVEX's voice on the PC speakers, turn the TV down, or say "Arvex, turn interruptions off".
- **Talk to ARVEX through the PC microphone or the iPhone app** ([IPHONE.md](IPHONE.md)). The microphone in the TV remote only works with the TV's own VIDAA assistant, not with ARVEX.

## If something goes wrong

| Problem | Try this |
| --- | --- |
| The TV shows "No signal" or no picture | Press **Input** on the remote and pick the HDMI port the cable is in. Check the cable is pushed in at both ends. On the PC press **Win+P** and pick **Extend** |
| The TV shows the same picture as the PC | You're on Duplicate. Press **Win+P** and pick **Extend** |
| The face opened on the wrong screen | Say "Arvex, which screen are you on?", then "Arvex, move to screen N" with the TV's number. If the number is right in Settings but the face lands on another screen, set `ARVEX_SCREEN_NUMBERS` (see "Find the TV's number") |
| ARVEX says "I only see one screen." or "I only see screens 1 to 2." | ARVEX started before the TV was connected. Connect the TV, then close ARVEX and start it again |
| The TV isn't listed under **Win+K** | Turn the TV on and check it's on the same Wi-Fi as the PC. Wait a few seconds, then press Win+K again. Restart the TV if it still doesn't show. Or use an HDMI cable |
| The TV was turned off and the face moved to the main display | Windows moves windows off a screen that goes away. Turn the TV on and pick the right input, then close ARVEX and start it again. ARVEX reads your screens only when it starts, so "move to screen 3" won't bring the face back until you restart |
| The wireless picture lags | That's Miracast. Use an HDMI cable for a sharp, smooth face |

## With a Google TV Streamer (#1015)

A Google TV Streamer on the Hisense's HDMI lets ARVEX do more by voice: "open YouTube on the TV", "pause the TV", "resume the TV", "TV volume 20", "mute the TV" and "turn off the TV" (the Streamer turns the Hisense off over HDMI-CEC). Everything stays on the home Wi-Fi.

1. Set up the Streamer with the Google Home app, and give it a fixed address in the router.
2. On the PC: `.venv\Scripts\python -m pip install --require-hashes -r requirements-googletv.lock` (the pinned `androidtvremote2`).
3. Pair once, from the ARVEX folder: `.venv\Scripts\python -m arvex.skills._tv_google pair 192.168.1.50` (its address, on the home network). The TV shows a code; type it in. The pairing is kept in the data folder, next to `ARVEX_DB_PATH`, where ARVEX reads it.
4. In `.env`: `ARVEX_TV_HOST=` its address and `ARVEX_TV_KIND=googletv`. Restart ARVEX.

## Not yet

These are planned for later, so don't spend time on them yet:

- Controlling the TV by voice: turning it on and off, the volume, opening apps.
- The face in the TV's own VIDAA browser, without the PC's picture.
- A sofa layout, with bigger text you can read from across the room.
- ARVEX alerts on the TV.

What's coming is in [ROADMAP.md](ROADMAP.md).
