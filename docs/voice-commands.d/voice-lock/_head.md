## Voice lock

Needs a saved voiceprint (`python -m arvex --enroll-voice <wav>`). `ARVEX_VOICE_LOCK` in `.env` is the setting that stays; these commands last until ARVEX restarts. Stop commands ("stop", "emergency stop") are never locked.

While voice lock is on, the yes to "Shall I go ahead?" must be your voice too. A bare "yes" is often too short to check, so ARVEX asks once: "Say 'yes, go ahead' so I know it's you." Another voice saying yes cancels ("That yes wasn't your voice"), and a second unclear yes cancels and suggests the hotkey. Anyone can say no; a tap on the hotkey or the face still works as before.

| Say | What happens |
| --- | --- |
