# The iPhone app and safe remote access

Design note for #103. Docs only: no code, no new dependencies. Part of the iPhone epic #102. The step-by-step setup for Dilshan is [IPHONE.md](../IPHONE.md); this note records why it is built this way and what the open tickets (#106, #111, #112, #114, #115, #116) build next.

**Free only.** Every part of this design costs 0 USD. There is no Apple Developer account, no App Store app and no TestFlight (all rejected, see "Rejected options"), and no paid service.

## Decisions

1. **Access:** Tailscale's free personal plan, with `tailscale serve` giving an HTTPS `*.ts.net` address. ARVEX's servers stay on `127.0.0.1`.
2. **App:** an installable home-screen web app (Add to Home Screen), plus free Apple Shortcuts for "Hey Siri, ARVEX".
3. **Auth:** per-device pairing started on the PC, a revocable token, only its hash kept on the PC. The Anthropic API key never reaches the phone.
4. **Pairing code:** keep the typed 8-character code that is built, not a QR code (see Auth). Needs the approver's confirmation.
5. **Speech to text:** on the PC (Whisper), so there is one recognizer and the phone's audio goes only to Dilshan's own PC.

## What is built and what is next

Built (#105): `arvex/phone.py`, `arvex/skills/phone.py`, `web/phone/`. Face ID approvals (#111) built in #14. Open: `/api/ask` for Shortcuts (#116), push (#112), dashboard and remote control (#114, #115).

## Access

```
iPhone (Tailscale on) --WireGuard--> PC: tailscale serve (HTTPS 443) --> 127.0.0.1:8766 (phone server)
                                                                          127.0.0.1:8765 (face server, not served)
```

- Two local servers, both on `127.0.0.1`. The face uses `ARVEX_PORT` (8765). The phone app uses `ARVEX_PHONE_PORT` (8766) and is off unless `ARVEX_PHONE=on`.
- `tailscale serve` proxies **only 8766**. The free HTTPS address matters because Safari needs HTTPS for the microphone, the service worker and push.
- Nothing uses Funnel, port forwarding or `0.0.0.0`. The CLAUDE.md rule (listen on `127.0.0.1` only) holds. Never run `tailscale funnel`: it would put ARVEX on the open internet.
- **The key security point: `tailscale serve` traffic arrives from loopback.** The source address proves nothing, so remote calls are never trusted by address. Instead:
  - every phone API call needs `Authorization: Bearer <token>`;
  - the WebSocket needs a `hello` with the token within 10 seconds;
  - `Host` and `Origin` are checked (`is_allowed_host`, `is_allowed_phone_origin`) only as protection against DNS rebinding, not as authentication.
- The face server's `loopback_only` middleware refuses a `*.ts.net` Host. If `tailscale serve` is pointed at 8765 by mistake, Dilshan gets a 403, not an open face server. A test should pin this.
- **What leaves the PC:** WireGuard-encrypted traffic to Dilshan's own signed-in devices only, direct or through Tailscale's relay servers, which see only ciphertext. With push (#112), a generic, content-free encrypted payload also goes to Apple's push service. Nothing comes in from the internet.
- **Hardening to build:** `is_allowed_host` accepts any `*.ts.net` name. When `ARVEX_PHONE_HOST` is set, accept only that exact name.

### Tailscale or a hosted relay

| | Tailscale (chosen) | Hosted relay or tunnel |
| --- | --- | --- |
| Exposure | Private, device to device | A public endpoint that proxies to the PC |
| What leaves the PC | Encrypted packets to his own devices | Plaintext at the relay unless we add our own end-to-end layer |
| Cost | Free personal plan (check current limits when setting up) | Free tiers vary; our own relay means running a server |
| Setup | Install on the PC and phone, sign in | Account, DNS, certificates, a relay to keep patched |

A relay adds an attack surface and a vendor that sees traffic. Tailscale's access rules (ACLs) can further limit the phone to reaching only the PC.

### Rejected options

| Option | Why not |
| --- | --- |
| Native SwiftUI app with TestFlight | Needs the paid Apple Developer account (99 USD a year) and a Mac or paid macOS CI. It would give Siri App Intents and native Face ID, which Shortcuts and WebAuthn cover for free. |
| Tailscale Funnel, port forwarding, `0.0.0.0` | Puts the PC on the open internet |
| A hosted relay or paid push server | Paid or exposes traffic |

## Auth and pairing (as built)

- Dilshan says "pair my phone" (Confirm tier). ARVEX speaks and shows an 8-character code. One pending code, valid 10 minutes, and after 5 wrong tries it stops working.
- `POST /api/pair {code, name}` returns a random token. The PC stores only its hash in `data/phones.json`. At most 10 phones.
- **Differs from the first spec**, which asked for a QR code with about 2 minutes of life. A QR scanner in a web app needs camera permission and a library. A code of 32^8 possibilities with 5 tries is strong enough, and it is shown only when asked. Approver to confirm.
- The Anthropic key, Edge TTS and Whisper stay on the PC. The phone is a thin client and Claude is called only from the PC.
- The token lives in the home-screen app's storage on the phone. Keep the phone locked with Face ID or a passcode.
- Tokens never expire today. Consider asking to re-pair after 90 days idle.

### If the phone is lost

1. Say **"forget my phones"** at the PC. All tokens are removed, open sockets are cut at once, and (with #112) push subscriptions are deleted.
2. Remove the phone from the Tailscale admin console, which cuts its network access.
3. Pair the phones still in use again.

The permission gate still applies to anything a thief might ask: the Blocked tier is refused and risky actions need confirmation. Only the PC can resume tools after the kill switch.

## Voice commands for phone settings

| Say | What happens | State |
| --- | --- | --- |
| "pair my phone" | Shows and speaks a pairing code | Built |
| "forget my phones" | Unpairs all phones, cuts them off | Built |
| "is my phone connected?" | Says how many phones are paired and how many are online | Built (#114) |

## The web app

Installable through the manifest and Add to Home Screen. It covers voice chat, approvals, PC remote control and Web Push (iOS 16.4 or later, only after Add to Home Screen).

Endpoints (as built): `GET /`, `/manifest.webmanifest`, `/sw.js`, `/face/{name}`, `POST /api/pair`, `GET /api/check`, `GET /api/dashboard` (read-only, Bearer token), `POST /api/voice`, `GET /api/audio/{id}`, `GET /api/opening`, `GET /api/ws`.

Messages, PC to phone: `state`, `transcript`, `speak` (with `url`), `stop_audio`, `paused`, `error`, `face`, `level` (throttled to 80 ms), `toolbars`, `pong`. Phone to PC: `hello{token}`, `ask{text}` (1 per second, 2000 characters), `stop`, `stop_all`, `reset`, `ping`.

### Approvals with Face ID (#111, built in #14)

- Messages reuse the confirm card: PC to phone `confirm{id, action, tier, seconds}`, plus `webauthn{challenge, rp_id, cred_id}` for a phone that may approve it (it has a passkey, the tier is `confirm`, `ARVEX_PHONE_HOST` is set and voice lock is off). Phone to PC: `confirm_approve{id, assertion{cred_id, client_data, auth_data, signature}}` (base64url) or `confirm_deny{id}`. `confirm_done{id, result}` closes every card. A refusal comes back as `error{message}`.
- `confirm_approve` never reaches the hub. The phone server checks the assertion (`arvex/passkey.py`) and calls the assistant's `approve_from_phone(id, name)` directly, which checks the question is still open, its tier is CONFIRM and voice lock is off, then answers it with a `PHONE` answer (`arvex/confirm.py`). No socket, including the PC face's, can send that answer.
- Face ID comes from **WebAuthn**: a platform passkey (ES256, attestation `none`, user verification required), free in Safari on the HTTPS `ts.net` origin. "Set up Face ID on my phone" (Confirm tier, PC only) opens a 2-minute window (closed by the first successful registration) and sends `passkey_setup{seconds}`; the phone calls `POST /api/passkey/options` and `POST /api/passkey/register {cred_id, client_data, auth_data, spki, alg}` (Bearer token). The PC keeps the credential id, the public key (DER SPKI), the sign count and the user handle in the phone's entry in `data/phones.json`, so unpairing and "forget my phones" delete it.
- Checks, all required: clientData `type`, challenge (constant time), `origin == https://<ARVEX_PHONE_HOST>`, `crossOrigin` not true, `rpIdHash`, UP and UV flags (and AT on registration, with the COSE key matching the SPKI), the credential id stored for this token, the ECDSA P-256 signature, and a sign count that goes up (0 and 0 is accepted: iCloud passkeys always say 0). Each field is base64url and at most 2 KB. A failure logs a reason code only.
- The challenge is 32 random bytes per question and phone, kept in memory. It is used up by the first attempt, pass or fail, and cleared on `confirm_done`, a new `confirm`, the kill switch and unpairing. A phone that reconnects mid-question is not offered a second one. The first answer wins between voice and phone.
- Only the Confirm tier can be approved this way. STRONG still needs "yes, do it", and the Blocked tier and resuming tools never can. Face ID only proves the person; the permission gate (#47) still decides. This changes the rule that confirmations are spoken only, so **the approver must sign off**, including refusing phone approval while voice lock is on.
- Dependency: no new package. `cryptography` (already locked, through `pywebpush`) is now named in `requirements.txt`. The fallback, if the security review wants it, is the `webauthn` package behind the same functions.

### Push (#112, new)

- Web Push with VAPID. The phone sends `POST /api/push/subscribe {subscription}`, stored next to the device hash.
- Payloads are generic ("ARVEX needs your OK", "Job finished"), never transcripts.
- The VAPID private key is generated on first run into git-ignored `data/`, never committed or logged.
- Dependency choice: `pywebpush`, or by hand with `cryptography`.

### Dashboard and remote control (#114, #115)

They reuse `ask`, `stop_all` and the permission gate. No new endpoint runs a PC action without the gate.

Built (#114): `GET /api/dashboard` returns `online`, `paused`, `battery` (`percent`, `plugged_in`, or null), `cpu`, `memory`, `jobs` (`label`, `status`, `age`), `watchers` (`label`, `age`) and `recent_actions` (the last 10: `time`, `tool`, `decision`, `source`, masked like the action log, never arguments, results or transcripts). It only reads, and a failing source gives null or an empty list. The page (`web/phone/dashboard.js`) polls it every 5 seconds while visible, shows "PC offline" with the last update time when it can't, and sends `stop_all` from one big button; resuming stays at the PC.

Built (#115), Quick actions: `GET /api/quick` lists what the phone may pick (`paused`, installed `apps`, the allow-listed `commands` as `id` + `label`, the `ARVEX_PROJECTS` names). `POST /api/quick` takes one of five kinds (`open_app` + `app`, `run_command` + `command`, `claude_job` + `project` + `task` up to 300 characters, `screenshot`, `lock`); an unknown kind, a missing or extra field, an over-long value or a value not on those lists is a 400, so the phone never sends a path, a shell string or a tool name (`arvex/phone_quick.py`). Each maps to the existing tool and runs through `Brain.run_tool(..., source="phone")`: pause check, gate, confirmer, timeout and the action log with `source: "phone"` (the dashboard tags those rows "· phone"). The phone's voice check is unknown/remote, so a CONFIRM action (the Claude Code job) is asked at the PC, starting "From your phone: ", and voice lock `actions` or `all` refuses it without asking. The phone can never approve: it shows "Waiting for a yes at the PC" from the `confirm` event, and the POST returns `declined` or `timeout` (no answer in 25 s). One action at a time: a running turn, an open question, another quick action or a second tap within 2 s is 409. A screenshot is never saved to disk for the phone; it waits in memory (`ShotStore`: one per token, three in all, 60 s), is fetched from `GET /api/quick/shot/<id>` by the same token only with `Cache-Control: no-store`, and is dropped on pause and on "forget my phones". Voice: "open quick actions" / "close quick actions" open and close the sheet on the phone. Follow-ups: "send a screenshot to my phone" by voice, and a "Sent to phone" mark on the PC's capture flash.

## Shortcuts: "Hey Siri, ARVEX" (#116, new)

- New endpoint `POST /api/ask {text}` with the Bearer token. It waits for the turn and returns `{"reply": str, "actions": [PhoneAction]}`.
- The free Shortcut: **Dictate Text**, **Get Contents of URL** (POST, with the token header), **Speak Text** (the reply), then **Repeat with Each** action.
- `PhoneAction` is an allow-listed `{"kind": "message" | "reminder" | "alarm" | "call" | "open_app" | "directions" | "focus", ...}` with plain fields (`to`, `text`, `when`, `app`, `state`; optional `via`, `number`, `mode`), produced by a phone-tasks skill at Confirm tier. Unknown kinds are dropped.
- The Shortcut carries the action out with iOS's own steps, so it needs **Dilshan's tap or a Shortcut he set up**. ARVEX never sends texts or makes calls itself.
- The token sits in the Shortcut as a text field. **Never share the Shortcut** (or a screenshot of it) with the token inside. If it leaks, say "forget my phones" and pair again.
- Shortcuts calls go through the same Tailscale HTTPS address, so the phone needs Tailscale on.

## What iOS will not allow

- No listening in the background or with the screen locked. ARVEX talks only while the app is open, or when a Shortcut starts it.
- No Live Activities or widgets.
- Push works only after Add to Home Screen.
- No control of other apps.
- Texts, calls, alarms and reminders happen only through a Shortcut Dilshan set up, with his tap.

## Latency, end of speech to first spoken word

| Step | App (target under 2.5 s) | Siri Shortcut |
| --- | --- | --- |
| End of speech | about 0 ms (push to talk) | 300 to 600 ms (iOS dictation) |
| Upload over Tailscale (direct; relay adds 100 to 200 ms) | 50 to 150 ms | 50 to 100 ms |
| Decode and Whisper on the PC | 350 to 700 ms | none |
| Claude, first sentence | 500 to 900 ms | full reply, 1.5 to 3 s |
| Edge TTS first clip, fetch and play | 400 to 600 ms | about 200 ms (Speak Text) |
| **Total** | **about 1.3 to 2.4 s** | **about 2 to 4 s** |

These are estimates, not measurements **[measure]**. The Shortcut path cannot stream, so it misses 2.5 s on long answers. Mitigation: a "keep it short" hint on `/api/ask` turns.

## Risks

| Risk | Mitigation |
| --- | --- |
| Funnel, or serving 8765, by mistake | Host checks as a backstop; the docs say never to run Funnel |
| Token theft (home-screen storage, a shared Shortcut) | Hash on the PC, "forget my phones", Tailscale device removal, the permission gate |
| Tailscale account takeover or outage | Turn on 2FA. The token is a second layer. |
| Pairing code seen or guessed | Single pending code, 10 minutes, 5 tries, shown only on request |
| Phone-side autoplay and background limits | Documented in IPHONE.md: tap once per open |
| Cost | 0 USD. A little more Claude use from the phone, capped by the 1 per second `ask` limit |
| Rollback | Unset `ARVEX_PHONE`, run `tailscale serve --https=443 off` |

## Open questions

1. Confirm the typed code instead of a QR code.
2. Confirm phone approvals with WebAuthn (Confirm tier only) and the new dependencies for WebAuthn and Web Push.
3. Speech to text on the PC (recommended) or in Safari? Siri dictation in a Shortcut is Apple's.
4. Tailscale on the phone full time, or VPN On Demand?
5. Lowest iOS version: 16.4 for push; 17 or later suggested.
6. Should a startup check of `tailscale serve status` exist? It needs a shell call, so the approver and security-reviewer decide.

## Work breakdown

| Ticket | Work | Owner role |
| --- | --- | --- |
| #116 | `/api/ask` with `actions`, the Shortcut recipe and doc | backend-developer, integrations-engineer |
| #116 | Phone-tasks tool emitting `PhoneAction`, short-reply hint | ai-engineer |
| #111 | Approval messages through the gate; WebAuthn register and approve UI | backend-developer, frontend-developer |
| #112 | Push subscription store and sender; push opt-in screen | backend-developer, frontend-developer |
| #114, #115 | Dashboard, remote screens, "is my phone connected?" | frontend-developer, backend-developer |
| Hardening | Exact `ARVEX_PHONE_HOST` match; test that the face server refuses `*.ts.net` | backend-developer |
| Review | Access, auth and Shortcuts sections | security-reviewer |
