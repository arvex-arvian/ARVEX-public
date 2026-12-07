# Security review: remote access and the iPhone web app (#19)

Reviewed 12 Nov 2026 against `main` at 82003ba. Scope: the phone server (`arvex/phone.py`), the always-on starter
(`arvex/starter.py`), the phone voice commands (`arvex/skills/phone.py`) and the remote `/api/ask`.

The guards are tested in `tests/test_remote_routes.py`. A route added later without a token check fails CI there.

## In plain English

- Only phones you paired can use ARVEX or the starter. A phone pairs with an 8-character code that ARVEX shows on
  the PC. The code works once, expires after 10 minutes and stops working after 5 wrong tries.
- The PC keeps only a fingerprint (SHA-256 hash) of each phone's token, never the token itself.
- "ARVEX, forget my phones" locks every phone out at once: web requests, an open live connection and the starter.
- Both servers listen on this PC only (`127.0.0.1`). Your phone reaches them through `tailscale serve`, which only
  your own signed-in devices can use.
- **Never turn on Tailscale Funnel for this PC.** Funnel puts ARVEX and the starter on the open internet.
- **Set `ARVEX_PHONE_HOST`** to this PC's Tailscale name (like `my-pc.tail1234.ts.net`). Without it, ARVEX accepts
  any `*.ts.net` name (finding M1).

## Where `/api/ask` lives

The spec put the remote `/api/ask` in `hub.py`. It is in `phone.py`. `hub.py` only holds `TurnResults`, which
passes the turn's answer back to it. The face server's own routes (including `/api/claude-code/hook`) are
local only: `config.py` refuses any `ARVEX_HOST` that isn't loopback, and Tailscale points at the phone port alone.

## Routes

"Token" means a paired phone's `Authorization: Bearer` token, checked by `need_token` as the first line of the
handler. Every route also passes the `guard` middleware (Host, Origin and security headers) first.

### Phone server (`arvex/phone.py`, port 8766)

| Method | Route | Token | What it can do | Result |
| --- | --- | --- | --- | --- |
| GET | `/` | no | The app's page (CSP `default-src 'self'`) | OK |
| GET | `/manifest.webmanifest` | no | The home-screen manifest | OK |
| GET | `/sw.js` | no | The offline worker; it never caches `/api/` | OK |
| GET | `/static/…` | no | Files in `web/phone/` only, no index | OK |
| GET | `/face/{name}` | no | One of 6 fixed face scripts from a list, never a path from the request | OK |
| POST | `/api/pair` | no (code) | Swaps the live pairing code for a token. JSON only, so a cross-site form can't burn the code | OK, M1 |
| GET | `/api/push/key` | yes | The public Web Push key | OK |
| POST | `/api/push/subscribe` | yes | Saves this phone's push subscription (4 KB cap) | OK |
| DELETE | `/api/push/subscribe` | yes | Removes it | OK |
| GET | `/api/check` | yes | State and paused, nothing else | OK |
| GET | `/api/dashboard` | yes | Read-only PC status (CPU, jobs, watchlist, actions summary) | OK |
| POST | `/api/rc/beat` | own token | The laptop's Remote Control heartbeat. `ARVEX_RC_BEAT_TOKEN`, 404 when unset | OK |
| GET | `/api/audio/{clip_id}` | yes | One of ARVEX's spoken replies, looked up by id in memory | OK |
| GET | `/api/opening` | yes | The opening music | OK |
| POST | `/api/voice` | yes | A phone recording, turned into text on the PC, then asked as a phone message | OK |
| POST | `/api/ask` | yes | The Siri Shortcut's question: one whole turn, the same gate as voice | OK, L1 |
| POST | `/api/context` | yes | Today's calendar and city, memory only (16 KB cap, one per 5 s) | OK |
| GET | `/api/quick` | yes | The quick-action pickers, from the PC's own allow-lists | OK |
| POST | `/api/quick` | yes | One quick action through the assistant's tool gate; a confirm waits for a yes at the PC | OK |
| GET | `/api/quick/shot/{shot_id}` | yes | This token's own screenshot, from memory, looked up by id | OK |
| GET | `/api/shorts/{short_id}` | yes | A Short's preview data | OK |
| GET | `/api/shorts/{short_id}/video` | yes | The Short's video | OK |
| GET | `/api/shorts/{short_id}/stills/{n}` | yes | One storyboard still, `n` is 1 or 2 digits | OK |
| POST | `/api/shorts/{short_id}/choice` | yes | Pick option A, B or C. Can only make an approval stale, never give one | OK |
| POST | `/api/shorts/{short_id}/changes` | yes | A change note, kept as data | OK |
| POST | `/api/shorts/{short_id}/storyboard/ok` | yes | OK a storyboard. No clips made, no credits spent | OK |
| GET | `/api/long/{long_id}` | yes | A long video's preview data | OK |
| GET | `/api/long/{long_id}/video` | yes | The long video | OK |
| GET | `/api/ws` | yes (hello) | The live face. Token in the first message, never the URL. Bad or revoked: close 4401 | OK |

Each GET route also answers HEAD, through the same handler and the same token check.

### Starter (`arvex/starter.py`, port 8767)

