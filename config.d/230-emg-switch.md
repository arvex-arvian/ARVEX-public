## Muscle-signal switch (#1933, #2191)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_EMG_SWITCH` | blank (off) | `on` lets the listener for the clench sensor board start. Nothing in ARVEX starts it yet: only `scripts/emg_switch_try.py` does, until the gesture actions are wired (#1933). Off, no port is opened. Try it with no hardware: `python scripts/emg_switch_try.py listen` and, in another window, `python scripts/emg_switch_try.py send all` (both set to 127.0.0.1). |
| `ARVEX_EMG_BIND` | blank | This PC's home-network or loopback address to listen on. Never `0.0.0.0`; a public address is refused. |
| `ARVEX_EMG_SENSOR` | blank | The sensor board's address. Packets from anywhere else are dropped. |
| `ARVEX_EMG_KEY` | blank | Shared secret (32+ characters), the same on the board. Every packet is signed with it. The board raises a boot counter at each power-on; packets from an earlier boot or with a seq already seen are dropped, also after ARVEX restarts (kept in `data/emg_stream.json`: delete it if the board's flash is ever wiped). For about 10 s after ARVEX starts, the board's packets drop too. A secret: never share it. |
| `ARVEX_EMG_PORT` | `21420` | UDP port. |
| `ARVEX_EMG_LEVELS` | `0.5,0.3` | The "on" and "off" levels of a clench, until the per-person calibration step. |

