# ARVEX on the Hisense VIDAA TV (free)

Design note for #80 (was GitHub #319). Docs only. Phase 5 of [phase-2.md](phase-2.md): no Phase 5 code starts until Phase 4 (GitHub epic #282) ships. Ticket numbers marked "GitHub" are the old GitHub numbers.

**Goal:** the face on Dilshan's Hisense 65U6QAU PRO, talking from the sofa, and simple TV control. Free, runs on the PC, everything off by default. No audio, transcripts or keys go to the TV.

## Main path: the TV is another screen (server stays on 127.0.0.1)

HDMI (4K) or Win+K Miracast (720p) makes Windows add a monitor. Dilshan names it `tv` in `ARVEX_MONITOR_NAMES` (for example `5:tv`), and "show yourself on the TV" moves the face there with the existing screen code (`arvex/monitors.py`, `arvex/skills/face_screen.py`). ARVEX does not script Miracast. If the TV screen is missing, ARVEX says "Press Win+K and pick the Hisense" instead of the usual `missing_screen()` line. Nothing new listens, so nothing changes for security.

## Optional path: the VIDAA browser (depends on check GitHub #318)

- **No browser:** this path is dropped and GitHub #320 closes as won't-do. The main path is enough.
- **Has a browser:** a separate viewer server that only sends, runs only while `ARVEX_TV_BROWSER=on`. The TV can't run Tailscale, so the server listens on the PC's LAN address. **This is the first exception to the 127.0.0.1 rule** and needs security-reviewer sign-off. The rules (the pattern a tablet or Home Assistant face reuses later):
  - Off by default, and stops on "TV mode off".
  - It turns away clients that aren't on a private LAN range (10/8, 172.16/12, 192.168/16). No Tailscale range until a device needs it. It checks that `Host` is the PC's address and that `Origin` is the page it served.
  - Pairing: "pair the TV" shows a 6-digit code on the PC face, which Dilshan types on the TV page. The code is single-use and expires after 2 minutes, and after 5 wrong tries pairing closes until Dilshan asks again. The PC keeps only a hash of the token, in `data/tv.json`. "Forget the TV" deletes the token hash and keeps the address and MAC.
  - The viewer WebSocket only **sends** `state`, `level` and `layout`. It filters with an allow-list, not a block-list. It accepts nothing from the TV except the pairing request: no audio, transcripts, memory, keys or controls.

| Message `type` | Fields | Viewer gets it? |
| --- | --- | --- |
| `state` | `state`: idle / listening / thinking / speaking | yes |
| `level` | `rms`: 0.0 to 1.0 | yes |
| `layout` (new) | `layout`: `tv` / `desk` | yes |
| everything else (transcripts, cards, memory, usage) | as today | **no** |

## Talking while watching

