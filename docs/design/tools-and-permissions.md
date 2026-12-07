# Design note: tools, permissions and background jobs

Ticket #45. Docs only: nothing under `arvex/` changes. This note builds on the permission model in [phase-2.md](phase-2.md) (#44) and is the brief for #46 (tool registry and tool-use loop), #47 (tiers), #48 (confirmation), #50 (action log), #51 (background jobs), #52 (stop), #55 (notifier) and #61 (watchers).

Today (Phase 1) `Assistant._think_and_speak` (`arvex/assistant.py`) streams text deltas from `Brain.reply` (`arvex/brain.py`), chunks them into sentences and speaks them. `Brain` sends no tools, and `UIHub` (`arvex/hub.py`) sends `state`, `level`, `transcript`, `error`, `speak` and `stop_audio` to the face. This note keeps all of that and adds to it.

## 1. Permission tiers

The tiers are exactly those of phase-2.md. Nothing is renamed.

| Tier | Constant | Runs | Examples |
| --- | --- | --- | --- |
| Safe | `SAFE` | Straight away | Time, weather, open an app, volume, text Dilshan himself |
| Confirm | `CONFIRM` | After ARVEX reads out the exact action and Dilshan says yes | Command not on the allow-list, message to someone else, move files, calendar event, Claude Code job |
| Confirm, strong | `STRONG` | Only after "yes, do it" | Delete (Recycle Bin), email a new recipient, forget all memory |
| Blocked | `BLOCKED` | Never | Format a disk, change passwords, disable security software, pay or buy |

Differences and additions (none loosen phase-2.md):

- A tool declares a **base tier**. The gate computes an **effective tier** from it and never lowers it: the owner's per-tool policy can only raise it or switch the tool off (#47), and an action proposed right after reading a web page, file or email moves up one tier (#53). `STRONG` stays `STRONG`; `BLOCKED` is never reachable.
- The tier can depend on the arguments, so a tool may define `risk(args) -> Tier` instead of a fixed value (for example `run_command` is `SAFE` for an allow-listed command and `CONFIRM` otherwise). The default is the fixed base tier.
- The gate is the only code that decides. Tools never check their own permission, and nothing calls `Tool.run()` except the gate. Voice, Telegram, the iPhone, watchers and Claude's own tool calls all use the same entry point.

## 2. The `Tool` interface

