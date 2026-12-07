
## The standing desk (#1664)

ARVEX moves the standing desk through the desk bridge on this PC (`open_remote.pyw`, which drives the desk's ESP32 over USB). See "The standing desk" in [VOICE_COMMANDS.md](VOICE_COMMANDS.md).

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_DESK_URL` | blank | The bridge's address, such as `http://127.0.0.1:8790`. Only `http://` to an IPv4 address on loopback (127.x) or the home network (10.x, 172.16-31.x, 192.168.x) counts. A hostname (even `localhost`), `https`, a user name or a path is refused with one line in the log. Blank or refused: desk commands say "The desk isn't set up yet." and nothing is sent. No key, nothing leaves the PC |
| `ARVEX_DESK_KEY` | blank | Only for the other laptop's bridge over the tailnet (#1982): a shared secret of 16+ characters, the same as that bridge's, sent as the `X-Desk-Key` header to a tailnet address only, never on the home Wi-Fi. With it, `ARVEX_DESK_URL` may also be a tailnet address (100.x). Never logged |
| `ARVEX_DESK_UP_ON_WAKE` | off | `true` raises the desk to a preset when ARVEX wakes (from sleep). Say "turn on desk up on wake" or "turn it off"; the choice is kept in `data/desk_wake.json` and wins over this setting. Needs `ARVEX_DESK_URL` |
| `ARVEX_DESK_WAKE_PRESET` | `m4` | Which preset it goes to, `m1` to `m4`. Say "desk up on wake preset 3" |
| `ARVEX_DESK_WAKE_COOLDOWN_MIN` | `30` | Minutes before another wake moves the desk again, 0 to 1440. Only a move that went through starts it |
| `ARVEX_DESK_DOWN_ON_SLEEP` | off | `true` lowers the desk to a preset when ARVEX goes to sleep ("goodnight" or idle). Say "turn on desk down on sleep" or "turn it off" |
| `ARVEX_DESK_SLEEP_PRESET` | `m1` | Which preset it goes to, `m1` to `m4` |
| `ARVEX_DESK_SLEEP_COOLDOWN_MIN` | `30` | The same cooldown for the sleep move |

Both moves are one preset in the background: a 500 ms tap that wakes the keypad, then the preset tap a second later (a hold would save the preset, so it never holds; a stop in between sends no second tap), through the same `desk_press` gate. If the bridge or desk says no, ARVEX says so once and sends nothing more; if the room show (#1719) already moves the desk on that wake or sleep, only the show moves it.

Each press and stop goes through the permission gate as the tool `desk_press` (SAFE) and shows up in the action log. If you set `ARVEX_TOOLS_ENABLED`, add `desk_press` to it, or the desk says "Desk control is switched off." Stopping always works.