| Method | Route | Token | What it can do | Result |
| --- | --- | --- | --- | --- |
| POST | `/api/start` | yes, read fresh from `phones.json` each time | Opens `scripts\run.bat` (a fixed command, nothing from the request) when ARVEX isn't running | OK |
| GET | `/api/status` | yes, read fresh | Says closed, starting or running | OK |

## Checks against the acceptance criteria

| Check | Result | Evidence |
| --- | --- | --- |
| Every route outside the public list refuses a missing, wrong or revoked token with 401 or 403 (never 404 or 400) | OK | `test_every_phone_route_refuses_a_missing_wrong_or_revoked_token`, `test_every_starter_route_…`, and `test_a_new_route_without_a_token_check_is_caught` shows the walk catches an unprotected route |
| Pairing code: single use, expires, locked after 5 wrong tries | OK | `PhoneDevices.pair`; `tests/test_phone.py` (`test_a_code_pairs_once…`, `test_wrong_codes_use_up_the_code`, `test_a_code_expires`) |
| Tokens compared in constant time and stored only as a hash | OK | `hmac.compare_digest` over every entry in `is_paired`; `test_a_code_pairs_once_and_only_the_hash_is_kept` reads the saved file |
| "Forget my phones" revokes everything | OK | `test_forget_my_phones_locks_out_http_the_open_socket_and_the_starter` (HTTP 401, socket close 4401, starter 401) |
| Both servers bind `127.0.0.1` only | OK | `skills/phone.py` `TCPSite(runner, "127.0.0.1", port)`; `starter.py` `run_app(host="127.0.0.1")` |
| With `ARVEX_PHONE_HOST` set, other Host headers and Origins are refused, websocket included | OK | `test_with_the_phone_host_set_both_servers_refuse_other_names_and_origins`, plus table tests |
| Path parameters can't leave their folders | OK | `FOLDER_RE` and a resolve check in `youtube/preview.short_folder`; `still_file` resolves too; `clip_id` and `shot_id` are dict lookups. `test_short_and_long_ids_cannot_leave_their_folders` (`..`, `%2e%2e`, `..%2f`, `..%5c`, `C:%5c`, `%2f`, NUL), `test_a_symlinked_short_folder_is_refused` |
| Phone requests use the same gate; phone text is never a spoken yes | OK | `tests/test_phone_confirm.py`: `test_a_typed_yes_from_a_phone_cancels_and_the_tool_does_not_run`, `test_a_voice_clip_saying_yes_cancels_like_a_typed_one`, `test_confirm_approve_gets_an_error…`, `test_a_blocked_tool_is_refused_for_a_phone_ask`. `/api/ask`'s held text or call yes is for the phone's own Shortcut action, not a PC tool |
| No token, API key or pairing code in logs or replies | OK | `test_no_token_code_or_api_key_reaches_a_log_or_a_reply` (DEBUG logs over pair, check, dashboard, ask, voice, socket, forget). The Shortcut recipe: `tests/test_shortcut_recipe.py::test_the_recipe_holds_no_token_and_no_pc_address`. Skill replies (the spoken code) aren't written to the action log |
| Phone audio: size limit, dropped after text, never sent out before the "ARVEX" check | OK | `client_max_size=MAX_VOICE_BYTES` (3 MB, `test_a_phone_recording_over_the_size_limit_is_refused_unread`); the clip is decoded and cut in memory and never saved; `transcribe()` is the PC's local Whisper (`startup.wiring.build_transcriber` → `WhisperTranscriber`), and hands-free clips without the wake word stop in `voice()` |

## Voice commands (unchanged)

- "ARVEX, pair my phone": a new 8-character code, CONFIRM tier (owner only when voice lock is on). Asked from a
  phone, it says to pair at the PC instead (L1).
- "ARVEX, forget my phones": removes every token and the live code, closes open sockets, saves `phones.json` so
  the starter refuses too. CONFIRM tier.
- "ARVEX, is my phone connected?": two counts, SAFE tier.

## Findings

No High findings. One Low finding (L1) was a one-line fix and is fixed here.

| Id | Level | Finding | Follow-up |
| --- | --- | --- | --- |
| M1 | Medium | With `ARVEX_PHONE_HOST` blank, both servers accept any `*.ts.net` Host and any `https://*.ts.net` Origin. A page on someone else's Funnel site opened on a tailnet device passes the Origin check. It still can't use a token it doesn't have, and `/api/pair` needs JSON (a cross-site preflight the server answers with 405), so the risk is small. A start-up warning already says to set it. Fix: refuse every request but the page until the name is set. | Proposed, not filed: the office queue holds more than 10 open tickets |
| L1 | Low | With voice lock off, a paired phone could ask "pair my phone" through `/api/ask`, `/api/voice` or the socket and get a new code back, so one paired phone could add another. | **Fixed:** `PhoneSkill` reads the turn's trigger and answers a `remote` turn with "pair at the PC" (`test_a_phone_never_gets_a_pairing_code`). "Forget my phones" still works from a phone |
| L2 | Low | A request with no Origin header is allowed. This is on purpose: the Siri Shortcut and curl send none, and the token still decides. | By design, no ticket |
| L3 | Low | Each handler calls `need_token` itself, rather than a deny-by-default middleware. The route-table test gives the same guarantee in CI; a middleware would be a second layer. | Optional, no ticket |

Out of scope, as the spec says: Tailscale itself, iOS and Safari, Telegram and email (#100), CI settings.
