# ARVEX on Android phones (#1014): the plan

Dilshan, 29 Oct: "Add android in maybe 10th milestone". Today the phone side is iPhone-only: the home-screen web app
(`web/phone/`) and the "Hey Siri, ARVEX" Shortcut. This note picks the Android way, checked against the code on
`main` (904685d, 27 Nov). Same rules as the iPhone: free only, and nothing leaves the phone except to ARVEX on the PC
over Tailscale.

## What already works on Android, from the code

| Piece | iPhone today | On Android Chrome |
| --- | --- | --- |
| Face, typing, dashboard, Stop everything | home-screen web app | same page; Chrome's "Install app" uses `manifest.webmanifest` |
| Talking (hold to talk, hands-free) | records to WAV in the page (`phone-clip.js`) | the same Web Audio path; no Safari-only API |
| Approving with Face ID | a passkey (`approve.js`, WebAuthn) | the same passkey with the fingerprint or face unlock |
| Alerts | Web Push, only from the home-screen app, iOS 16.4+ | **missing**: `phone-alerts.js:17-18` turns push on only in `standalone` mode, but a Chrome tab is `browser` and the installed app opens `fullscreen` (the manifest's `display`), so the page says "not supported here"; and the PC accepts only Apple push addresses (`webpush.py:28`) |
| Voice from anywhere | "Hey Siri, ARVEX" Shortcut | **missing**: Android has no free built-in equivalent of Shortcuts |
| Phone actions (text, call, alarm, open an app or a web address, directions) | the Shortcut does them | **missing**, but Android lets a web page open `tel:`, `sms:`, `geo:`, web addresses and app links itself |

Small things to fix: Android wants a 192 px and a "maskable" icon so the home screen doesn't crop the logo; the page
still says "Pair this iPhone" (`index.html:147`) and "add to Home Screen, iOS 16.4+" (`index.html:43`), and
`phone-pair.js:27` pairs every phone under the name "iPhone". The manifest description already says "phone" (this PR).

## The three options

| | Web app only | Web app + a free automation app | Our own Android app |
| --- | --- | --- | --- |
| Cost | $0 | $0 with **HTTP Shortcuts** (free, open source, on F-Droid and Play); Tasker is paid | $25 Play developer fee (not free), or side-loading only |
| Voice from anywhere | no: open the app first | yes: a home-screen and "Hey Google, open ARVEX" shortcut that dictates and posts the text to ARVEX | yes |
| Phone actions | from the page: `tel:`, `sms:`, `geo:`, app links, each after a tap | the automation app can also send texts or start calls after ARVEX's yes | anything |
| Work to build and keep | smallest | small: a shared shortcut file plus docs | biggest: a second app to build, sign and update |

## Recommendation

**Web app first, then HTTP Shortcuts for voice.** It is free, reuses everything the iPhone side already has (pairing,
passkeys, push, the phone server and its yes-before-send rule), and needs no store account. Our own Android app only if
the first two show a real gap.

## Tickets (one small PR each)

1. Web app on Android Chrome: turn on push for Android, installed (`fullscreen`) or in the browser, not only in
   `standalone`, and on the PC allow Google's FCM push host (`fcm.googleapis.com`, exact host, https, port 443) in
   `webpush.valid_endpoint`, which today accepts only `*.push.apple.com` (keep the check: it stops the PC posting to
   any address a phone names); a maskable 192/512 icon; the iPhone-only strings above; a real-device checklist
   (install, talk, hands-free, passkey, Alerts on, Stop everything). S.
2. Phone actions from the page on Android: the PC's held action (#191) becomes a button that opens `sms:` / `tel:` /
   `geo:`, a web address in Chrome, or an app by its link, after the usual yes. Nothing is sent without a tap. Only
   those schemes are allowed (no `javascript:` or `intent:`), and the full number and text show before the tap.
   Alarms are left to ticket 3: Chrome only opens links an app marks as browsable, and the Clock app's "set alarm" is
   not one, so a web page can't set an alarm. Built for typed asks that start like a
   phone action (#2148); other questions keep the spoken, full answer, and spoken asks don't get buttons yet. S.
3. Voice: an HTTP Shortcuts setup that dictates, then posts the text as JSON `{"text": ...}` to `/api/ask` with the
   phone's token, and speaks the answer. A returned `alarm` action is set with the app's send-intent step (check this
   on the device first). One request per run, with no repeat step: `/api/ask` has no per-token rate limit. The token
   and the PC's Tailscale address are typed on the phone, never shared in the file. S.
4. `docs/ANDROID.md`: the setup guide, step by step with pictures, like `docs/IPHONE.md`. S.

## Fit and cost check

- Cost: $0. HTTP Shortcuts is free and open source; no Play developer account, no new paid service.
- Load on the PC: an Android phone is one more client of the same phone server, like a second iPhone. `/api/ask`
  already caps the text length and holds one action at a time, so no new limits are needed for this caller.
- Risks:
  - Tailscale has to stay on on the phone. Android may stop it to save battery, so it needs unrestricted battery use,
    or ARVEX can't be reached.
  - HTTP Shortcuts needs the microphone for dictation and uses the phone's speech service, which may send the words
    to Google, as Siri dictation does to Apple. Nothing else leaves the phone except to the PC.
  - Push on Android goes through Google's push service, which only sees the generic "ARVEX has an update" or
    "ARVEX needs your attention" (`channels_push.py:15`).
  - Clearing Chrome's site data drops the phone's token; pairing again fixes it.
  - The alarm step in ticket 3 is not checked on a real phone yet; if it fails, alarms stay a known gap.

Nothing in this note changes code. Ticket 1 can start at once; 2 to 4 follow in order.
