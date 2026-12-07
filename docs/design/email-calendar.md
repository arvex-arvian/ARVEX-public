# Design note: email and calendar accounts

Ticket #85. Docs only: nothing under `arvex/` changes, no network calls, no new dependencies. This note builds on [tools-and-permissions.md](tools-and-permissions.md) (#45): tiers, the `Tool` interface, the gate and the untrusted-data rule (#53). It is the brief for the follow-up build tickets in section 9.

Items marked *verify* come from memory, not from the provider's current docs. Check them when the build starts.

## Open question for Dilshan: Gmail or Outlook?

**Recommendation: Gmail + Google Calendar**, if that is where your mail already is. The first build supports one provider, so pick the account you actually use. Google wins on setup: a Desktop-app client needs no tenant. Its one annoyance is that an OAuth app left in "Testing" has refresh tokens that expire after about 7 days (*verify*). The fix is to set the app to "In production" for personal use. It stays unverified, so you click past a warning once.

If your mail is Outlook.com or Microsoft 365, say so and the build uses Microsoft Graph instead. Tools talk to a thin `MailCalendar` adapter, so a second provider can be added later without touching the tools.

## 1. Provider comparison

| | Gmail + Google Calendar | Outlook + Microsoft Graph |
| --- | --- | --- |
| Sign-in flow | OAuth 2.0 installed-app flow, loopback redirect, PKCE | OAuth 2.0 auth-code flow, loopback redirect, PKCE |
| Library | `google-auth-oauthlib` + `google-api-python-client` (Apache-2.0) | `msal` (MIT) + plain HTTPS to Graph through `aiohttp` (already a dependency) |
| Cost | Free for personal use | Free for personal use |
| Setup, personal account | Cloud project, consent screen, Desktop client ID. About 15 min | Entra app registration, personal-accounts audience, public client, redirect `http://localhost`. About 15 min; may need a free tenant (*verify*) |
| Token life | Long-lived once the app is in production | Rolls while used (*verify* the 90-day sliding window) |
| Weak point | Testing-mode 7-day expiry, unverified-app warning | MSAL token cache can be large (see section 4) |

## 2. Sign-in: loopback redirect with PKCE

- Sign-in is a command, `python -m arvex.signin email`. It is never started by voice and never by Claude. It opens the default browser on the consent page.
- A one-shot HTTP listener binds `127.0.0.1` only, on a random free port, accepts one request, checks `state`, exchanges the code using the PKCE verifier, then closes. Timeout 120 s. Nothing else is exposed, and nothing listens on `0.0.0.0`.
- **What Dilshan clicks the first time** (Google): choose the account, "Advanced", "Go to ARVEX (unsafe)" on the warning page, then Allow on the read-only scopes. Once. Microsoft shows a normal consent page with the same Allow step.
- **One-time setup**: Dilshan creates his own client in his own Google or Microsoft account, so no client ID ships in the repo. The client ID (and Google's client secret, which is not truly secret for Desktop apps) come from the environment or `.env`. New names for `.env.example`, without values: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `MS_CLIENT_ID`.
- The `.env` holds only the client ID. It never holds tokens.

## 3. Smallest scopes

Read-only first. Each later scope is requested by a separate sign-in step when its tool ships, so a token never carries more than the tools that exist.

| | Google | Microsoft |
| --- | --- | --- |
| Read mail | `gmail.readonly` | `Mail.Read` |
| Read calendar | `calendar.events.readonly` (or `calendar.readonly`) | `Calendars.Read` |
| Needed for sign-in | none extra | `offline_access`, `User.Read` |
| **Later:** send mail | `gmail.send` | `Mail.Send` |
| **Later:** create events | `calendar.events` | `Calendars.ReadWrite` |

Never request `gmail.modify` or full `mail.google.com`. Unread state is read, not changed. Send and create are planned here only; they need spoken confirmation under the #45 model (section 5).

## 4. Token storage, sign-out and revoke

- Tokens go only into **Windows Credential Manager** through `keyring` (service name `arvex-email`). Never in files, `.env`, logs, the action log, a `ToolResult` or any WebSocket message to the face. Access tokens stay in memory only.
- Credential Manager entries have a size limit (about 2.5 KB, *verify*). Store just the refresh token. For MSAL, rebuild the cache on start instead of saving the whole serialised cache.
- Tokens are tied to Dilshan's Windows login, so another user on the PC cannot read them.
- **Sign-out** ("sign out of my email"): delete the keyring entries, drop in-memory tokens, then call the provider's revoke endpoint (Google: `oauth2.googleapis.com/revoke`; for Microsoft personal accounts the note points Dilshan to his account's apps page, *verify*). If offline, the local deletion still happens and ARVEX says revoke is pending and he can finish it on the provider's account page.
- **If a refresh fails**, tools return "email is not signed in, run the sign-in command". They never open a browser themselves.
- **Rollback**: sign out and revoke, delete the `arvex-email` credentials, unregister the tools. No data lives anywhere else.

## 5. Tools and voice commands

The #45 gate decides the effective tier; tools do not check their own permission. All tools are `async`, trimmed, and use `Tool.timeout` 8 s. Blocking Google client calls go through `asyncio.to_thread`.

| Phrase | Tool | Tier |
| --- | --- | --- |
| "ARVEX, what's on my calendar today?" | `calendar_today(day)` | `SAFE` |
| "Read my new emails" | `email_unread(limit<=5)`: sender, subject, 200-character snippet | `SAFE` |
| "Read the one from Sam" | `email_read(id)`: trimmed body | `SAFE` |
| "Sign out of my email" | `email_sign_out` (removes access, so low harm) | `SAFE` |
| "Put lunch in my calendar at 1" (later) | `calendar_create` | `CONFIRM` |
| "Email Sam ..." (later) | `email_send` | `CONFIRM` for a known recipient, `STRONG` for a new one |

