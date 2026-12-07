# Light scenes: how to add one

A scene is a named light show for the WLED strips: "party mode", "wake scene", "sleep scene" (#1702). ARVEX reads
every `*.json` file in `config/scenes/` when it starts, so a new scene needs **no code**: copy a file, change the
words, restart ARVEX. The voice commands are in [VOICE_COMMANDS.md](VOICE_COMMANDS.md) and the settings in
[CONFIGURATION.md](CONFIGURATION.md) ("Desk lights and scenes").

## Set up your lights first

1. Copy `config/lights_zones.json` to `data/lights_zones.json` (the `data/` folder stays on this PC).
2. In the copy, delete the `"example": true` line and put in your own zones. Each zone is a WLED controller's
   fixed address on the home network (give it a fixed address in the router). When one controller drives several
   zones, give each its `segment` (0 to 31) and `leds` (`[first, last]`, both lit). Add the controller's `mac`
   (WLED's Info page) too: ARVEX then never sends a scene to another device on that address, and finds the
   controller again if the router moves it (#2059; "find the lights" checks, see CONFIGURATION.md).
3. Set `ARVEX_LIGHTS_ZONES=data/lights_zones.json` in `.env` and restart ARVEX.

```json
{"zones": {
  "desk_front": {"host": "192.168.1.60", "mac": "b4:a6:4a:00:00:60", "segment": 0, "leds": [0, 149]},
  "shelf": {"host": "192.168.1.61"}
}}
```

Only addresses in 10.x, 172.16-31.x and 192.168.x count: no hostnames, nothing on the internet. While the file
still says `"example": true`, ARVEX sends nothing and says "I don't have any lights set up yet."

## The scene file

```json
{
  "name": "party",
  "phrases": ["party mode", "dance"],
  "loop": true,
  "max_seconds": 600,
  "desk": null,
  "steps": [
    {"zones": {"all": {"on": true, "bri": 255, "fx": 9, "col": [[255, 0, 80]]}}, "hold": 4},
    {"zones": {"all": {"on": true, "bri": 255, "fx": 9, "col": [[0, 120, 255]]}, "shelf": {"on": false}}, "hold": 4}
  ]
}
```

| Field | Meaning |
| --- | --- |
| `name` | 1 to 32 lowercase letters, digits, `-` or `_`. Must be unique. "&lt;name&gt; scene" and "lights to &lt;name&gt;" start it too |
| `phrases` | What you say to start it. Case and punctuation don't matter; "ARVEX", "please" and "the" are ignored |
| `steps` | 1 to 200 steps, played in order. Each sends `zones` at once, then waits `hold` seconds (0.2 to 600) |
| `zones` | Zone name to WLED state. `all` means every zone in your zones file; a named zone next to it gets its own state instead. A zone your file doesn't have is skipped (with a warning in the log at start) |
| `loop` | `true` plays the steps again until stopped or `max_seconds`. Default `false` |
| `max_seconds` | The longest the scene runs. Default 300, never more than 1800 (30 minutes) |
| `desk` | Kept for the desk control (#1664). Not played yet: the desk stays put |

A state may hold only these WLED keys: `on` (true or false), `bri` (brightness), `fx` (effect number), `sx`
(effect speed), `ix` (effect intensity), `pal` (palette), each 0 to 255, and `col` (up to three `[red, green, blue]`
colours). Effect numbers are in the WLED app's effect list.

A file that is not valid JSON, or holds anything else, is **skipped with a warning in the log**: ARVEX still starts
and the other scenes still work.

## Add one

1. Copy `config/scenes/wake.json` to `config/scenes/mine.json`.
2. Change `name`, `phrases` and the steps.
3. Restart ARVEX and say one of the phrases, or "what scenes do you have?" to check it loaded.

## One at a time, and stopping

One scene plays at a time: a new scene ends the old one. "Lights off" ends it and turns every zone off, and so do
"stop dancing" and "stop party mode". "ARVEX,
stop" (the kill switch) ends it and leaves the lights as they are. A scene also ends by itself at `max_seconds`, or
when none of the lights answers any more.
