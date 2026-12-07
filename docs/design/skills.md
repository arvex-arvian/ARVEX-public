# Skills: one file per feature

## Why

On 25 and 26 October the office had up to 12 PRs open at once, and most of them kept getting merge conflicts. Not because the features overlapped, but because each one added a few lines in the same places:

- an import in `assistant.py`'s list of commands,
- an `if ..._command(text): ... return` branch in `Assistant._reply`,
- a keyword in the `Assistant(...)` and `Brain(...)` calls in `main.py`,
- a `tools.register(...)` line in `main.py`,
- a field in `Settings` and a line in `.env.example`.

Git can't merge two changes to the same lines, so every merge to `main` broke the PRs still open. The conflict fixer then merged `main` in again, the reviewers looked again, and by then another PR had merged. A skill keeps a feature in its own file, so two features never touch the same lines.

## How it works

`arvex/skills/__init__.py` defines `Skill`. At start, `main.py` calls `load_skills()`, which imports every module in `arvex/skills/` (in name order, skipping names that start with `_`), creates each `Skill` subclass it finds and calls `setup()`. A skill whose `setup()` returns `False` or raises is left out with one log line. A module that fails to import is skipped too, so one broken skill never stops ARVEX.

- `tools()`: the skill's tools are registered with the others, so they go through the same tiers, `ARVEX_TOOLS_ENABLED` and `permissions.toml`.
- `match(text)` and `run(ctx, request)`: after the built-in commands in `Assistant._reply`, ARVEX asks each skill in turn (lowest `order` first, then by name) whether it handles what was said. The first one that returns something other than `None` answers, and Claude isn't called. If none does, the text goes to Claude as before. A `run()` that raises becomes one spoken line ("That didn't work, I'm afraid.") and a log entry.

`SkillContext` gives a skill `settings`, `hub` (use `hub.broadcast({"type": ...})` to reach the face), `memory` and, in `run()`, `assistant`.

## Writing one

Copy `arvex/skills/coin.py`:

```python
from . import Skill, SkillContext, env_bool


class TimerSkill(Skill):
    name = "timer"

    def setup(self, ctx: SkillContext) -> bool:
        return env_bool("ARVEX_TIMERS", True)   # list ARVEX_TIMERS in .env.example

    def match(self, text: str):
        ...   # strict: a short whole command, never a question; None if it isn't for you

    async def run(self, ctx: SkillContext, request) -> str:
        return "Timer set for five minutes."
```

Rules:
- `match()` is strict and quick, with no I/O. It sees every utterance that no built-in command took, so a loose pattern steals requests meant for Claude. Test the near misses too.
- `run()` (and each piece of a streamed answer) gets 30 seconds; past that ARVEX says it didn't work. Longer work belongs in a job.
- A skill tool whose name is already taken is left out with a warning. A tool that acts on the PC or sends something out sets `tier = Tier.CONFIRM` (or stricter).
- Never log `ctx.settings` or anything from it: it holds secrets.
- Tests go in `tests/test_skill_<name>.py` and pass the skill straight to `Assistant(..., skills=[MySkill()])`.
- Settings are read in `setup()` with `env_str`, `env_bool`, `env_int` or `env_float`, documented in `.env.example` and `docs/CONFIGURATION.md`, and the voice command in `docs/VOICE_COMMANDS.md`.
- Same safety rules as everything else: nothing blocks the event loop, outside text is data, and anything that acts on the PC or sends something out needs confirmation (make it a tool with the right tier).

## Guided sessions (#682)

`run()` is one reply with a 30 s cap, so it can't listen again. A skill that needs several turns (learning an accent, later voice-ID enrolment) overrides `Skill.session(ctx, request)` and returns a `Session`. `Assistant._handle` asks `find_session()` right after the notes command and runs `Session.run(io)` under its own `max_seconds`, not the skill timeout.

- `io.say(line)`: ARVEX's own line, never sent to Claude or kept in history. False if the user cut in.
- `io.listen(timeout)`: opens the mic for this one turn and returns `Heard(text, audio, stopped, event)`. `stopped` is the Stop hotkey or a kill-switch line (which still runs after the session, through `event`). A sound under 0.5 s counts as silence. The mic is open only inside `listen()`.
- `io.show(card)`: puts a card on the face (`{"type": "guide", ...}`); `None` hides it. Always hidden in `finally`, and the hub replays the last card to a face that reconnects.
- `run()` returns the closing line ARVEX says; the face goes back to idle.

## Not yet

- The face has no plugin point. A skill that needs a new face message still edits `web/app.js`'s `switch`.
- The built-in commands in `Assistant._reply` move to skills one at a time, each when nothing open touches it, so the move itself doesn't cause conflicts.
