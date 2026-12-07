# ARVEX on your iPhone

ARVEX's face, full screen on your iPhone: talk or type to ARVEX, see what it says, hear its voice, and press Stop. It is free. There is no App Store app: Safari adds ARVEX to your home screen, and Tailscale's free app connects the phone to your PC privately.

**Safe by design.** ARVEX still listens on your PC only (`127.0.0.1`). Tailscale gives your PC a private address that only your own signed-in devices can open, so ARVEX is never on the open internet. A phone also needs a one-time pairing code from the PC before it can do anything.

## What you need

- Your PC with ARVEX, and your iPhone.
- One free Tailscale account (sign in with Google, Microsoft or Apple). Use the **same account** on the PC and the iPhone.

## Step 1: Tailscale on the PC (once)

1. On the PC, open this link and press **Download Tailscale for Windows**: [tailscale.com/download/windows](https://tailscale.com/download/windows)
2. Run the downloaded file and press **Install**.
3. A Tailscale icon appears near the clock (bottom right; press the little **^** arrow if you can't see it). Click it, press **Log in**, and sign in in the browser page that opens.
4. Turn on HTTPS for your devices: open [login.tailscale.com/admin/dns](https://login.tailscale.com/admin/dns), scroll to **HTTPS Certificates** and press **Enable HTTPS**. (If **MagicDNS** is off on the same page, press **Enable MagicDNS** too.)

## Step 2: Tailscale on the iPhone (once)

1. On the iPhone, open the **App Store**, search for **Tailscale**, and install it (free).
2. Open Tailscale and sign in with the **same** account as on the PC.
3. When iPhone asks to **Add VPN Configurations**, press **Allow** and enter your passcode.
4. Make sure the switch at the top of the Tailscale app is **on** (Connected).

## Step 3: turn on the iPhone app in ARVEX (once)

1. On the PC, open the ARVEX folder (`C:\Users\dilsh\ARVEX`), then open the `.env` file with Notepad.
2. Add this line at the end, then save (Ctrl+S) and close Notepad:

```
ARVEX_PHONE=on
```

3. Close ARVEX's console window and start ARVEX again with `run.bat`. The console shows `iPhone app running on port 8766`.
4. Press the **Start** button, type `cmd` and press Enter. In the black window, paste this and press Enter:

```
tailscale serve --bg 8766
```

5. It prints an address like `https://your-pc.tail1234.ts.net/`. Keep that window open for the next step. (If it shows a link asking you to enable Serve, open the link, press **Enable**, and run the line again.)

6. Recommended: open `.env` in the ARVEX folder and set `ARVEX_PHONE_HOST=` to that address's name, without `https://` or the `/` (for example `ARVEX_PHONE_HOST=your-pc.tail1234.ts.net`). ARVEX then answers that name only, not every Tailscale address.

You only do this once: Tailscale remembers it after a restart.

## Step 4: put ARVEX on the iPhone home screen (once)

1. On the iPhone, open **Safari** and type the address from step 3 (the `https://...ts.net` one).
2. ARVEX's face appears with a **Pair this phone** box.
3. Press the **Share** button (the square with an arrow pointing up, at the bottom of Safari), scroll down and press **Add to Home Screen**, then **Add**.
4. Close Safari and open the new **ARVEX** icon on your home screen. It opens full screen.

## Step 5: pair the iPhone (once)

1. At the PC, say **"ARVEX, pair my phone"** (or type it on the face). ARVEX says and shows an 8-character code, for example `A B C D, 2 3 4 5`.
2. On the iPhone, type the code in the **Pair this phone** box and press **Pair**. Spaces and small letters are fine.
3. The face shows **Online**. Done.

The code works once, for 10 minutes. After 5 wrong tries it stops working; just ask ARVEX for a new one.

## Using it

- Only the face and its words show. To see the buttons and the message box, say **"ARVEX, open toolbars"** (or **double tap** the screen). Say **"close toolbars"** (or double tap again) to hide them. (The iPhone's own clock and battery line always stays: Apple doesn't let home screen apps hide it.)
- **Hands-free:** the phone listens for **"ARVEX"** like the PC does. Say "ARVEX, what's the time?", or say "ARVEX", wait a moment, then say the rest. Each time you open the app, **tap the screen once** first: iPhone only lets an app start the microphone and sound after a tap. The first time, iPhone also asks to use the microphone: press **Allow**.
- **Follow-up:** after ARVEX answers something you asked on the phone, the phone keeps listening for about 6 seconds without "ARVEX" (the dot stays solid and a line under the status runs out). Say the next thing straight away, or stay quiet and it goes back to waiting for "ARVEX" (the dot breathes again). Locking the phone or switching apps ends it. `ARVEX_FOLLOW_UP_SECONDS=0` on the PC turns it off, on the phone and the PC.
- Everything the phone hears goes only to your own PC (through Tailscale), where it's turned into text. Outside a follow-up, anything that doesn't start with "ARVEX" is dropped there and never goes to Claude. **During a follow-up, whatever is said near the phone goes to Claude without "ARVEX"**; the PC only accepts it while that phone's follow-up is open. If it nearly heard "ARVEX" (or heard it only at the end), the phone shows **Say "ARVEX" first, then your request.** The phone doesn't listen while ARVEX is thinking or speaking, nor just after. To stop it listening, open the toolbars and press **Hands-free on** (it changes to **Hands-free off**), or press **H** on a keyboard. The choice is kept on this phone.
- While hands-free is on, the phone keeps its screen on. If iPhone doesn't allow that (Low Power Mode, for example), an amber note says **Set Auto-Lock to Never while using hands-free.**
- **Talk** (in the toolbars) sends your next sentence without saying "ARVEX" first.
- **Type:** type in **Message ARVEX** and press **Send**.
- When the app opens, the screen stays dark and says **Tap to start ARVEX**. Tap once: the sand sweeps up the screen into the face and the PC's opening music plays (iPhones only play sound after a tap). No tap in 6 seconds and the sand plays without music. When ARVEX wakes from sleep, the sand plays again (without music, so it doesn't cover what you say). The music is the one you chose on the PC ("change opening music"), and "turn off the opening music" silences it on the phone too. To turn the phone's startup off, open the toolbars and press **Intro on** (it changes to **Intro off**).
- ARVEX answers on the PC and on the phone. Press **Sound on** to turn the phone's sound off or on (the PC always speaks).
- **Stop** stops ARVEX and pauses its tools, like the Stop button on the PC. For safety, only the PC can turn tools back on: say **"resume tools"** at the PC.
- What you type or say on the phone counts as you, just like at the PC (for example "forget everything" works from the phone too). Keep your iPhone locked with Face ID or a passcode.
- The face changes when you change it on the PC ("change your face").
- Away from home: it works anywhere your iPhone has internet, as long as the PC is on, ARVEX is running, and Tailscale is connected on both.

## Start ARVEX from the phone (once)

When ARVEX is closed on the PC, the iPhone app can open it for you, from home or from overseas. A small starter runs on the PC all the time with no window. It can do only one thing: open ARVEX's black console window (`run.bat`), and only when ARVEX isn't running already. It listens on the PC only (`127.0.0.1`), Tailscale passes just your phone's requests to it, and it only obeys a paired phone. "Forget my phones" locks it too.

1. On the PC, open the ARVEX folder (`C:\Users\dilsh\ARVEX`), then the `scripts` folder.
2. Double-click `install-starter.bat`. It puts **ARVEX starter** in Windows' Startup folder (so it runs each time you sign in), starts it now, and tells Tailscale about it. When it says **Done**, press any key.
3. On the iPhone, close the ARVEX app and open it again once while ARVEX is running, so it keeps a copy of itself for when ARVEX is closed.

To use it: open the ARVEX app. If ARVEX is closed, the face shows **Offline** and, after a few seconds, a **Start ARVEX on the PC** button. Press it. ARVEX's console opens on the PC, and the app goes **Online** by itself in about half a minute.

**The address `/` while ARVEX is closed.** `install-starter.bat` sends the phone address `/` to the starter, and the app's other paths (`/api`, `/static`, `/face`, `/sw.js`, `/manifest.webmanifest`) straight to ARVEX as before. While ARVEX runs, `/` is the normal app. While it's closed, `/` is a small **ARVEX is stopped** page instead of Bad Gateway: it shows whether ARVEX is closed, starting or running, and a **Start** button. Press it: it says **Starting…** and opens the normal app by itself once ARVEX is up. A browser that was never paired sees **Pair this phone at the PC first** and no button. All of this stays on your tailnet (`tailscale serve`), never Funnel. If the starter isn't running, `/` shows Bad Gateway even with ARVEX up: run `install-starter.bat` again, or `install-starter.bat remove` to put `/` back on ARVEX.

**A push when ARVEX goes down.** If ARVEX has been down for 5 minutes and you didn't stop it yourself (it crashed, was killed, or its console window was closed), the starter sends one push through ntfy: "ARVEX has been down for 5 minutes. Open ARVEX on your phone to start it." One per outage, at most 3 a day, whether the autopilot is on or off. No push when you stopped it: Ctrl+C in its console, **"ARVEX, stop"**, **"stop the autopilot"**, or Windows shutting down. After the PC starts, ARVEX not running 5 minutes after you sign in counts as down too, unless you stopped it yourself before the PC went off; start ARVEX with Windows (or quit it before shutting down) to avoid that push. It needs ntfy set up (`ARVEX_NTFY_TOPIC`, see [Notifications](CONFIGURATION.md#notifications)); without it the starter writes one line in `logs\starter.log` and sends nothing.

While ARVEX is loading (from the button, or opened at the PC), the app shows **ARVEX is starting…** with a spinner instead of the button, and connects by itself when ARVEX is ready. If it hasn't come up about 2 minutes after you press the button, or is still loading after that long, it says **ARVEX didn't finish starting** and the button comes back: look at ARVEX's console window on the PC.

After updating ARVEX, sign out of Windows and back in once (or restart the PC). The starter keeps running its old version until then, and the app just shows the button, as before.

Keep in mind: a paired phone can now switch ARVEX on, and with it the PC's microphone, while nobody is at the PC. ARVEX still sends nothing anywhere before it hears "ARVEX", and its console window shows on the PC. If you lose a phone, say **"forget my phones"**. Never turn on Tailscale **Funnel** for this PC: Funnel would put ARVEX and the starter on the open internet.

It needs the PC to be **on and signed in to Windows**, with Tailscale running. It can't wake a PC that is asleep or switched off, so before a trip say **"ARVEX, I'm going away"**: see [Away from home](#away-from-home-keep-the-pc-awake) below.

To remove it, open `cmd` in the ARVEX folder and run:

```
scripts\install-starter.bat remove
```

## Away from home: keep the PC awake

Before a trip, so the phone's **Start ARVEX** button still works from anywhere:

| Say | What happens |
| --- | --- |
| "I'm going away", "keep the PC awake", "turn on away mode" | Away mode on: ARVEX saves your sleep settings, then sets sleep and hibernate to **never** while the PC is plugged in. The screen can still switch off. It stays on after ARVEX closes and after a restart |
| "I'm back home", "let the PC sleep again", "turn off away mode" | Puts your old sleep settings back exactly. (Plain "I'm back" only wakes ARVEX up and changes nothing) |
| "is away mode on?" | Yes (and since when) or no |

A laptop on battery still sleeps, so leave it plugged in. A PC left on all day uses about 1 to 2.5 kWh a day.

**After a power cut.** Away mode can't switch the PC back on. Two settings make it come back by itself:

1. **Switch on after a power cut:** restart the PC, open the BIOS or UEFI setup (usually **Del**, **F2** or **F10** while it starts; your PC maker's manual says which), find **Restore on AC power loss** (sometimes **AC Power Recovery** or **After Power Failure**) and set it to **Power On**. Save and exit.
2. **Sign in to Windows by itself:** Tailscale and the ARVEX starter only run once Windows is signed in. Microsoft's free [Autologon tool](https://learn.microsoft.com/sysinternals/downloads/autologon) does this and keeps the password encrypted. Be aware what it costs: anyone who switches the PC on gets your signed-in desktop. Set a screen saver with **On resume, display logon screen** so the screen locks again; Tailscale and the starter keep running behind the lock.

**Wake-on-LAN, for later.** Waking a PC that is asleep or off needs another device that is always on at home (a Raspberry Pi, or a router that can send Wake-on-LAN), so it isn't built in. To check whether yours could do it: in **Device Manager**, open your network card, then **Power Management**, and look for **Allow this device to wake the computer**; in the BIOS look for **Wake on LAN** or **Power On by PCI-E**. Wi-Fi cards usually can't.

If ARVEX is ever removed while away mode is on, set sleep by hand: **Start**, **Settings**, **System**, **Power**.

## "Hey Siri, ARVEX": ask and act by voice (free Shortcut)

Say "Hey Siri, ARVEX", then your question or job: "text Mum on my way", "remind me to call the bank at 5", "set an alarm for 7", "set a timer for 10 minutes", "open Maps", or any question. Siri types what you said, your PC's ARVEX answers, and the Shortcut speaks the reply and does the phone job itself. **The PC never sends a text or makes a call: your iPhone does.** The answer comes back in a few seconds, and it is kept short.

**A text or a call always waits for your yes.** ARVEX reads it back ("Text Mum: "On my way". Send it?") and holds it for 60 seconds. Run the Shortcut again and say "yes": only a plain yes from the same phone sends it. "No", anything else, a long wait, or a yes from another phone cancels it for good. Reminders, alarms, timers, directions, Do Not Disturb and opening an app happen straight away.

**WhatsApp works the same way.** "WhatsApp Sam running late" or "send Sam a WhatsApp saying running late" is read back as "WhatsApp Sam: "Running late". Send it?", and after your yes the Shortcut sends it with WhatsApp's own Shortcut action (the WhatsApp app must be on the phone; iOS asks to allow it the first time). Anything else goes by Messages, as before. Rebuild the message step of your Shortcut from [shortcuts/README.md](../shortcuts/README.md) to add the WhatsApp branch (#18).

**Timers.** "Set a timer for 10 minutes" (or "a pasta timer for 8 minutes") starts a Clock timer on the iPhone, so it rings even with the PC asleep or the phone locked. ARVEX says "Timer set. 10 minutes." Anything from 1 second to 24 hours works; a length it can't read gets "I couldn't catch how long." and no timer. iOS doesn't let a Shortcut cancel or list timers, so stop it in the Clock app. If you made the Shortcut before timers were added, add the `timer` **If** step from [shortcuts/README.md](../shortcuts/README.md) (step 8) to your copy.

**Maps, Do Not Disturb and apps.** "Navigate home" or "directions to the office" opens Maps with the route; add "driving", "walking" or "transit" to pick how. "Home" goes to Maps as you said it, and Maps finds it from your Favourites or your contact card: the PC stores no address, and its log only says that directions were asked for, never where. "Turn on Do Not Disturb" switches it on until you turn it off; "turn Do Not Disturb off" switches it off. Only Do Not Disturb, not Work, Sleep or other Focus modes. "Open Spotify" (or any installed app) opens it, but **iOS doesn't let ARVEX tap or type inside an app**, so it can open Spotify but not press play.

If you made the Shortcut before directions and Do Not Disturb were added, add the two new **If** steps from [shortcuts/README.md](../shortcuts/README.md) (step 8) to your copy, or the Shortcut quietly skips them.

**Calls use your ARVEX contacts.** "Call Mum", "ring Sam", "phone Priya" or "FaceTime Sam" looks the name up in `data/contacts.toml` on the PC ([CONFIGURATION.md](CONFIGURATION.md#contacts-datacontactstoml)), reads back "Call Sam Lee. Go ahead?" (or "FaceTime Sam Lee. Go ahead?"), and after your yes the Shortcut rings that contact's number. With two Sams ARVEX asks which one you mean, and an unknown name or a contact with no number is never called. With no contacts file, the name goes to your iPhone as you said it and iOS Contacts finds it. The number is never spoken, logged or shown to Claude.

**Warning: never share your own copy of this Shortcut, and never show or send a screenshot of it.** Once installed it holds your phone's secret token, and anyone with the token can use ARVEX like you. If it leaks, say **"ARVEX, forget my phones"** at the PC, then pair again. (The install link below is safe to share: it holds no token and no PC address.)

At the PC, **"ARVEX, how do I set up Siri?"** says these steps out loud.

### Make it (once)

1. Pair the phone (step 5). Then say **"ARVEX, pair my phone"** once more for a fresh code.
2. In the **Shortcuts** app, make a new Shortcut called **Pair ARVEX** with these actions, run it once, then delete it:
   1. **Ask for Input** (Text): "Pairing code".
   2. **Get Contents of URL**: your address plus `/api/pair`, press **Show More**, set **Method** to **POST**, **Request Body** to **JSON**, and add two Text fields: `code` = the Provided Input, `name` = Siri.
   3. **Get Dictionary Value** for `token`, then **Copy to Clipboard**.
3. On the iPhone, open the ARVEX Shortcut link: **TODO(Dilshan): the iCloud link isn't made yet** (see [shortcuts/README.md](../shortcuts/README.md)). Press **Add Shortcut**. It asks two questions:
   - **Your ARVEX address**: the `https://...ts.net` address from step 3, with no `/` at the end.
   - **Your phone token**: paste the token you just copied.

   The link itself holds no token and no PC address: the Shortcuts app asks for both when you add it and keeps them only on your phone.

   Until the link exists, build the Shortcut by hand from the steps in [shortcuts/README.md](../shortcuts/README.md), typing your address and token into the first two **Text** actions. Name it **ARVEX** (the name is what you say after "Hey Siri").
4. Say "Hey Siri, ARVEX" and ask something. Siri finds a Shortcut by its name, so no extra setup is needed.

If ARVEX can't answer (busy, too slow, or "resume tools", which only works at the PC), the Shortcut speaks why and does nothing else. If the phone isn't paired or Tailscale is off, it says "ARVEX didn't answer".

### The Action button (iPhone 15 Pro or later)

1. Open **Settings** › **Action Button**.
2. Swipe to **Shortcut**, press **Choose a Shortcut** and pick **ARVEX**.
3. Press and hold the Action button, then speak. It works like "Hey Siri, ARVEX".

### The Lock Screen (iOS 18 or later)

1. Press and hold the Lock Screen until **Customize** appears, press it, then choose **Lock Screen**.
2. Press the **−** on one of the two controls at the bottom, then the empty **+**.
3. Search for **Shortcut**, choose it, then pick **ARVEX**. Press **Done**.
4. Press and hold that control on the Lock Screen to ask ARVEX. If iPhone asks you to unlock first (to send a text, for example), use Face ID.

The same control can go in **Control Centre** (iOS 18: swipe down from the top right, press **+**, **Add a Control**). On iOS 17 or earlier, use a **Shortcuts** widget on the Home Screen instead.

Notes:
- The first time, iPhone asks to allow the Shortcut to send messages, place calls and use your Tailscale address. Press **Always Allow** only for this Shortcut.
- If ARVEX is busy at the PC, or you ask twice within a second, it answers "I'm busy" and does nothing. Ask again.
- ARVEX stays silent at the PC for these questions (the answer shows as subtitles), and "resume tools" can only be said at the PC.
- To turn it all off: say "forget my phones", or remove `ARVEX_PHONE=on` from `.env`.

## More Shortcuts and automations

"ARVEX status" (is it up, is it paused) and "Run ARVEX PC action" (pick a saved phrase), plus two automations: when you get home, and when your alarm stops. Steps, inputs and what you hear: [shortcuts/README.md](../shortcuts/README.md#two-more-shortcuts-and-two-automations-16). At the PC, "how do I set up my shortcuts?" says which ones exist.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| Safari says it can't open the page | Check the Tailscale app on the iPhone is **Connected**, the PC is on, and ARVEX is running. |
| **Offline** at the top | Same as above. The app reconnects by itself within a few seconds. |
| "That code didn't work" | Ask ARVEX for a new code ("pair my phone") and type it again. |
| "This phone isn't paired any more" | Someone said "forget my phones". Pair again (step 5). |
| "Face ID check failed, so nothing ran." | Answer at the PC this time. If it keeps happening, say "set up Face ID on my phone" again. |
| "Face ID needs ARVEX_PHONE_HOST" | Set `ARVEX_PHONE_HOST` in `.env` to the PC's Tailscale name (step 3) and restart ARVEX. |
| The **Talk** button is missing | Open ARVEX with the `https://...ts.net` address (the microphone only works on https). |
| "ARVEX needs the microphone" | iPhone **Settings**, scroll down to **Safari** (or the ARVEX app), **Microphone**, choose **Allow**. Then tap the screen again. |
| It says "Tap the screen to start listening" | Tap anywhere once. iPhone needs that each time the app opens. |
| It says "Reconnecting to ARVEX" | ARVEX isn't running on the PC. Start it there (double-click `run.bat`). The phone connects again by itself. |
| "Speech recognition is off on the PC" | ARVEX on the PC is in typing-only mode; check its console window. Typing still works. |
| No sound on the phone | Check **Sound on**, the iPhone's silent switch, and the volume. Tap the screen once after opening the app. |
| "Can't reach the starter on the PC" | The PC is off or asleep, Tailscale isn't running on it, or the starter isn't installed. Run `scripts\install-starter.bat` at the PC. Its log is `logs\starter.log`. |
| The app doesn't open at all while ARVEX is closed | Open it once while ARVEX is running (step 3 of "Start ARVEX from the phone"), then try again. |
| Port 8766 is busy | Add `ARVEX_PHONE_PORT=8768` to `.env`, and use `tailscale serve --bg 8768` instead. (Not 8767: the starter uses it.) With the starter installed, run `scripts\install-starter.bat` again instead: it reads the new port. |

## Diagnostics

The phone tells ARVEX what it saw, so a problem on the phone shows up in `logs\arvex.log` (and on the bug watch, as `PHONE` or `WARNING`) next to what the PC did at the same moment. Each event is one line from `arvex.phone`, such as `[phone] audio interrupted audio-session (phone 12.03.04.123, queued 8.2 s)`:

| Event | When | Reasons |
| --- | --- | --- |
| `audio start` / `audio end` | A reply clip starts and finishes playing on the phone | |
| `audio interrupted` (warning) | A clip stopped before its end | `audio-session` (a call or Siri), `page-hidden`, `context-suspended`, `socket-drop`, `stopped` (Stop, Sound off, or the PC said stop), `barge-in` (you tapped Talk), `clip-missing`, `decode-failed` |
| `socket reconnect` (warning) | The link is back after a drop, with the close code and seconds offline | |
| `mic denied` / `mic error` (warning) | The microphone was refused or failed | the error's name only, such as `NotAllowedError`, or `track-ended` |
| `audio session interrupted` / `back` | iOS took the sound for a call or Siri, and gave it back | |
| `page hidden` / `page visible` | The app went to the background, or came back | |

Events that happen while the phone is offline wait on the phone (at most 50, in memory only) and are sent when it reconnects. `queued` says how long they waited, and the bug watch places them at the time they happened. ARVEX logs at most 50 at once and 20 a second per phone, and after 300 in 10 minutes it logs `[phone] events muted` and ignores the rest until the 10 minutes are up.

## Lost or new phone

Say **"ARVEX, forget my phones"**. Every paired phone is unpaired at once, and a phone that has ARVEX open is cut off straight away. Then pair the phones you still use again. Up to 10 phones can be paired.

To turn the iPhone app off completely, remove `ARVEX_PHONE=on` from `.env`, restart ARVEX, and run `tailscale serve --https=443 off` in `cmd`.

## Approve with Face ID

When ARVEX asks "Shall I go ahead?" at the PC, the phone shows a card with the exact action, a countdown and **Deny**. Deny works on every phone.

To approve from the phone as well (set it up once):

1. Make sure `ARVEX_PHONE_HOST` in `.env` is this PC's Tailscale name, for example `my-pc.tail1234.ts.net` (no `https://`). Face ID is tied to that exact name, on the default HTTPS port: keep `tailscale serve` on 443 (as in step 3), or every Face ID check fails.
2. Open ARVEX on the phone. At the PC, say **"ARVEX, set up Face ID on my phone"** and say yes.
3. Within 2 minutes, tap **Set up Face ID** on the phone and look at it. The phone says "Face ID is set up for approvals." Setup then closes, so to set up another phone, say it again.

After that the card also shows **Approve with Face ID**. Tap it, look at the phone, and the action runs. The first answer wins: if you answer at the PC first, the card closes, and a late tap on the phone does nothing. No answer within the countdown is a no, as at the PC.

- Only questions that need a plain yes can be approved from the phone. "Yes, do it" questions, blocked actions and "resume tools" stay at the PC.
- While voice lock is on, approve at the PC.
- The PC keeps only the passkey's id, its public key and a counter, next to the phone's entry in `data/phones.json`. Your face never leaves the phone. "Forget my phones" deletes the passkeys too.
- One passkey per phone: setting it up again replaces it.

## Coming later

Push that wakes the phone for an approval (#112).

## The Dashboard

Tap **Dashboard** above the status line. It shows whether the PC is online, its battery (or "No battery" on a desktop), CPU and memory, what ARVEX is running and watching, and its last 10 actions (the tool and whether it was allowed, never what it was asked or what it found). It refreshes every 5 seconds while the app is open and stops when you leave the app. If the PC can't be reached it says **PC offline** with the last time it updated, and shows no numbers.

The big red **Stop everything** button does what "ARVEX, stop everything" does at the PC. Then the Dashboard says "Tools stopped. Resume at the PC." There is no resume button on the phone: say "resume tools" at the PC. At the PC, ask "is my phone connected?" to hear how many phones are paired and how many are online.
