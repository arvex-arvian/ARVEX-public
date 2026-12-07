| `ARVEX_NOTES` | `1` | Meeting notes sessions ("ARVEX, take notes"). `0` switches them off |
| `ARVEX_NOTES_MAX_MINUTES` | `60` | A notes session ends by itself after this many minutes (1 to 480), or after 10 quiet minutes |
| `ARVEX_NOTES_HOTKEY` | `ctrl+alt+n` | Starts a notes session from idle and stops one. The main hotkey also stops one |
| `ARVEX_WHISPER_MODEL` | `small.en` | `tiny.en` (fastest), `base.en`, `small.en`, `medium.en` (most accurate, slow on CPU). If it can't load (for example it can't download yet), ARVEX uses `base.en` for now, keeps retrying the wanted model in the background, and `--check` warns |
| `ARVEX_WHISPER_BEAM_SIZE` | `5` | `1` is fastest; `5` understands accents better |
| `ARVEX_WHISPER_DEVICE` | `auto` | `auto`, `cpu` or `cuda` |
| `ARVEX_WHISPER_COMPUTE_TYPE` | `int8` | `int8` for CPU; `float16` is faster on an NVIDIA GPU |
| `ARVEX_MISHEAR_LOG` | `on` (since #1065) | On, ARVEX keeps a text-only note (`data/mishears.jsonl`, newest 500) of what ARVEX misheard whenever you correct it, and offers to add a word you corrected twice to `fixups.txt`. These notes are what the accent fine-tune will learn from (#1065 step 2, not built yet). The first time a correction is noted, ARVEX says so once and asks whether to stop; only a clear "yes" turns it off. `off` stops it; an older `.env` copied with `off` keeps it off until you change it or say "start learning from my corrections". Nothing leaves the PC. "Start / stop learning from my corrections" (or "stop learning from me") changes it by voice and is remembered (`data/mishears.json`), winning over this value |
| `ARVEX_STT_MIN_CONFIDENCE` | `0.35` | Below this (0 to 1) ARVEX reads back an action and asks "Did you mean...?" before acting. Plain chat is answered straight away ("I heard: ..."), and after noise ARVEX says "Sorry, I didn't catch that. Say it again?" and listens once more without the wake word (a second noise answer gets "Sorry, I didn't catch that." and ARVEX goes idle). `0` turns the check off for good. "Check with me more/less often" moves it by voice and is remembered |
| `ARVEX_MIC_DEVICE` | (default mic) | Number or name from `--list-mics` |
| `ARVEX_VAD_THRESHOLD` | `2.5` | How much louder than the room speech must be. Raise in noisy rooms |
| `ARVEX_SILENCE_SECONDS` | `0.6` | Pause that ends what you're saying |
| `ARVEX_MAX_UTTERANCE_SECONDS` | `15` | Longest single utterance |