New package `arvex/tools/` (ai-engineer for the registry in #46, backend-developer for the gate in #47). One small class per tool.

```python
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

class Tier(Enum):
    SAFE = "safe"
    CONFIRM = "confirm"
    STRONG = "strong"
    BLOCKED = "blocked"

@dataclass(frozen=True)
class ToolResult:
    text: str                  # what Claude sees; short, plain text
    ok: bool = True
    spoken: str | None = None  # optional line ARVEX may say as is

class Tool(Protocol):
    name: str                      # "open_app": snake_case, unique
    description: str               # for Claude: what it does and when to use it
    input_schema: dict[str, Any]   # JSON Schema (type "object"), as the Anthropic API expects
    tier: Tier                     # base tier

    def describe(self, args: dict[str, Any]) -> str:
        """One plain sentence for the confirmation: "Open Notepad"."""

    async def run(self, args: dict[str, Any], ctx: "ToolContext") -> ToolResult: ...
```

`ToolContext` carries what a tool may use and nothing else: `settings`, `log`, `jobs` (to start a background job), `notify` and a `cancelled` event. It has no direct access to the hub, the microphone or other tools.

Rules for `run()`:

- `async`. Blocking work (pywinauto, COM, file scans) goes to `asyncio.to_thread`, as the transcriber already does, so the loop and the face never freeze.
- The gate validates `args` against `input_schema` before `run()`. A bad call returns `ToolResult(ok=False, text="...")`; it does not raise to the loop.
- Return short text. Large output (file contents, web pages) is trimmed to a limit before going back to Claude, and is wrapped as data (#53).
- Never include secrets in the result, the description or the log.

Example:

```python
class OpenApp:
    name = "open_app"
    description = "Open an installed app by name, for example 'notepad' or 'chrome'."
    input_schema = {
        "type": "object",
        "properties": {"app": {"type": "string", "description": "App name"}},
        "required": ["app"],
    }
    tier = Tier.SAFE

    def describe(self, args):
        return f"Open {args['app']}"

    async def run(self, args, ctx):
        started = await asyncio.to_thread(launch_known_app, args["app"])
        return ToolResult(f"Opened {args['app']}" if started else f"No app called {args['app']}", ok=started)
```

Tools register in a `ToolRegistry` (name to tool). The registry builds the `tools=[{name, description, input_schema}]` list for the request and refuses duplicate names. Computer use and the webcam are not registered unless the owner turns them on.

## 3. How the tool-use loop fits the conversation loop

`Brain.reply` stays an async generator of text deltas, so `_think_and_speak` and the speaker do not change shape. The loop lives inside `Brain` (ai-engineer, #46); the gate and confirmation are injected, not imported.

```
user text -> Brain.reply
  round 1: stream request (with tools)
     text deltas ......................... yielded as now -> spoken
     stop_reason == "tool_use"? no -> done, store text turn in history
                                yes -> for each tool_use block:
                                         gate.check(tool, args)   -> allow / ask / deny
                                         (ask) confirmation        -> yes / no / timeout
                                         tool.run(...)             -> ToolResult
                                       append assistant turn + tool_result blocks
  round 2: stream again with the results ... and so on
  stop at a final answer, or at MAX_TOOL_ROUNDS
```

- **Starts**: only when the registry has tools. With none registered the request is exactly today's.
- **Results go back** as a `user` message holding one `tool_result` block per `tool_use` id, in the same order, with `is_error: true` when `ok` is false. A denied or timed-out action returns a `tool_result` such as "Dilshan declined" or "no answer, cancelled" so Claude can say so; it must not retry the same call.
- **Cap**: `MAX_TOOL_ROUNDS = 6` model calls per turn and at most 4 tool calls per round. At the cap, `Brain` makes one last request without tools and asks for a plain answer, so the turn always ends with something to say. Both numbers become settings, not constants inside tools.
- **History**: the permanent history keeps text only, as now, plus a one-line note of each action taken ("Opened Notepad"). Tool blocks live in a per-turn list and are dropped when the turn ends, so `_trim` and the thinking-block rule in `brain.py` are untouched. A turn cancelled by stop is not stored.
- **While a tool runs**: the state stays `thinking`. Text the model wrote before a tool call is spoken as normal, since it is already in the sentence queue. If a `SAFE` tool takes longer than about 1.5 s and nothing is being spoken, ARVEX says one short fixed phrase ("One moment.") from the conversation-designer (#54). For `CONFIRM` tools see section 7.
- **Order**: tool calls inside one round run one after another. Parallel runs for read-only tools can come later, not in #46.
- **Errors**: an exception in `run()` becomes an error `tool_result` and is logged; it never ends the turn. A Claude API failure keeps the existing `describe_error` path.
- **Long jobs** do not block the loop: the tool starts a job (section 4), returns "Started, I'll tell you when it finishes", and the turn ends.

## 4. Background jobs and watchers

Everything runs on the one asyncio loop (#51, #61). A `JobManager` owns the tasks; nothing else creates tasks for long work.

```python
@dataclass
class Job:
    id: str                    # short random id
    kind: str                  # "command", "download_watch", "claude_code", ...
    title: str                 # spoken: "the build"
    task: asyncio.Task
    started: float             # time.monotonic()
    status: Literal["running", "done", "failed", "cancelled"]
```

- **Start**: `jobs.start(kind, title, coro_factory) -> Job`. A cap on running jobs (default 8) stops a runaway loop of tool calls. Starting a job sends a `job` message (section 6) and writes an action-log line.
- **Work**: a job that waits on the PC polls with `await asyncio.sleep(interval)` (a watcher, 5 s to 60 s depending on kind) or awaits a subprocess. Blocking calls use `asyncio.to_thread`. Subprocesses start with an argument list, never `shell=True`.
- **Cancel**: `jobs.cancel(id)` cancels the task and waits for it; the job's `finally` kills any child process. "ARVEX, stop everything" (#52), Ctrl+Alt+Esc and the Stop button call `jobs.cancel_all()`, which also cancels a pending confirmation and sets the tools' `cancelled` event.
- **Report**: when a job ends it calls `notifier.send(...)` (section 5) with a short result. A job never speaks directly. If ARVEX is mid-conversation, the notifier waits for the `idle` state, so a finished build never talks over Dilshan or over a reply.
- **Failure**: an exception ends the job as `failed`, is logged, and is reported once ("The build watcher stopped"). Jobs are not restarted silently.
- **Shutdown**: on exit `JobManager.shutdown()` cancels all jobs, gives them 3 s to clean up, then kills child processes. Jobs do not survive a restart (phase-2.md lists that as later). Reminders are the exception and use their own store (#90).
- **Visibility**: "what are you doing?" reads from `jobs.running()`; the face shows the count through `job` messages.

## 5. The notifier

One `Notifier.send(note)` (#55) that picks channels. Callers never talk to Telegram, ntfy or the desktop directly.

```python
@dataclass(frozen=True)
class Note:
    text: str                       # one or two plain sentences
    urgency: Literal["normal", "urgent"] = "normal"
    source: str = ""                # "job:build", "watcher:ci"
```

| Situation | Channel |
| --- | --- |
| At the PC, ARVEX idle | Spoken, plus a Windows desktop notification (#56) |
| At the PC, ARVEX busy | Desktop notification now; spoken when `idle` |
| Away from the PC (#67) | Telegram message (#57) |
| Away and `urgent` | Telegram plus an urgent ntfy alert (#58) |
| The PC is the only channel (nothing else configured, or the face is closed) | Desktop notification and a log line; spoken the next time the face connects. At most 3 notes are queued, oldest dropped |

Channels that are not configured are skipped without error. Telegram and ntfy are opt-in; with neither configured nothing leaves the PC.

**Never sent, on any channel or into any log**: API keys and tokens (`ANTHROPIC_API_KEY`, the bot token, the ntfy topic, the GitHub token), microphone audio or recordings, full conversation transcripts, file contents, clipboard contents, and screen or webcam images. A note is a short result sentence only. The notifier rejects a `Note` over 300 characters and masks any configured secret value found in the text. Texting Dilshan himself is `SAFE`; sending to anyone else is a `CONFIRM` tool (#60), not a notifier call.

## 6. New WebSocket messages

Existing messages (`state`, `level`, `transcript`, `error`, `speak`, `stop_audio`, and the face's `trigger`, `ask`, `stop`, `reset`, `played`) do not change. The new shapes go in `arvex/hub.py` next to the others, one helper per message like `UIHub.set_state`. Frontend-developer and ui-designer build the visuals in #49. A face that does not know a type ignores it.

**`confirm`** (server to face) asks for a decision. **`confirm_reply`** (face to server) answers it. **`confirm_done`** (server to face) closes it.

```json
{"type": "confirm", "id": "c1f9", "tier": "confirm", "summary": "Move 3 files from Downloads to Documents", "timeout": 20}
{"type": "confirm_reply", "id": "c1f9", "approved": true}
{"type": "confirm_done", "id": "c1f9", "outcome": "approved"}
```

`outcome` is `approved`, `denied`, `timeout` or `cancelled`. States: while the question is spoken the face is in `speaking` with the summary on screen; while the answer is awaited it is in `listening`. No fifth state is added. The face clears the prompt on `confirm_done`.

**`action`** (server to face) says what ARVEX is doing while a tool runs. It affects only the `thinking` state, which keeps its name.

```json
{"type": "action", "id": "a07", "tool": "open_app", "text": "Opening Notepad", "status": "running"}
{"type": "action", "id": "a07", "tool": "open_app", "text": "Opened Notepad", "status": "done"}
```

`status` is `running`, `done`, `failed` or `denied`. `text` is the `Tool.describe` sentence, never raw arguments.

**`job`** (server to face) reports background work. It affects no face state; the face may show a small count or list.

```json
{"type": "job", "id": "j3", "kind": "command", "title": "the build", "status": "running", "running": 2}
{"type": "job", "id": "j3", "kind": "command", "title": "the build", "status": "done", "running": 1}
```

`status` is `running`, `done`, `failed` or `cancelled`; `running` is how many jobs are still running.

## 7. Confirmation

- **Who can approve**: Dilshan, by his spoken yes (with voice lock on, only his voice, #131), a button on the face, and later the iPhone with Face ID (#111) or Telegram with a PIN (#59). Text from a web page, file, email or Claude's own output never counts as approval.
- **Flow**: the gate sends `confirm`, ARVEX speaks the `describe()` sentence plus "shall I?" (for `STRONG`, "say 'yes, do it'"), listens once, and matches the answer. One question per action; several actions in one round are asked one at a time.
- **Answer rules**: only a clear yes approves (`STRONG`: "yes, do it"). "No", silence, an unclear answer, "stop" or a new wake word all deny.
- **Timeout**: 20 s for `CONFIRM`, 30 s for `STRONG`. On timeout the answer is **deny**. The action is never queued for later.
- **Binding**: an approval covers that exact call (tool plus arguments) once. Changed arguments ask again.
- **Away**: a watcher or job cannot ask by voice if Dilshan is away; the action is declined and he is told through the notifier. Asking over Telegram waits for #59.
- **Logged** (#50) to a local file, one JSON line per event, no secrets: time, source (voice, telegram, watcher, claude), tool, `describe()` text, tier, decision and how it was made (voice, button, timeout), `ok`, and a result of at most 200 characters. Recordings and the transcript of the answer are not stored. "What did you do today?" reads this log.

## 8. Libraries

All are free. "Rejected" names the alternative not chosen.

| Choice | Used for | Licence | Cost | Reason / rejected alternative |
| --- | --- | --- | --- | --- |
| `pywinauto` | Find and focus windows, click through apps | BSD-3-Clause | Free | Pure Python on Windows UI Automation, pip install. Rejected: AutoHotkey (second language and runtime) |
| `pycaw` | System volume and mute | MIT | Free | Thin wrapper over the Windows audio COM API. Rejected: nircmd (extra binary to ship) |
| Win32 APIs via `ctypes`, `pywin32` where `ctypes` is awkward | Launch apps, window and monitor positions, Recycle Bin, lock state | stdlib; `pywin32` PSF | Free | No new dependency for simple calls. Rejected: shelling out to PowerShell per action (slow, quoting risk) |
| Telegram Bot API over HTTPS with `aiohttp` (already used) | Messages to Dilshan, later control | Telegram API terms | Free | One HTTPS call, no new dependency. Rejected: `python-telegram-bot` (large, not needed to send) |
| ntfy (HTTPS POST to ntfy.sh, or self-hosted) | Urgent phone alerts | Apache-2.0 / GPL-2.0 server | Free | One POST, no account. Rejected: Pushover (paid), Twilio SMS and calls (paid, dropped in phase-2.md) |
| `winotify` | Windows desktop notifications | MIT | Free | Small, native toasts without PowerShell. Rejected: `win10toast` (unmaintained) |
| Google API client libraries, or Microsoft Graph SDK | Email and calendar (#85 picks one) | Apache-2.0 / MIT | Free tier | Only the library choice is made here: official clients with OAuth and the narrowest scopes. Anything beyond that is out of scope |
| `asyncio` subprocess (stdlib) | Commands and Claude Code jobs | PSF | Free | Same loop, no `shell=True`. `psutil` is kept for the PC health watcher (#66) |

Windows-only packages are imported lazily inside the tool that needs them, so the package imports and tests run on Linux in CI.

## 9. Testing without hardware

Tools reach the OS through a small adapter, so tests use fakes (`tests/fakes.py`) and need no microphone, speakers, real key or phone. The gate, the tool loop (a fake Claude client that replays `tool_use` blocks), the job manager (cancel, shutdown, cap) and the notifier (channel choice, no-secret rule) each get tests in #46, #47, #51 and #55.

## 10. Open questions for Dilshan

1. Once Telegram control exists, may a watcher ask you to approve a `CONFIRM` action when you are away, or must it wait until you are back at the PC?
2. Are 20 s (30 s for strong) the right times to answer before ARVEX cancels, or do you want longer?
3. Should ARVEX say "One moment" while a safe tool runs, or stay silent unless it takes more than a few seconds?
4. When you are away and an alert is not urgent: Telegram only, or Telegram plus a phone alert?
5. Keep the action log for 30 days or forever? Is plain text on the PC fine, or should it be encrypted?
6. Should Telegram stay send-only until the PIN and Face ID approvals (#59, #111) exist?
7. Are 8 jobs at a time and 6 tool rounds per question the right caps?
