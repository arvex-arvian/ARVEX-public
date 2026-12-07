# Security review of Phase 2

Ticket #12 (was GitHub #100). Reviewed on `main` at `82003ba`, 12 Nov 2026, by backend-developer. This is a read of the code as it is, plus guard tests in `tests/test_security_invariants.py`. Nothing in ARVEX's behaviour changes here: each fail gets its own fix ticket.

Not checked: a real Windows PC, the iPhone, Tailscale, Telegram or a browser. The earning, shop, freelance and YouTube areas are left for their own review.

## Checks

| # | Check | Result | Evidence | Guard test |
| --- | --- | --- | --- | --- |
| 1 | Face, iPhone and phone servers bind to `127.0.0.1` only | pass | The face server binds `settings.host` (`arvex/startup/serving.py:50`, `:171`). It defaults to `127.0.0.1` (`arvex/config.py:267`), and any other host is refused at start (`arvex/config.py:77`, `:332`). The phone app (`arvex/skills/phone.py:132`), starter (`arvex/starter.py:313`) and Google sign-in catcher (`arvex/google_oauth.py:298`) hard-code `127.0.0.1`. No code binds `0.0.0.0` or `::`. | `test_check1_*` |
| 2 | Remote and iPhone requests need the paired token, compared in constant time, and Origin is checked | pass (see F6) | Tokens are kept as SHA-256 and compared with `hmac.compare_digest` (`arvex/phone.py:216-223`). The pairing code is compared the same way (`arvex/phone.py:198`). Host and Origin are checked in middleware on every phone route (`arvex/phone.py:293`, `:304`) and every face server route (`arvex/server.py:97-105`). The Claude Code hook token uses `hmac.compare_digest` (`arvex/skills/claude_code.py:106`). | - |
| 3 | Every tool has a tier and no tool can lower its tier | pass for tools, fail for skill commands (F1) | Every `Tool` subclass has a `Tier` (`arvex/tools/base.py:12`, `:86`). `permissions.toml` can only raise a tier (`arvex/tools/policy.py:147`). Taint and other brains only raise it (`policy.py:150-152`). A wrapped call keeps the higher tier (`arvex/brain.py:1289-1292`). Skill voice commands are not tools and skip the policy (F1). | `test_check3_*` |
| 4 | Blocked-tier actions cannot run at all | pass for tools, latent fail for skill commands (F1) | `decide` denies BLOCKED before voice lock or any question (`arvex/tools/policy.py:159`, `:186`). A skill whose `tier_for` returned BLOCKED would still run; none does today. | `test_check4_*` |
| 5 | Text from web pages, files, email and the phone moves the next action up a tier (#53) | fail (F3, F4) | Tools marked `untrusted` taint the turn (`arvex/brain.py:1192`), and so does `web_fetch` (`arvex/brain.py:996`). Web search results do not taint (F4). Text typed on the phone is tagged `remote` (`arvex/assistant.py:543-546`), but that tag does not raise the tier anywhere (F3). | - |
| 6 | The stop switch cancels running jobs | pass, with a gap (F7) | Stop (voice, hotkey, face, phone `stop_all`, `arvex/assistant.py:550`) pauses tools, then cancels every job (`arvex/assistant.py:2202-2207`, `arvex/jobs.py:209`). It does not stop a pending PC sleep or shutdown (`arvex/skills/pc.py:334`) (F7). | - |
| 7 | The action log records every tool run | fail (F1, F2) | Allowed, refused, timed out and failed runs are logged (`arvex/tools/policy.py:186-208`, `arvex/brain.py:1197-1209`). Not logged: a tool cancelled mid-run (F2), and skill voice commands (F1). | `test_check7_*` (xfail) |
| 8 | Secrets in `.env` never reach logs, the face or a state endpoint | pass (see F8) | Secret settings are `repr=False` (`arvex/config.py:132`, `:224-228`). Self-knowledge holds no keys (`arvex/selfstate.py:15`). `/health` returns only state fields (`arvex/server.py`). Every face message is scrubbed (`arvex/hub.py:131`). Telegram errors log only the exception type (`arvex/notify/channels.py`). | `test_check8_*` |
| 9 | Webcam and computer use are off by default | pass / n/a | Webcam: `ARVEX_WEBCAM` defaults to false (`arvex/skills/camera.py:37`, `.env.example:194`), and the tool refuses while it is off (`arvex/tools/camera.py:134`). Computer use is not in `arvex/`; it exists only in `prototypes/`, so n/a. | - |
| 10 | `permissions.toml.example` holds no real values | pass | The only active line is the empty `[tools]` header. Every secret in `.env.example` is blank. | `test_check10_*` |

## Findings

| ID | Severity | Where | What | One-line fix |
| --- | --- | --- | --- | --- |
| F1 | med | `arvex/assistant.py:2063-2081`, `:798-806` | Skill voice commands (and guided sessions) skip `ToolPolicy`. Their tier only feeds voice lock, which is off by default (`arvex/config.py:283`). So `ARVEX_TOOLS_ENABLED`, `permissions.toml`, BLOCKED and the action log don't apply. Skills that act (upload, self-update) ask their own yes, but outside the gate. | Run a skill command above SAFE through `policy.decide` and `policy.finish`, as tools are. |
| F2 | med | `arvex/brain.py:1200-1202`; `arvex/skills/web.py:458`, `apps.py:293`, `browser.py:674` | A tool cancelled while it runs (stop switch, barge-in) re-raises without an action log line, even though it may already have acted. Skills that call `authorize` and then act never call `finish`, so their allowed runs aren't logged either. | Call `policy.finish(..., "cancelled")` before the re-raise, and `finish` after each skill-run action. |
| F3 | med | `arvex/assistant.py:543-546`, `:1327`; `arvex/tools/policy.py:120-128` | A phone turn is tagged `remote`, but the turn is not tainted and `tier_of` never sees the tag. The tag only names the action log source (`phone`) and, with voice lock on, counts as no voice match, so only SAFE runs. Voice lock is off by default, so a phone turn gets the same tiers as text typed at the PC. A few skills refuse `remote` themselves (YouTube upload, banners, autopilot steps). The #53 rule asks for one tier up. | Start a `remote` turn tainted. |
| F4 | med | `arvex/brain.py:994-997` | Web search results put page snippets into the context but don't taint the turn; only `web_fetch` does. | Also set `tainted` when a `web_search_tool_result` comes back. |
| F5 | low | `arvex/tools/policy.py:168` | `authorize` passes `speaker` positionally into `check`'s `safe_only` slot. A CONFIRM call with a known voice is refused without asking. It fails closed. | Pass `speaker=speaker` by keyword. |
| F6 | low | `arvex/phone.py:273-278` | With `ARVEX_PHONE_HOST` blank (the default), any `*.ts.net` Host or Origin is accepted. The paired token still decides. | Refuse remote Host and Origin until `ARVEX_PHONE_HOST` is set. |
| F7 | low | `arvex/skills/pc.py:334` | The stop switch doesn't cancel a pending PC sleep or shutdown, or skill tasks started outside `JobManager`. | Have `_stop_everything` cancel `PowerScheduler` too. |
| F8 | low | `arvex/vault/redact.py` | `.env` secrets (API key, bot token) are never fed into the log and face redactor. Today they stay out by careful code only. | Feed the secret settings into `REDACTOR` at start. |

Also noticed: `docs/design/tools-and-permissions.md` says the webcam tool is not registered while it is off, but it is registered and then refuses (`arvex/skills/camera.py:39`). It is safe, just a doc mismatch.

## Guard tests

`tests/test_security_invariants.py` keeps checks 1, 3, 4, 8 and 10 true. The F2 and F5 tests are `xfail(strict=True)`, so they start failing the build once the fix lands, and the marker must then be removed.
