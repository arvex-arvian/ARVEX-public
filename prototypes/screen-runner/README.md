# Screen runner (import for #1719 part C)

Source copy of the wake/sleep screen show that runs today on the two laptops (v2.2, the "running man" plus the ARVEX
wake/sleep sand show). It is here so the office can port it into `arvex/skills/` in small files; nothing in `arvex/`
imports it.

- `screen_runner_v2.py`: one file, leader (PRIVATE) and follower (DILSHAN) over UDP port 21400, WLED comet, desk tap.
- `screens.json`: the six screens, their LED zones and the wake/sleep route LAP > LEN > BOT > DLAP > ACER > TOP.

Private values are blank here on purpose: `follower_ip` (tailnet address of DILSHAN) and the WLED address. The
live copies on the laptops hold them; the port should read them from the environment or a git-ignored
`data/*.local.json`. The leader/follower check compares a sha of the screens list, so the port should hash the
screens and shows only, not these addresses.

Safety for the port: this prototype's follower binds UDP `0.0.0.0:21400` and trusts any `start`/`hb` packet. The port
must bind only the tailnet address, accept packets only from the leader's address, and sign them with a shared key
from the environment. `ruff check .` passes on this file as is (its file-level `noqa: E501` covers the long drawing
lines).
