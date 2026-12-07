# ARVEX in Sinhala

Design note for Phase 4 (GitHub #285, epic #282). Docs only: no code, settings or model downloads. Building starts after Phase 3, as [phase-2.md](phase-2.md#phase-4-arvex-speaks-sinhala) says. Ticket numbers are the ones in that Phase 4 table.

## The setting

`ARVEX_LANGUAGE=en|si|auto`, default `en`. It lives in `.env`, written with `envfile.set_value` like other settings changed by voice, so it survives a restart, and it loads into `Config.language`.

- `en` and `si` fix the language. `auto`: Whisper detects each utterance, limited to `en`/`si`. Anything else, or a low score, keeps the last turn's language (this session only).
- A mixed sentence counts as `si` if it has any Sinhala words or Sinhala script. ARVEX answers in the main language Dilshan used and keeps tech names in English ("Chrome එක open කළා").
- Event `{"type": "language", "setting": "auto", "active": "si"}` is sent on connect and on every change. The states (idle, listening, thinking, speaking) don't change.

## Voice commands

These are fast-path commands with no Claude round-trip. They need a switching verb **and** a language name, must be short and must not be a question. English commands work in every mode, so there is always a way back.

| Say | Sets | ARVEX says |
| --- | --- | --- |
| "speak Sinhala" / "සිංහලෙන් කතා කරන්න" / "sinhalen katha karanna" | `si` | "හරි, දැන් ඉඳන් සිංහලෙන් කතා කරන්නම්." |
| "switch to English" / "ඉංග්‍රීසියෙන් කතා කරන්න" | `en` | "Right, English from now on." |
| "auto language" / "භාෂාව ඔයාම තෝරන්න" | `auto` | "I'll answer in whichever language you speak." (or the Sinhala twin) |
| "which language are you on?" / "මොන භාෂාවෙන්ද ඉන්නේ?" | none | "English, at the moment." / "දැන් සිංහලෙන්." |
| a switch to the language already on | none | "I'm already in English." / "මම දැනටමත් සිංහලෙන් ඉන්නේ." |

These don't switch and go to Claude as usual: "can you speak Sinhala?", "how do you say thank you in Sinhala?", "translate this to English".

## Where the setting goes

- **Speech to text (#289):** `transcribe_scored(audio, hint, language=None)`, where `None` means detect. `Transcript` gets `.language` and `.language_prob`. `en` keeps `small.en` at its current speed. `si`/`auto` lazily load `ARVEX_WHISPER_MODEL_SI` (chosen by #288). In `auto`, every turn uses the multilingual model, so English turns get slower there.
- **Brain/persona (#293, #291):** one extra block in `SYSTEM_PROMPT`, only when the active language is `si`: spoken Sinhala, "ඔයා", Sinhala script only, tech names in English, every sentence has Sinhala words. For English turns the prompt doesn't change, so prompt caching keeps working.
- **Voice (#290):** the voice is picked per sentence. Sinhala script (U+0D80 to U+0DFF) uses `si-LK-SameeraNeural` and everything else uses Ryan. `synthesize(text)` keeps its signature. Kokoro has no Sinhala, so offline the reply shows as a caption and ARVEX says one English line: "I can't reach the Sinhala voice offline, so the answer is on screen."
- **Face font (#295):** bundle Noto Sans Sinhala locally (OFL, works offline), put it in `--font` after Segoe UI, set `lang="si"` on lines with Sinhala script, and use `--lh-si: 1.6` so vowel signs aren't clipped. Add an `EN` / `සිං` / `AUTO·සිං` chip. State colours don't change.
- **Wake word and hotkey (#292):** `WakeWordMatcher` also accepts Sinhala-script spellings (e.g. ආර්වෙක්ස්). Hotkeys don't change. Note: `wake._WORD` (`[^\W_]+`) splits Sinhala words at vowel signs, so it has to be fixed here too.
- **Spoken confirmations (#294):** see below. Each fixed line (`ASK_CONFIRM`, `CANCELLED_*`, `NOT_CAUGHT`…) gets a Sinhala version, used when the active language is `si`.

## Confirmations stay as safe as English

- **Yes:** ඔව් / "ow" / "ow karanna", plus any English yes. **Strong yes:** "ඔව්, කරන්න" / "ow, karanna" (the same as "yes, do it"). **No:** නෑ / එපා / නවත්තන්න.
- **Never a yes:** හරි ("right?", "okay…"), ආ, ම්, ඔව්ද?, "ඔව් ඔව්, ඉන්න".
- Each phrase has to match in full, as `_YES`/`_NO` do today. Anything else, low STT confidence or silence cancels: "මට පැහැදිලි ඔව් එකක් ඇහුණේ නෑ, ඒ නිසා නැවැත්තුවා." Voice lock and the tap rules don't change.
- **Checked:** `memory._plain` drops Sinhala vowel signs, the hal mark and ZWJ (Mn/Mc/Cf), so "නෑ" becomes "න" and "ඔව්, කරන්න" becomes "ඔව කරන න". #294 must NFC-normalise and keep those characters, with tests.

## Spike #288: what it must answer

Which free model reaches the pass mark on Dilshan's PC?

- **Compare:** faster-whisper `large-v3` and `large-v3-turbo` (MIT), community Sinhala Whisper fine-tunes converted to CTranslate2, and Meta MMS-1b-all (CC-BY-NC 4.0, personal use only).
- **Pass mark:** CER ≤ 15% and WER ≤ 30% on about 30 of Dilshan's own clips (10 of them mixed), the wake word heard in at least 9 of 10 Sinhala clips, and at most 1.5 s to transcribe a 5 s clip on his GPU. Also report CPU time and VRAM with `small.en` loaded too.
- **Clips:** kept in `data/sinhala-clips/` (git-ignored), recorded only with Dilshan's consent, never in the repo or a PR, and deleted after the spike.

Latency budget to first sound in Sinhala: end of speech 0.6 s + STT ≤ 1.5 s + Claude's first sentence ≤ 1.2 s + Edge TTS ≤ 0.5 s = **≤ 3.8 s**, with the thinking face showing the whole time.

## Ticket map

The same as the Phase 4 table in `phase-2.md` (#283, #285, #286, #288 to #298), with no changes. The design notes asked for #292 to depend on #288. It already does, through #289. The `_plain` fix belongs to #294 and the `_WORD` fix to #292.

## Out of scope

Code, settings or downloads in this PR. Recording or training on Dilshan's voice beyond the spike clips. Tamil and other languages, translation mode, Sinhala on the iPhone or TV. Paid STT/TTS.

## Risks

- **Whisper is weak at Sinhala.** If nothing passes #288, ship Sinhala replies (voice and face) with English input, and say so.
- **Slower and costlier replies:** more tokens per Sinhala word and a bigger STT model. On CPU only, `si` may be too slow. `auto` also slows English turns.
- **Sinhala with the local model (#296)** may be poor. Fall back to Claude, or to English when offline.
- **No Sinhala voice offline** (Edge only).
- **Rollback:** `ARVEX_LANGUAGE=en` or "switch to English". Every change sits behind the setting, and the English paths stay the same.

Sign-off from Dilshan: the yes/no lists (හරි left out), the "ඔයා" register, and a native speaker checking every Sinhala line before #293/#294 ship.
