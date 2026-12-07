# iPhone spike findings (#104)

**Status: written from Apple documentation only. Nothing has been tested on Dilshan's phone yet.** Every row below says "from Apple docs, not yet tested", so treat "works?" as the documented expectation, not a result. All rows still need Dilshan's phone; the checklist at the bottom takes about 10 minutes. Replace each source cell with **tested on device** after you try it.

| Task | Works? | Needs a tap? | iOS version | Source | Notes |
| --- | --- | --- | --- | --- | --- |
| Mic recording in the home-screen app | yes (expected) | Yes, a tap and the permission prompt | 13.4+ for MediaRecorder; home-screen mic has been unreliable in older iOS | From Apple docs, not yet tested: [MediaRecorder](https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder) (browser compatibility table) | Needs HTTPS (Tailscale Serve). The prompt may repeat each launch. Recording is `audio/mp4`, not WebM. Check this one first. |
| Audio playback, including autoplay after a reply | partly | Yes: first sound needs a tap | 13+ | From Apple docs, not yet tested: [Safari autoplay policy](https://webkit.org/blog/7734/auto-play-policy-changes-for-macos/) | Sound is allowed only after a tap in the page. A reply that arrives later can play if an earlier tap already started the audio context. A page opened by push or Shortcut may be silent. |
| Web Push | yes (expected) | Yes: the permission prompt only works from a tap, and only in the home-screen app | 16.4+ | From Apple docs, not yet tested: [Web Push for web apps on iOS](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/) | Not available in a plain Safari tab. Needs the service worker (`sw.js`), a manifest and a VAPID key later. Push goes through Apple's free service. |
| Passkey with Face ID | yes (expected) | Yes: Face ID check each time | 16+ | From Apple docs, not yet tested: [Supporting passkeys](https://developer.apple.com/documentation/authenticationservices/supporting-passkeys) and [WebAuthn on MDN](https://developer.mozilla.org/en-US/docs/Web/API/Web_Authentication_API) | Needs HTTPS on a real domain (`*.ts.net` works). The credential is tied to that host name, so changing it breaks the passkey. |
| Shortcut calling the HTTP API | yes (expected) | No, once set up | 12+ | From Apple docs, not yet tested: [Get Contents of URL](https://support.apple.com/guide/shortcuts/request-your-first-api-apd58d46713f/ios) | Tailscale must be connected on the phone. A call from outside the tailnet fails. |
| Shortcut: Send Message | partly | Yes: iOS asks you to confirm before it sends | 12+ | From Apple docs, not yet tested: [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) | Expected to show the message and wait for Send. Test whether "Show When Run" off changes that. |
| Shortcut: Add Reminder | yes (expected) | No | 12+ | From Apple docs, not yet tested: [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) | Needs a one-time Reminders access prompt. |
| Shortcut: Create Alarm | yes (expected) | No | 12+ | From Apple docs, not yet tested: [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) | Needs the Clock app. |
| Shortcut: Call | partly | Yes: iOS asks before it dials | 12+ | From Apple docs, not yet tested: [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) | Expected to show a confirmation before the call starts. |
| Shortcut: Open App | yes (expected) | No | 12+ | From Apple docs, not yet tested: [Shortcuts User Guide](https://support.apple.com/guide/shortcuts/welcome/ios) | Runs from the lock screen only if the phone is unlocked. |

Also: a Shortcut can only start when something on the phone starts it ("Hey Siri", an icon, an automation). The PC cannot push a Shortcut to the phone.

## Still needs Dilshan's phone

All ten rows. Nothing in this table was run on a device.

## How to test on the phone (10 minutes or less)

1. On the PC: `python prototypes/iphone/server.py`, then `tailscale serve --bg 8767` (see [README.md](README.md)). Open the printed address in Safari on the phone.
2. Share, **Add to Home Screen**, open the new icon. Check it opens without the Safari bar.
3. Tap **Record 5 s**: allow the mic, speak, hear it played back. Note any repeat prompt.
4. Tap **Play a sample beep**, then **Fetch /api/ping**: does the beep play after the fetch without a second tap?
5. Tap **Ask for Web Push permission** and note the answer. Tap **Register a passkey**, then **Sign in**: Face ID should appear both times.
6. Build the Shortcut in [SHORTCUT.md](SHORTCUT.md) and run each action. Note which ones ask for a tap.
7. Fix the table above (works?, tap, source) and tell the office. Run `tailscale serve reset` on the PC when done.

## Recommendation

1. Build the iPhone app as a home-screen web app plus Shortcuts: both are free, need no Apple Developer account, and cover talking, replies, passkey login and (iOS 16.4+) push, once the rows above are confirmed.
2. For free, it cannot listen in the background or on a wake word, cannot start by itself from the PC (the phone must start every Shortcut), and cannot send texts or place calls without a tap on the phone.
3. Until Dilshan's phone confirms the mic and autoplay rows, do not promise voice replies on the lock screen; plan for text replies plus push.
