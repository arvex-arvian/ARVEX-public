# ARVEX on an Android phone: the real-device checklist (#2147)

Step 1 of the Android plan (`docs/design/android.md`, #1014): the same phone web app, installed from Chrome. Run this
list on a real Android phone before the PR is merged; tick each line and note the phone and Android version.

Phone: ______  Android: ______  Chrome: ______  Date: ______

## Install

- [ ] Open ARVEX's phone address (the Tailscale address from `docs/IPHONE.md`) in Chrome. The page loads and says
      "Pair this phone".
- [ ] Chrome's menu shows **Install app** (or **Add to Home screen**). Install it.
- [ ] The home-screen icon is the round ARVEX "A", not cropped at the edges (the maskable icon).
- [ ] Opening it from the home screen gives the full-screen app with no address bar.

## Pair and talk

- [ ] On the PC say "ARVEX, pair my phone" and type the code. The phone pairs; "list my phones" on the PC names it
      "Android phone".
- [ ] Hold to talk: say "what time is it". The face listens, then answers out loud.
- [ ] Type a question in the text box. The answer comes back.

## Hands-free

- [ ] Turn on hands-free. Say "ARVEX, what's the weather" without touching the screen. It answers.
- [ ] The screen stays on while hands-free is on, and turning it off releases the microphone (Android's mic
      indicator goes away).

## Passkey (approving a risky action)

- [ ] Ask for something that needs a yes (for example "ARVEX, delete the shopping list"). The confirm card shows.
- [ ] Approve with the phone's fingerprint or face unlock. The PC carries on.
- [ ] Ask again and tap Cancel. Nothing happens on the PC.

## Alerts (push)

- [ ] Turn alerts on in the app. Chrome asks for notification permission; allow it.
- [ ] On the PC say "ARVEX, send a test alert to my phone". The alert arrives, also with the app closed.
- [ ] Tapping the alert opens the app's home.

## Stop everything

- [ ] Start something long on the PC (a long answer). On the phone open the Dashboard and tap **Stop everything**.
      The PC stops talking at once.

## When ARVEX is closed on the PC

- [ ] With ARVEX closed (the starter still on), open the app. It shows "ARVEX is stopped" with a Start button, and
      Start brings ARVEX up.

Anything that fails: note what you saw, the phone and Chrome version, and file it on #2147.