Dilshan talks through the PC mic or the iPhone web app (GitHub #325). ARVEX never uses the TV's microphone. With voice ID (`ARVEX_LISTEN_TO=enrolled`), TV sound counts as a stranger. `MediaProbe` only notices sound the PC plays itself, so while TV mode is on, `SpeakerGate.judge` always uses the media threshold (`ARVEX_VOICE_MATCH_THRESHOLD_MEDIA`). This needs no new setting.

## TV control (`arvex/tv.py`, skill `arvex/skills/tv.py`, GitHub #326)

```python
class TvControl(Protocol):
    async def wake(self) -> bool: ...                  # Wake-on-LAN to ARVEX_TV_MAC
    async def volume(self, step: int) -> bool: ...     # +1 / -1; 0 = mute
    async def set_input(self, name: str) -> bool: ...  # allow-list: hdmi 1-4, tv
    async def launch(self, app: str) -> bool: ...      # allow-list: YouTube, Netflix (DIAL)
    async def power_off(self) -> bool: ...
```

- `OpenControl` (default): Wake-on-LAN, DIAL and DLNA on the LAN, each call with a timeout. It offers volume and input only if the spike finds an open way to do them.
- `VidaaRemote`: opt-in only (`ARVEX_TV_REMOTE_PROTOCOL=on`), and built only if spike GitHub #330 says go. The client certificate comes from Dilshan's own copy, kept outside the repo. ARVEX never ships or commits Hisense's certificate, and `.gitignore` covers the path the spike picks.
- `set_input` and `launch` only take a name from a fixed allow-list, so model text never reaches a DIAL URL. Any other name returns `False`.
- If a backend can't do an action, it returns `False` and ARVEX says "I can't do that on this TV yet". It never falls back to a riskier method.

| Action | Tier (gate GitHub #47) | Why |
| --- | --- | --- |
| Volume up/down/mute, switch input, open an app | Safe | Easy to undo, nothing leaves the home |
| Turn the TV on (Wake-on-LAN) | Safe | Same |
| Turn the TV off | **Safe** | No data is lost, "turn the TV on" undoes it, and asking "are you sure?" mid-show is annoying. If it is proposed right after ARVEX read outside text, it moves up to Confirm (GitHub #53). |
| Turn the Hisense remote protocol on | Confirm | It brings in a third-party certificate |

## Voice commands

Every setting has a spoken command. Commands are matched locally, like `screens_command`, with no Claude call.

| Say | Does |
| --- | --- |
| "Turn TV mode on / off" | `ARVEX_TV`. Off also hides the face on the TV and stops the viewer |
| "Show yourself on the TV" / "hide from the TV" | Moves the face to or from the `tv` screen (or the viewer) |
| "TV layout on / off" | `ARVEX_TV_LAYOUT`, sends `layout` |
| "TV volume up / down", "mute the TV" | `volume()` |
| "Switch the TV to HDMI 2" | `set_input()` |
| "Open YouTube on the TV" | `launch()` |
| "Turn the TV on / off" | `wake()` / `power_off()` |
| "Find my TV" | SSDP discovery. Saves the address and MAC in `data/tv.json`, where they override `ARVEX_TV_ADDRESS` / `ARVEX_TV_MAC`. If it finds more than one TV, ARVEX names them and asks which |
| "Pair the TV" / "forget the TV" / "TV browser on / off" | Viewer path, `ARVEX_TV_BROWSER` |
| "Use / stop using the Hisense remote protocol" | `ARVEX_TV_REMOTE_PROTOCOL` (Confirm) |

## `.env` settings (none are secrets, all off or empty by default)

`ARVEX_TV=off`, `ARVEX_TV_LAYOUT=off`, `ARVEX_TV_BROWSER=off`, `ARVEX_TV_REMOTE_PROTOCOL=off`, `ARVEX_TV_ADDRESS=` (empty), `ARVEX_TV_MAC=` (empty). The TV screen comes from the existing `ARVEX_MONITOR_NAMES`. The viewer token hash lives in `data/`, never in `.env`.

## Latency, risks and cost

- **Latency:** a spoken command is recognised < 50 ms after STT. A DIAL or protocol call takes < 300 ms on the LAN. The face moves to the TV in < 1 s. A viewer state update takes < 100 ms. Wake-on-LAN or Miracast takes 5 to 15 s (set by the TV and Windows), so ARVEX says "Turning it on" straight away.
- **HDMI audio:** plugging in the TV can make it the default speaker, and that speaker vanishes when the TV turns off. ARVEX keeps its output device pinned and falls back to the default if it disappears (voice-engineer).
- **Privacy:** only the optional path opens a LAN port. It is plain HTTP, so someone on the same Wi-Fi could see face states (never audio or text) and replay the token. We accept that because the data is harmless.
- **Cost:** none. No Claude calls, nothing paid. **Rollback:** "turn TV mode off" (`ARVEX_TV=off`) brings back today's behaviour, and each piece is its own PR.

**Work:** backend-developer builds GitHub #321 (TV mode, the `tv` screen, the Win+K hint), then #326, then the viewer server for #320 if the TV has a browser. voice-engineer builds #325, the media threshold and the pinned output device. ai-engineer writes tool descriptions for "put something on the TV". frontend-developer builds the `layout` message and the viewer page.

## Open questions for Dilshan

1. HDMI cable or Miracast?
2. Does the TV have a browser (GitHub #318)?
3. Can the TV get a fixed IP address in the router?
4. Is "turn the TV off" with no confirmation OK?

**Sign-off needed (security-reviewer, on the PR):** the LAN listener for the viewer, and the opt-in use of Hisense's certificate.
