# Roadmap

ARVEX is built in phases, one after another. Each phase is a GitHub milestone with an epic, and every item is a small ticket that is done when its PR is merged. The full ticket tables, dependencies and work order are in [design/phase-2.md](design/phase-2.md).

| Phase | What ARVEX gets | Epic |
| --- | --- | --- |
| Phase 1 (done, v0.0.1) | Ears, a brain, a voice and a face: wake word or hotkey, local speech-to-text, Claude with a persona, a free British Edge voice, and the holographic face | - |
| Phase 2 | Hands: tools with spoken confirmation, alerts on Telegram and ntfy, watchers, PC control, files, web, email and calendar, reminders, memory, vision, four monitors, voice ID and voice lock, and developing ARVEX by voice | #43 |
| iPhone app (free) | A home-screen web app, Face ID approvals, push alerts, and Siri through free Shortcuts ([design](design/iphone.md)) | #102 |
| Phase 3: ARVEX's own model | Fully offline: a local brain first and Claude only for hard questions, local voice and vision, a fine-tuned ARVEX model, and one-click installers (one with the brain inside) | #161 |
| Phase 4: ARVEX speaks Sinhala | Sinhala and mixed Sinhala and English, a free male Sinhala voice, and Sinhala on the face | #282 |
| Phase 5: ARVEX on the TV | The face on Dilshan's Hisense TV by HDMI or Miracast, alerts on the TV, and TV control ([design](design/tv.md)) | #316 |

Everything stays free: no paid services or subscriptions. The one running cost is the Claude API, and Phase 3 makes it optional. The [hybrid brain plan](design/hybrid-brain.md) (#684) pulls the free part forward so ARVEX keeps working for free when the Claude credit ends on 2026-11-28.

## Product themes

The product manager picks new features from these themes (`office-ideas.yml`), and every feature ticket names its theme. At least half of each ideas run is features. Update this list when Dilshan's priorities change.

| Theme | What it means | Examples |
| --- | --- | --- |
| Feels premium | ARVEX looks and feels like a finished product, not a script | Its own app window (#543), a steady 60 fps face (#544), instant startup, a reply that starts speaking within 1.5 s |
| JARVIS abilities | What Iron Man's JARVIS does in the films that ARVEX can't yet | Running the PC by voice, a morning briefing, info on the screens around Dilshan, reminders and timers, music |
| Hands-free | Everything Dilshan can change also works by voice | A voice command for every setting, face and voice |
| Trust | ARVEX is safe to leave running | Voice lock, the "ARVEX, stop" kill switch, nothing leaves the PC before the wake word |
| The phases | The next phase in the table above | The iPhone app, the offline brain, Sinhala, the TV |

What Dilshan sees on the PC goes in [product/field-notes.md](product/field-notes.md), which the product manager reads every run. The pinned **New features: live list** issue shows new feature ideas, what is being built and what shipped this week, and the office keeps it up to date (`scripts/feature_list.py`).

## Later ideas

These came from the first plan and are not tickets yet. The ideas run (`office-ideas.yml`) can turn them into proposals.

- A trained wake-word model (openWakeWord) for lower CPU use and fewer false wakes.
- Barge-in: interrupt ARVEX just by talking over it, with echo cancellation.
- A faster first word with streaming text-to-speech.
- Voice and personality settings in the face.
- A system tray icon and "ARVEX, go to sleep".
- A smart home bridge (Home Assistant) and a tablet face. A face on another device breaks the 127.0.0.1-only rule, so it needs a design note and a security review first: off by default, a pairing code, Origin checks, and no audio or transcripts on the network (the TV design note, #80 (was GitHub #319), sets the pattern).
