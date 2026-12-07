# Voice ID, voice lock and voice clone

Design note for #127. Docs only: no code, no model downloads, no new dependencies. Part of the Phase 2 "Your voice" tickets in [phase-2.md](phase-2.md).

Numbers marked **[measure]** are not verified. They are placeholders to be measured on Dilshan's PC (CPU, and the GPU if he has one) before anything is built on them. Sources are linked; check licences again when a ticket picks an engine, because projects change them.

## Decisions for Dilshan

1. Voice lock engine: **SpeechBrain ECAPA** (recommended) or Resemblyzer.
2. Voice clone engine: **OpenVoice v2** (recommended). F5-TTS if he has an NVIDIA GPU. XTTS-v2 last.
3. Accept that voice lock is one factor, not proof, against a replayed or cloned voice (see Privacy and security).
4. Question: which GPU does the PC have, if any? It decides whether F5-TTS is worth trying.

## Voice ID: what it solves

ARVEX should act only on people Dilshan enrolled. Without voice ID, any sound that contains the wake word counts. Voice ID ignores:

- **ARVEX's own voice.** ARVEX already mutes the mic while it speaks, so this is a second line of defence.
- **The TV and other audio.**
- **Strangers and visitors**, unless enrolled (see family profiles below).

### Where it sits in the listen path

Today a mic segment goes to speech to text (the wake check, then the command in LISTEN mode). Voice ID is one more module, `arvex/voiceid.py`, with no new service:

```python
class SpeakerVerifier(Protocol):
    def embed(self, audio: np.ndarray, sr: int = 16000) -> np.ndarray: ...
    def score(self, audio: np.ndarray, profile: str | None = None) -> VoiceMatch: ...

@dataclass(frozen=True)
class VoiceMatch:
    speaker: str | None
    score: float
    seconds: float
    verdict: Literal["match", "unsure", "reject"]
```

- It runs on the same segment as speech to text, in a worker thread in parallel, and only after the wake word or hotkey. No audio leaves the PC before then (CLAUDE.md).
- Wake detection stays a text match. Voice ID gates what ARVEX *does*, not whether it wakes.
- A `reject` segment is dropped before Claude. The log says "ignored", never the transcript.
- Both engines sit behind `SpeakerVerifier`, so swapping one for the other is a config change.

### Family profiles (#252, #253, #254)

Profiles are stored as `{id: [embeddings]}`. The best matching id is passed on as the speaker of the event. What each profile may do is the permission model of #254; this note does not design it. Voice lock for actions (#130) and confirmations (#131) use the same verifier with the `dilshan` profile.

### Own-voice filter (#252)

`arvex/ownvoice.py` stops ARVEX hearing itself on laptop speakers. One gate, `Assistant`'s wake check and `_listen` (which barge-in and follow-up both use), runs on every segment that starts while a clip plays or within `ARVEX_ECHO_WINDOW_SECONDS` (1.5 s) after the last one ends.

1. **Text check:** the transcript is close to ARVEX's last two sentences (three words or more).
2. **Voiceprint check:** only with `torch` and `speechbrain`. ARVEX synthesises five fixed lines with its current voice and stores the embedding as profile `arvex` in `data/voice/arvex/` (with `voice.txt`, the voice it was made from; it is rebuilt only when that changes). A segment is dropped when it scores at or above `ARVEX_SELF_VOICE_THRESHOLD` against it, unless a `dilshan` profile scores higher. It runs in a worker thread beside speech to text and waits at most 150 ms, then fails open. With the cloned voice the check is skipped, since that voice is Dilshan's own.

A dropped segment never starts a turn and never moves the follow-up deadline. The barge-in stop decision stays level-based; an echo can still cut ARVEX off, but it can no longer become a turn. The log says "ignored ARVEX's own voice (text|voiceprint)" and nothing else. Roll back with `ARVEX_ECHO_WINDOW_SECONDS=0`; delete `data/voice/arvex/` to drop the voiceprint.

## Voice lock: ECAPA vs Resemblyzer

| | SpeechBrain ECAPA-TDNN | Resemblyzer |
| --- | --- | --- |
| Accuracy | Higher. Model card reports about 0.9% EER on VoxCeleb1-O | Older GE2E model; no official EER; weaker on short or noisy clips **[measure]** |
| Embedding and size | 192 numbers; tens of MB; needs `torch` and `speechbrain` | 256 numbers; smaller; needs `torch` |
| CPU speed (3 s clip) | About real time or better **[measure]** | Faster **[measure]** |
| Licence | Apache-2.0 | Apache-2.0 |

