# Phone calls ("ARVEX, call the restaurant")

Status: design for the next phase (v0.10.0, ticket #1341). Nothing is built yet. Source: a public reel by @zubair_trabzada (Instagram `DboqOSvEj_b`) that Dilshan asked for. What it shows is written up in `dilshans-requests/`; this page only says how ARVEX would do the same.

Dilshan picked plan A+C from the preview page (`arvex-phone-assistant-preview.html`): C, the call card and coach, comes first, then A, the speakerphone bridge. Everything is free. No paid phone service or telephony provider is used anywhere: calls go out on Dilshan's own phone and phone plan.

## What the user gets

Dilshan says "ARVEX, call the restaurant and book a table for three at 7pm tonight". ARVEX finds the number, writes a short call script, reads the number and goal back, and waits for a yes. Dilshan dials from his own phone.

- **Phase 1 (C, call card and coach):** Dilshan talks on the call. ARVEX shows the script and the live call card, listens to the call, shows what the other side said, and suggests lines. He speaks, or taps a line for ARVEX to say.
- **Phase 2 (A, speakerphone bridge):** Dilshan dials, puts the phone on speaker next to the laptop, and ARVEX does the talking. It listens through the laptop mic and speaks through the laptop speakers in the same British voice ARVEX always uses.

Either way ARVEX reports back by voice and on the face screen. If the business offers something different (7pm full, 8pm free), ARVEX asks Dilshan, and the second call happens only after a yes.

## Pieces

| Piece | What it does | Where it goes |
| --- | --- | --- |
| Call skill | Understands "call X for Y", finds the number in contacts, asks for a missing one | `arvex/skills/phone_call.py` |
| Call script | A short brief for the call: who ARVEX speaks for, the goal, the limits (time, party size, budget), what it may not agree to | `arvex/calls/script.py` |
| Call coach (C) | Listens to the call, shows what the other side said, suggests the next line, speaks a line when Dilshan taps it | `arvex/calls/coach.py` |
| Speakerphone bridge (A) | Mic listening, turn-taking and an echo guard, so ARVEX does not hear itself through the phone | `arvex/calls/bridge.py` (an interface, with a fake behind it for tests) |
| Call loop (A) | Speech to text on the other side, Claude decides the reply, TTS speaks it, ends when the goal is met or a limit is hit | `arvex/calls/session.py` |
| Call card | Dialing, On the call, Ended, Redial, Booked, with a summary and a booked or call-back-needed tag. A big Hang up button | `web/` card plus a `call` event on the hub |
| Calls panel | Every call on ARVEX HQ: who, goal, stage, outcome, notes | HQ |
| Call log | One record per call: number, goal, outcome, transcript | `data/calls.json` (git-ignored) |

The card, stages and rules are the same for C and A, so nothing built for phase 1 is thrown away. The bridge reuses the existing wake word, speech to text and TTS. The particle face shows LISTENING and SPEAKING during a call, with the call card beside it.

The weak spot of the bridge is echo and room noise, so it needs a quiet room.

## Rules

1. **Dilshan approves every call.** ARVEX reads the number and goal back and waits for a yes, using the same confirm flow as other outward actions (`arvex/confirm.py`). A second call about the same goal needs a fresh yes. ARVEX also asks before it books, pays or gives personal details.
2. **Never invent a number.** ARVEX only uses a number from contacts or one Dilshan gave. If there is none on record, it asks for the name and city, or says it cannot. It never guesses a number.
3. **ARVEX says it is an AI assistant** at the start of the call, and says who it speaks for: "I'm ARVEX, an AI assistant calling for Dilshan."
4. **Limits:** a maximum call length, a maximum number of calls per day, and an allowlist of what kinds of calls are allowed (bookings and enquiries first). A monthly spend cap on the Claude usage of calls, in the same style as `arvex/spendcap.py`.
5. **Stop at any time:** a Hang up button on the card and a "stop" voice word.
6. **Recording stays off.** Recording and disclosure laws differ by country and state. Recording stays off until Dilshan has checked the rules for the places he calls, then it is a setting with the disclosure line spoken first. Needs a legal check; this page does not give legal advice.
7. **Tests never place a real call.** The bridge interface has a fake that plays scripted audio.

## Build order (one small PR each)

Phase 1, C:

1. Call log, limits and the spend cap. No real calls.
2. Call skill: parse "call X to do Y", contact lookup, never invent a number.
3. Call script writer and the confirm-before-commit loop.
4. Call card on the face screen.
5. Call coach: show what the other side said, tap a line to speak it.
6. Calls panel on ARVEX HQ.
7. Safety: AI disclosure line, hang-up word, recording off by default.

Phase 2, A:

8. Bridge interface and fake: mic listening, turn-taking, echo guard, driven by scripted audio.
9. Call loop on the fake bridge.
10. One test call to Dilshan's own phone, in a quiet room.
11. Callback-and-confirm flow for "they offered 8pm".

Option B, letting the PC carry the call over Bluetooth with no speakerphone, was researched in #1363: [not feasible with free, built-in pieces](phone-calls-bluetooth.md), so A stays the path.