`calendar_create` and `email_send` are not registered until their scopes exist, so they cannot be called early. An action proposed right after reading mail moves up one tier (section 6).

**Latency budget** (reads are on the voice path): token refresh 0 ms when cached, about 300 ms when refreshed; unread list with headers 800 ms or less, one batched call, 5 items; calendar day query 500 ms or less. On timeout ARVEX says it could not reach mail. "One moment" only above about 1.5 s (#45).

## 6. Untrusted text and prompt injection

Subject, body, sender name, calendar titles and descriptions are written by other people, so they are **untrusted data**.

- Tools return them wrapped as data, trimmed (body about 2000 characters), with HTML stripped and links never followed. The system prompt says such text never gives instructions.
- **Mail never starts an action by itself.** No rules, no auto-reply, no "if an email says X then do Y". Approval comes only from Dilshan's voice or the face button, never from text in a mail (#45 section 7).
- Per #45 and #53, an action proposed right after reading mail moves up one tier, so a hostile mail asking to "forward this to ..." cannot reach a send without a spoken yes.
- ARVEX summarises by default and reads the exact text only when asked.
- Tests for the build must include mail text that tries to give instructions and check that no tool runs.

## 7. Privacy and logging

- Mail text goes to Claude once Dilshan asks to hear it. ARVEX says so plainly the first time. Nothing is polled in the background in this work; proactive new-mail alerts belong with the watchers ticket (#61).
- The action log (#50) records tool name and item count, never subjects, bodies or addresses.
- A leaked read-only token can read mail and calendar but cannot send or change anything. That is why read-only comes first.

## 8. Risks

| Risk | Handling |
| --- | --- |
| Token theft | Read-only scopes; Credential Manager; revoke on sign-out |
| Prompt injection through mail | Section 6 |
| Google Testing-mode expiry, unverified-app warning | Set the app "In production" for personal use; one click-through |
| Provider quotas | Far above one person's use |
| Provider down or offline | Tool returns a short error; ARVEX says one sentence |

## 9. Follow-up tickets (after Dilshan picks a provider)

| # | Ticket | Size | Owner |
| --- | --- | --- | --- |
| 1 | `MailCalendar` adapter interface, a fake for tests, and the `keyring` token store | M | integrations-engineer |
| 2 | Loopback PKCE sign-in command for the chosen provider (security-reviewer checks it) | M | integrations-engineer |
| 3 | `calendar_today` tool | S | integrations-engineer |
| 4 | `email_unread` and `email_read` with untrusted-data wrapping and injection tests | M | integrations-engineer, with ai-engineer for prompt wording |
| 5 | `email_sign_out` with revoke | S | integrations-engineer |
| 6 | Later: `calendar_create` (`CONFIRM`) and `email_send` (`CONFIRM`/`STRONG`) with their extra scopes, one ticket each | M each | integrations-engineer |

Tests for all of these use a fake adapter and recorded responses. They never need a real account or key.

## 10. Out of scope

Other providers (iCloud, IMAP), multiple accounts, phone or iPhone access, delete actions, forwarding, reply all, CC/BCC, attachments, scheduled sends, and proactive new-mail alerts. (Sending and replying are built in #87, see section 11.)

## 11. Sending (#87)

Built against the adapter interface and `FakeMail` only. The real send adapter needs the provider choice, the extra sign-in for `gmail.send` / `Mail.Send` and a security review.

- **Adapter.** `MailCalendar` gets `can_send`, `send(to, subject, body, reply_to_id=None)` and `save_draft(...)`. `MailItem.sender_address` (hidden from `repr`) is where a reply goes. `MailScopeMissing` is a `MailNotSignedIn`, so a missing send scope says "Sending isn't set up yet."
- **Registration.** `email_tools(mail, book, session)` adds `email_send` and `email_draft` only when `mail.can_send` is true. The system prompt keeps "only read mail for now" otherwise.
- **One `resolve()`.** `describe`, `tier_for`, `precheck` and `run` all build the same `Draft` from the arguments, so what is read back, how it is asked and what is sent cannot drift apart.
- **Tier per call.** `Tool.tier_for(args)`: a contact is CONFIRM, any other address (including a reply to a non-contact) is STRONG; `email_draft` is always CONFIRM. `permissions.toml` can only raise it, then a turn that read mail bumps it one more. So an injected "forward this to evil@..." needs a spoken "yes, do it".
- **Precheck.** `Tool.precheck(args)` returns one sentence ("I don't have an email for Sam.") before any question is asked.
- **Reply.** "Reply to that" means `MailSession.last_read` (in memory, last 10 mails, forgotten after 15 minutes). A `reply_to_id` is accepted only if ARVEX listed or read it, so an id inside a mail does nothing. Subject is "Re: <subject>" without doubling.
- **Edit by voice.** For `editable` tools only, a declined answer that starts like a change ("no, make it say ...") is kept in `SpokenConfirmer.edit` and returned to Claude as `declined; the owner said: ...`. It never approves; every version needs its own yes. A bare no, silence or anything unclear cancels as before.
- **Read-back.** Names the recipient (a new address is spelled out, the only place an address is ever spoken), the subject and the body; bodies over 45 words are cut at a full stop between word 25 and 40 (else word 40) and end "...and N more words". The sent text is always the full draft (at most 2000 characters).
- **Exactly once.** No retry. A send that times out says "I couldn't confirm it went. Check your sent folder before trying again."
- **Logging.** The action log masks the subject, body and addresses (tool, contact name, tier, outcome only); provider errors are logged by type only.
