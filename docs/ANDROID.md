# ARVEX on your Android phone

ARVEX's face, full screen on your Android phone: talk or type to ARVEX, see what it says, hear its voice, and press
Stop. It is free. There is no Play Store app: Chrome installs ARVEX's web app on your home screen, and Tailscale's free
app connects the phone to your PC privately. For voice from the home screen, the free **HTTP Shortcuts** app does
what "Hey Siri, ARVEX" does on an iPhone.

**Safe by design.** ARVEX still listens on your PC only (`127.0.0.1`). Tailscale gives your PC a private address that
only your own signed-in devices can open, so ARVEX is never on the open internet. A phone also needs a one-time
pairing code from the PC before it can do anything.

## What you need

- Your PC with ARVEX, and an Android phone with Chrome.
- One free Tailscale account (sign in with Google, Microsoft or Apple). Use the **same account** on the PC and the
  phone.

## Step 1: Tailscale and the phone app on the PC (once)

Do steps 1 and 3 of [IPHONE.md](IPHONE.md): Tailscale on the PC, `ARVEX_PHONE=on`, and `tailscale serve --bg 8766`.
They are the same for every phone. Where they say "iPhone" (for example the console's `iPhone app running on port
8766`), it means the phone app for Android too. Keep the `https://...ts.net` address it prints.

Recommended: in `.env` set `ARVEX_PHONE_HOST=` to that address's name, without `https://` or the `/` (for example
`ARVEX_PHONE_HOST=your-pc.tail1234.ts.net`). ARVEX then answers that name only, not every Tailscale address, and the
fingerprint approval below needs it.

## Step 2: Tailscale on the phone (once)

1. Open the **Play Store**, search for **Tailscale**, and install it (free).
2. Open Tailscale and sign in with the **same** account as on the PC.
3. When Android asks to set up a **VPN connection**, press **OK**.
4. Make sure Tailscale shows **Connected**.

## Step 3: put ARVEX on the home screen (once)

1. Open **Chrome** and type the address from step 1 (the `https://...ts.net` one).
2. ARVEX's face appears with a **Pair this phone** box.
3. Press Chrome's **⋮** menu (top right) and **Install app** (on some phones it says **Add to Home screen**), then
   **Install**.
4. Open the new **ARVEX** icon on your home screen. It opens full screen, without Chrome's address bar.

## Step 4: pair the phone (once)

1. At the PC, say **"ARVEX, pair my phone"** (or type it on the face). ARVEX says and shows an 8-character code.
2. On the phone, type the code in the **Pair this phone** box and press **Pair**. Spaces and small letters are fine.
3. The face shows **Online**. "ARVEX, list my phones" at the PC names it **Android phone**.

## Using it

- **Talk**: hold the talk button, speak, let go. ARVEX answers out loud. **Hands-free** listens for "ARVEX" without a
  tap while the app is open.
- **Type**: the message box at the bottom. On Android it asks the way the voice shortcut does, so a phone job comes
  back as a button (below).
- **Stop**: the Stop button, or **Dashboard** › **Stop everything**, stops ARVEX on the PC at once.
- **Approve with your fingerprint**: when ARVEX needs a yes for something risky, the confirm card appears; approve with
  the phone's fingerprint or face unlock (a passkey), or tap Cancel.
- **Alerts**: not on Android yet. The Alerts button says it isn't supported here; ARVEX still shows and says its
  answers while the app is open.

## Phone jobs: texts, calls, directions, apps

Say or type "text Mum I'm on my way", "call Sam", "directions to work" or "open Spotify".

- **A text or a call waits for your yes.** ARVEX reads it back ("Text Mum: "On my way". Send it?") and holds it for 60
  seconds. Say or type "yes".
- Then a button appears: **Open Messages**, **Call**, **Directions** or **Open the app**. Tap it: Messages opens with the
  words filled in, or Phone with the number. **You press send or call yourself; ARVEX never sends a text or makes a
  call.**
- Calls use your ARVEX contacts (`data/contacts.toml` on the PC). A contact with no number can't be called from the
  button: call them from your contacts.
- Timers, alarms, reminders and Do Not Disturb: Android doesn't let a web page set these, so ARVEX says to do them on
  the phone.

## "ARVEX" from the home screen by voice (free HTTP Shortcuts app)

1. Install **HTTP Shortcuts** from the Play Store or F-Droid (free, open source).
2. Build the **ARVEX** shortcut from [shortcuts/android/README.md](../shortcuts/android/README.md). You type your
   address and the phone's token into the app's own variables; no file holds them.
3. Put it on the home screen. Tap it, tap the keyboard's microphone, and speak. ARVEX answers out loud, and a phone job
   opens Messages, Phone, Maps or the app.
4. "Hey Google, open ARVEX" opens the same shortcut if it is named **ARVEX**.

**Never share your own copy of the shortcut, and never send a screenshot of its variables.** It holds your phone's
token. If it leaks, say **"ARVEX, forget my phones"** at the PC, then pair again.

## If something doesn't work

- **"ARVEX didn't answer"**: Tailscale is off on the phone, or ARVEX isn't running on the PC. Open Tailscale and check
  it says Connected.
- **No Install app in Chrome's menu**: open the address again in Chrome (not another browser), wait for the face, then
  look again. Some phones call it **Add to Home screen**.
- **The microphone does nothing**: Android Settings › Apps › Chrome (or ARVEX) › Permissions › Microphone › Allow.

A full list of what to check on a new phone is in [android-checklist.md](android-checklist.md).
