
## Quick listening (#1980)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_QUICK_LISTENING` | `on` | While you talk, ARVEX makes a quick local guess at your last few seconds about every 0.4 s. Once the words stop changing for about 0.8 s, your turn ends, even if a fan or game noise keeps the room from going quiet. The usual pause and the 15 s limit still work as before. TV talk keeps the words changing, so with the TV on ARVEX still waits for a pause. The guesses stay in memory for one turn only: never logged, saved or sent. "Turn off quick listening" / "turn quick listening back on" switch it by voice, saved in `data/quick_listening.json`. `off` here turns it off for good and wins over the voice choice. Each listen turn logs one numbers-only line: `Listen turn ended: stable after 4.2 s; 9 partials, 2310 ms total, max 290 ms` |
