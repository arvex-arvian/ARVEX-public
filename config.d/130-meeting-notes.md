## Meeting notes: what ARVEX hears

Meeting notes can listen to your microphone, the computer's sound (the other people in a Meet or Teams call), or both mixed.

| Setting | Meaning |
| --- | --- |
| `ARVEX_NOTES_SOURCE` | `mic`, `pc` or `both` (default). Anything else means `both`, with a warning in the log. |
| `ARVEX_NOTES_LOOPBACK_DEVICE` | Output device whose sound is captured, by number or name. Blank is the default output. |
| `ARVEX_NOTES_MODEL` | Whisper model that writes the meeting transcript. Default `base.en`, which keeps up on a CPU. A model different from `ARVEX_WHISPER_MODEL` gets its own copy (about 150 MB for `base.en`, 2 CPU threads), so "ARVEX, stop notes" is never held up; the same model is shared. Lines look like `[hh:mm:ss] text`, are kept in memory while notes run, and their times are approximate. |
| `ARVEX_NOTES_LOCAL_ONLY` | `1` means a meeting transcript never goes to Claude: when notes stop, ARVEX reads a rough list of likely action items, written on this PC. Default `0`: Claude (`ARVEX_SUMMARY_MODEL`) writes the summary, about $0.002 for a one-hour meeting. Say "notes local only on" or "off" to change it; it is read when the notes stop. |
| (saved notes) | No setting. When notes stop, the meeting is saved as `data/meetings/YYYY-MM-DD-HHMM-<name>.md` (next to `ARVEX_DB_PATH`) with a row in the local database. The folder follows `ARVEX_DB_PATH`: only the default `data/` is git-ignored. Nothing is uploaded. Delete the `.md` file and ARVEX no longer reads that meeting back. `ARVEX_NOTES=0` turns saving off with the rest of the notes, and ARVEX says "Notes are switched off." when you ask for them. |
| `ARVEX_NOTES_KEEP_AUDIO` | `1` keeps the audio as `.wav` files under `data/meetings/<meeting>/` (git-ignored). Debug only; `0` keeps none. |
| `ARVEX_NOTES_KEEP_DAYS` | Off by default: notes are kept until you delete them by voice. Set a number of days (at least `1`) and older notes are deleted, without asking, when ARVEX starts; "delete old meeting notes" uses it too. A bad value keeps every note, with a warning. Kept debug audio older than a day is always removed at start. |

Say the wake word, then "Take notes from my mic only", "Take notes from PC sound only" or "Take notes from both" (also "Notes from mic and PC sound", "Meeting notes both", "Use PC sound only for notes"). ARVEX confirms in one line. It applies to the next meeting, and cannot change while one is running. "Take notes for ..." always starts a meeting instead.

If one source is missing, ARVEX tells you once and carries on with the other. If both are missing, notes do not start.

With a headset, your microphone hears only you and the computer's sound carries your colleagues, which is the intended set-up. Without a headset, speakers leak colleagues into the microphone and some words appear twice. Tell the people in the meeting that it is being noted.

