# Meeting notes mode

Design note for #351. Docs only: no code. The tickets #353 to #365 under #349 build from this. Runs entirely on Dilshan's PC, with no dependency on the office or cloud sessions.

## Decisions for Dilshan

1. Retention: 30 days or keep until deleted? Not decided yet. Until Dilshan says, notes are **kept until deleted**; `ARVEX_NOTES_KEEP_DAYS` turns on deleting old notes at start-up (#360 review).
2. Default: stop by voice ("ARVEX, stop notes") is allowed during a meeting, the one wake-word command. Say if you want hotkey-only.
3. Spoken "Notes are on" at start, or silent start with only the recording sign?

Until answered, builders use: keep until deleted, stop allowed, spoken one-liner.

## Before you use this at work

Not legal advice. Read this first:

- Check your employer's rules on recording or transcribing meetings.
- Tell the people in the meeting.
- Do not use it where recording is not allowed.
- Work content in personal tools (Claude, Claude Code) may need your employer's OK.

## Voice phrases

| Action | Phrases | ARVEX says |
| --- | --- | --- |
| Start | "take notes for <topic>", "start meeting notes", "record this meeting" | one short line, wording by conversation-designer (#353) |
| Stop | "ARVEX, stop notes", "ARVEX, end the meeting" (wake word always required), or the hotkey | one short line, then the summary is made |
| Local-only | "notes local only on" / "off" | confirms the new mode |
| Delete | "delete the last meeting notes", "delete notes from <day or topic>", "delete today's standup notes", "delete all meeting notes" | names the topic and day (or the count) and waits for "yes, do it" (STRONG) |

Bare phrases such as "that's all" are never stop phrases while notes run: people say them in meetings. Every later ticket lists these phrases in its acceptance criteria. Local-only can be switched before a meeting starts; during one it applies to the summary at stop.

## The `notes` state

- Add `notes` to `hub.STATES` (idle, listening, thinking, speaking, **notes**), driven by a `hub.notes_active` flag.
- Start: idle or listening, then notes. Stop: notes, then thinking (summarizing), speaking (result), idle.
- The wake detector runs on the same mic frames `DualCapture` reads (one stream, fanned out; the device is not opened twice). The transcript is never matched against commands.
- Wake word during a meeting is **ignored**, except when followed by a stop phrase ("ARVEX, stop notes"), and the hotkey, which stop. No other commands run, so no model contention.
- ARVEX speaks only the start and stop lines during a meeting.
- The face shows a recording sign for as long as the flag is set (look: ui-designer, #356). A watchdog clears the flag if the notes worker dies, so the sign never lies.
- WebSocket: `{"type":"state","state":"notes"}` and `{"type":"notes","active":true,"sources":["mic","system"],"local_only":false,"lag_s":4}`; on stop `{"type":"notes","active":false}`. `level` events keep flowing.

## Audio sources

- **Mic** via `sounddevice`.
- **PC sound** via WASAPI loopback of the default output. The prototyper confirms this on Windows 10 and 11 before #354.
- Both mixed to mono 16 kHz float32.
- One source missing: continue with the other and say so once. Both missing: do not start, and say why.
- Output device changes mid-meeting: reopen loopback on the error. Bluetooth profile switch cuts the mic: warn and continue.
- Streams open only after a confirmed start and close on stop, crash or exit.

## Transcription

- Split on silence with the existing `SpeechSegmenter`, at most 30 s per chunk, queued to one worker that shares the Whisper lock.
- Default model `small.en` int8; `ARVEX_NOTES_WHISPER_MODEL` overrides.
- Target: real-time factor under 0.5 and queue lag under 20 s, without freezing the rest of ARVEX. Above 60 s lag, drop to `base.en`.
- Audio exists only as in-memory buffers, dropped after each chunk.
- Reuse the existing `WhisperTranscriber._decode_lock` (`arvex/stt.py`), not a new lock.
- After each chunk the text is appended to `transcript.md` (text only, flushed), so a crash or power loss keeps the transcript so far. Test: kill the worker mid-meeting, the partial text is on disk.

## Summary

- Made after stop only. Sections: **Decisions**, **Action items** (owner; due date only if said), **Blockers**.
- Claude gets the transcript text plus a fixed instruction, nothing else. The topic and title go too, so they count as text sent to Claude. The transcript is untrusted input: the prompt says to ignore instructions inside it, and action items are only offered (see below). Very long transcripts are split, then merged.
- Local-only skips Claude: it writes the transcript plus a rough keyword list of likely action items, labeled "rough, not summarized".
- Budget: stop to "notes saved" under 15 s for a 1 hour meeting with Claude, under 3 s local-only. Start phrase to recording sign under 1 s. Voice delete under 1 s.

## Storage

- One file per meeting, `data/meetings/YYYY-MM-DD-HHMM-<slug>.md` (title, summary sections, transcript), plus a row in the `meetings` table of `arvex.db` (topic, slug, times, local_only, action item count, summary; never the transcript).
- Debug audio only with `ARVEX_NOTES_KEEP_AUDIO=1`: `data/meetings/<YYYYMMDD-HHMM-slug>/chunk-NNNN.wav`. Nothing links that folder to the `.md`, and its minute can be one earlier.
- `data/` is already git-ignored (checked: no `.gitignore` change needed).
- Pruned at startup (#360), on the skill's worker thread: `.wav` files older than a day, and notes that started more than `ARVEX_NOTES_KEEP_DAYS` ago only when that is set (off by default). "Delete old meeting notes" removes notes older than that, or 30 days, after "yes, do it". A voice delete removes the `.md` first, then the row, then the meeting's `.wav` files. Only `*.wav` files are removed from an audio folder, then the folder if empty; never a whole tree, never through a symlink.
- The slug comes from speech or model output, so it is untrusted: reduce it to `[a-z0-9-]`, max 40 chars. `delete` and `prune` resolve the path and refuse anything not under `data/meetings/`.
- `ARVEX_NOTES=0` disables the feature. Deleting `data/meetings/` removes all data.

## Action items

Offered, never auto-created:

- To-dos (#93).
- Reminders (#90), for items with a date.
- Follow-up work (#361).
- Anything that sends a message needs the spoken confirmation from #48, every time.

## Interfaces (proposed)

```python
# arvex/notes/session.py
class NotesSession:
    async def start(topic: str, local_only: bool) -> None
    async def stop() -> MeetingRecord
# arvex/notes/capture.py
class DualCapture: ...  # yields (source, float32 mono 16k frames); .sources
# arvex/notes/summarize.py
async def summarize(transcript: str, brain, local_only: bool) -> Summary
# arvex/notes/store.py
def save(...) -> SavedMeeting | None; def delete(meeting) -> bool; def delete_all() -> int; def count() -> int
def prune(now, keep_days: int, audio_hours: float = 24.0) -> tuple[int, int]  # (notes, wav files)
```

## Privacy rules (testable)

1. No raw audio is saved by default and none leaves the PC. Test: no `.wav` or `.mp3` anywhere after a fake meeting.
2. Only text goes to Claude. Test: patch the network; only the summary call fires, and none in local-only.
3. No audio before the wake word or hotkey is kept. Test: no capture stream is opened before a confirmed start, and the existing pre-wake buffer is never saved or sent (#355 adds this test).
4. The local server stays on `127.0.0.1`. Test: extend the loopback checks in `tests/test_server.py` (`is_loopback_host`).
5. No transcripts or API key in logs. Test: a canary phrase is not found in captured logs.
6. The recording sign is cleared if the worker dies. Test: kill the worker, flag clears.
7. Delete stays inside `data/meetings/`. Test: a topic of `../../x` gives a safe slug, and `delete`/`prune` refuse a path outside the folder.
8. Stop needs the wake word. Test: "that's all" in a fake transcript does not stop the session; "ARVEX, stop notes" does.

## Risks

- Cost: one Claude call per meeting.
- Loopback is Windows-specific; the spike (before #354) decides the capture method.

## Work split

- voice-engineer: capture, loopback, chunking, worker queue (#354, #355).
- backend-developer: `notes` state, flag, hub messages, hotkey stop, retention prune.
- ai-engineer: summary prompt, long-transcript split, local-only fallback.
- frontend-developer and ui-designer: recording sign (#356).
- security-reviewer: reads the privacy rules before merge.