Sources: [speechbrain/spkrec-ecapa-voxceleb](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb), [Resemblyzer](https://github.com/resemble-ai/Resemblyzer).

**Recommendation: ECAPA.** The lock is a security gate, so accuracy beats size. Resemblyzer is the fallback if `torch` plus `speechbrain` proves too heavy on Windows.

### Threshold and tuning

Starting values, using cosine similarity (placeholders **[measure]**):

- `match` at 0.55 or above.
- `reject` below 0.40.
- `unsure` in between.

How they are tuned: a later script scores held-out clips of Dilshan against clips of family, the TV and ARVEX's own voice, reports false accepts and false rejects, and picks the threshold for about 0.1% false accepts. Tuned values go in config, not code. Rules that do not change with tuning:

- Clips under about 1 second never count as `match` for locked actions.
- Adaptive enrolment is off. It lets an attacker slowly drift the profile.
- If the verifier fails to load or crashes, the lock **fails closed**: Confirm and stronger tiers are refused, Safe tier still works.

### When the match is unsure, with a cold, or in noise

| Situation | Safe tier (time, weather) | Confirm and stronger tiers |
| --- | --- | --- |
| `match` | Runs | Runs, after the usual confirmation |
| `unsure` (also a cold, or low signal-to-noise from the segmenter's noise floor) | Runs | Ask once: "I'm not sure that was you, please say that again." A second `unsure` refuses and says so, then suggests the hotkey |
| `reject` | Ignored silently | Ignored silently |

A cold or a noisy room causes false rejects, which are safe: ask again, or use the hotkey. The fix is never "lower the threshold"; re-enrol in that condition instead.

## Voice clone

Free and local only. No ElevenLabs or other paid or cloud voice services. Edge TTS stays the fallback voice.

| | OpenVoice v2 | F5-TTS | XTTS-v2 |
| --- | --- | --- | --- |
| Quality | Good timbre transfer, slightly synthetic | Most natural | Good, clones from a few seconds |
| Speed with a GPU | Fast **[measure]** | Faster than real time **[measure]** | About real time **[measure]** |
| Speed on CPU only | Usable **[measure]** | Probably too slow **[measure]** | Several times slower than real time **[measure]** |
| Licence | MIT | Code MIT, **weights CC-BY-NC** (non-commercial) | **Coqui Public Model Licence, non-commercial**; Coqui has shut down |

Sources: [OpenVoice](https://github.com/myshell-ai/OpenVoice), [F5-TTS](https://github.com/SWivid/F5-TTS), [XTTS-v2](https://huggingface.co/coqui/XTTS-v2). Non-commercial terms are fine for a personal assistant for one person, but they block ever sharing or selling ARVEX with that voice.

### Recommendation

**OpenVoice v2.** Permissive licence, lightest, and it layers Dilshan's timbre over an Edge voice, so it fails back to plain Edge TTS cleanly.

Alternatives, in order:

1. **F5-TTS** if Dilshan has an NVIDIA GPU: the most natural result.
2. **XTTS-v2** last: restrictive licence and an abandoned project.

The clone is a TTS provider with the same interface as `arvex/tts.py`, so sentence streaming and the face's audio levels keep working. The spike (#128) measures all three on his recording before #133 builds one.

**Rule enforced in code (#133):** the cloned voice speaks only as ARVEX to Dilshan. It is never used for calls or messages to other people.

### Latency budget (end of speech to first spoken word)

| Step | Budget |
| --- | --- |
| Voice ID | 150 ms or less on CPU, in parallel with speech to text, so about 0 added **[measure]** |
| Speech to text and Claude first sentence | Unchanged |
| Clone TTS first sentence | 700 ms or less, otherwise that reply uses Edge TTS **[measure]** |

Models load at start-up; the clone loads only when enabled.

## Recording guide

What Dilshan records, once the enrolment tickets (#129, #255) exist:

| | Voice ID | Voice clone |
| --- | --- | --- |
| Length | 1 to 3 minutes of normal speech, in 5 to 10 clips | 1 to 3 minutes of clean speech, one voice only |
| Format | WAV, 16 kHz, mono, 16-bit | WAV, 24 or 48 kHz, mono |
| Rooms | One quiet room and one normal room | One soft, quiet room |
| Avoid | Music, TV, other people | Music, echo, background noise, other people |
| Mic | The mic he normally uses with ARVEX | The same mic |

Tips: headset mic about 10 to 15 cm from the mouth, a soft room (curtains, carpet), varied sentences at normal pace, no whispering or shouting.

### Where files are kept

- In a git-ignored folder, `data/voice/<profile>/`. The path is a setting listed in `.env.example` without a value. The ticket that first creates the folder must add `data/` to `.gitignore`.
- Recordings are WAV files; voice ID embeddings are `.npy` files.
- Never committed, never uploaded, never written to logs, and kept out of the Telegram and iPhone paths.
- The folder is readable only by Dilshan's Windows account.

### Deleting them

- By voice: "ARVEX, forget my voice" (Confirm, strong tier: needs "yes, do it").
- By hand: delete the `data/voice/` folder. That removes everything, including the clone voice.

## Privacy and security

- **Mic behaviour is unchanged.** No audio leaves the PC before the wake word or hotkey. Voice ID and the clone run locally. Model files are downloaded once, from the official source, at a pinned version with a checksum.
- **Embeddings are biometric data.** Stored locally with user-only permissions, no cloud backup, never in prompts sent to Claude.
- **Replay and cloned audio.** ECAPA does not detect a recording of Dilshan or a clone of him. Mitigations:
  - The voice lock is one factor, not proof.
  - Blocked-tier actions never run on voice alone.
  - Confirm, strong also needs the hotkey (or the passkey from #111 when remote).
  - ARVEX mutes the mic while speaking, so it cannot approve its own requests.
  - The clone voice gets its own profile, so ARVEX's cloned voice is rejected as a speaker.
  - Residual risk: someone with a good recording of Dilshan and speakers near the mic could pass `match` for Safe and Confirm actions.
- **Misuse of the clone.** Enforced in code to speak only to Dilshan as ARVEX (see above).
- **Pending review:** security-reviewer to check storage, deletion and misuse before this note is final.

## Risks and rollback

- Windows: `torch` is large; audio must be resampled to 16 kHz; GPU driver variance.
- Licences: the non-commercial terms above. No dependency is added by this note.
- Flags `voice_id.enabled` and `voice_clone.enabled`, both off by default, keep today's behaviour. Deleting `data/voice/` removes all personal data.

## Who builds what next

- voice-engineer: verifier, enrolment and tuning (#129, #252, #253, #255).
- prototyper with voice-engineer: try the clone engines (#128).
- backend-developer: flags, speaker on events, the ask-again flow, data folder (#130, #131).
- ai-engineer: pass the speaker to the permission gate, no biometrics in prompts (#47, #254).
- ml-engineer: measure false accepts, false rejects and latency to fix the thresholds above.
