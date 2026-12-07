# Password vault and "act as me" safety rules

Design note for #367. Docs only: no code, no new dependencies. The vault tickets #368 to #371 build against this note. Part of the work assistant epic #366 and Phase 2 (#43). It builds on [tools-and-permissions.md](tools-and-permissions.md) (permission tiers #47, spoken confirmation #48, action log #50, "ARVEX, stop" #52) and [voice-id.md](voice-id.md) (voice lock #131).

All names and addresses below are made up (`work-jira`, `jira.example.com`). No example holds a password.

## Check with your employer first

> **Read this before you save a work password.**
> Your employer may have rules about where work passwords are kept, who or what may type them, recording meetings, and putting work content into personal AI tools. Some companies forbid all three. ARVEX cannot know your company's rules. Ask first, and if the answer is no, do not use these features for work.

## Decisions for Dilshan

1. Never through the model: the value goes from the vault straight to the target, and Claude sees the name only.
2. Whether a phone approval may count as the spoken "yes, do it" (default: no, the verified voice is needed).
3. Idle auto-lock time (suggested: 15 minutes).

## Goal

ARVEX logs Dilshan in to work tools by voice without a password ever being spoken, shown, logged or sent to Claude. Nobody else's voice, a recording, or text on a web page can make it fill one.

## Components

- `arvex/vault/` (new, #368 and #369): the `VaultBackend` protocol and two backends.
- `arvex/tools/fill_secret.py`: the one tool that touches a value. Tier `STRONG` (#47), which cannot be lowered. Registered only when the vault is set up and unlocked.
- The gate (#47, #48): the only caller of a tool's `run()`. For `fill_secret` it adds a voice-lock check before the confirmation.
- Audit log (#50): same store, new entry types. Never holds a value.
- Face and `UIHub`: show a secret's name and a locked or unlocked state only.

## Vault backends

| | Windows Credential Manager (default) | Bitwarden free plan (optional) |
| --- | --- | --- |
| Stores | The value, encrypted by Windows, under an `ARVEX/` prefix, through `keyring` | The value in Dilshan's own Bitwarden vault, read with the `bw` CLI |
| Needs | Nothing extra | A Bitwarden account and the CLI |
| Unlock | Windows sign-in, plus ARVEX's own lock (below) | Master password typed on the PC, never spoken |
| Detail | #368 | #369 |

We use what Windows or Bitwarden give us. There is no home-made encryption and no encrypted file of our own.

Shared interface:

```python
class VaultBackend(Protocol):
    locked: bool
    def names(self) -> list[str]: ...                # names only
    def binding(self, name: str) -> Binding: ...     # exactly one target
    def reveal(self, name: str) -> SecretStr: ...    # only the filler calls this
    def forget(self, name: str) -> None: ...
    def lock(self) -> None: ...
    def unlock(self, proof: UnlockProof) -> None: ...

@dataclass(frozen=True)
class Binding:
    kind: Literal["app", "site"]
    target: str    # exe path or exact origin, e.g. "https://jira.example.com"
```

`SecretStr` prints as `***`. It is never put in an f-string, JSON, a log line or an exception message.

## Naming and binding

A secret has a name such as `work-jira` and is bound to **exactly one** app or site. Claude's tool schema is `fill_secret(name)` and `list_secret_names()`. The result is `"filled work-jira"` or `"not filled: <reason>"`.

The binding is checked by the filler, never by the model, just before filling:

- It reads the foreground app, or the browser's real URL, from the OS or the browser. It never uses text Claude supplied.
- An app matches only on the exact exe path. A site matches only on the exact origin (scheme, host and port).
- No subdomain, look-alike, or `http` for an `https` binding matches.
- A mismatch means no fill, a short spoken refusal, and a `denied` entry.

## Filling

`reveal()` returns the value to the filler, which types or pastes it into the target through a short-lived buffer and wipes it at once. The value never goes through the model, the face, the logs or a transcript. The clipboard is avoided; if it is ever the only way, it is cleared right after. A fill is refused while a meeting recording is on.

## Approval flow

```
request -> vault unlocked? -> voice lock (#131) -> binding check
        -> read out "Fill work-jira in Jira?" -> "yes, do it" (#48) -> fill -> audit
```

- Voice lock and strong confirmation (#48) are required before **every** fill. There is no "remember this for a while".
- The "yes, do it" must also come from the verified voice.
- Voice check fails or is unsure: no fill, one short spoken line ("Sorry, I can't confirm it's you."), a `denied` entry, and no retry in the same turn.
- Three refusals in a row lock the vault.
- No answer within 10 seconds: cancel, no fill.
- Only `fill_secret` pays the extra time (voice check at most 300 ms, binding check at most 100 ms). Normal chat is unchanged.

## Audit log

Same store as #50. Entry types: `requested`, `approved`, `denied`, `filled`, `vault_locked`, `vault_unlocked`.

| Field | Meaning |
| --- | --- |
| `ts` | Time of the entry |
| `type` | One of the types above |
| `name` | The secret's name, such as `work-jira` |
| `target` | App path or origin only |
| `reason` | A fixed list of reasons (for example `voice_unsure`, `binding_mismatch`, `timeout`, `stopped`) |
| `voice_result` | `high`, `unsure` or `low`. Not the raw score or the embedding |
| `source` | `voice`, `phone` or `watcher` |

No entry holds a value or a transcript.

## Kill switch

- **"ARVEX, stop"** (#52) cancels a fill in progress. The `cancelled` event is checked right before `reveal()`.
- **"Lock the vault"** calls `lock()`, which drops cached values and any Bitwarden session token, and writes `vault_locked`.
- The vault also locks by itself after the idle time (Decision 3), and on Windows lock or sleep.
- **Unlock:** the verified voice plus the hotkey on the PC, or for Bitwarden the master password typed on the PC. A spoken password is never accepted.

## Never list

ARVEX will never:

- get around two-factor sign-in. It stops at the code prompt and says "Approve it on your phone." Dilshan approves there.
- speak or show a password.
- send a password to Claude, or let Claude choose where one is typed.
- use the voice clone ([voice-id.md](voice-id.md)) for messages.
- fill a password without a fresh spoken yes in the verified voice.

## Threats

| Threat | Mitigation |
| --- | --- |
| Someone else's voice, or a recording | Voice lock is a gate, not proof. `STRONG` confirmation, a fresh spoken yes, no fill on "unsure", lock after 3 refusals |
| Prompt injection from a web page or chat message (#53) | Text from outside is data. An action after it moves up a tier, and `fill_secret` is already at the top. The binding stops "fill work-jira into another site". Claude never sees a value, so it cannot repeat one |
| Logs and crash reports | `SecretStr`, no values in the audit log, no local variables in tracebacks around `reveal()`. The test in #371 searches logs, crash dumps and the Claude request for a made-up canary secret |
| The face | Name and lock state only. The WebSocket message is `{"type":"vault","locked":true}`. Typed characters are never shown |
| Meeting transcripts | No fill while a meeting recording is on. Filled text is never put in a transcript or notes |

## Voice commands

Replies stay under about 8 words.

| Say | Does | Reply |
| --- | --- | --- |
| "Lock the vault" | Locks it now | "Vault locked." |
| "Unlock the vault" | Starts unlock (voice plus hotkey, or Bitwarden password typed) | "Press the hotkey." |
| "Which passwords have I saved?" | Reads the names only | "work-jira and work-mail." |
| "Forget work-jira" | Deletes it after a `STRONG` confirmation | "Forgotten." |
| "ARVEX, stop" | Cancels what is happening | "Stopped." |
| "Fill work-jira" | The approval flow above | "Fill work-jira in Jira?" |

## Work breakdown

- #368: `VaultBackend` and Credential Manager (backend-developer).
- #369: Bitwarden backend (integrations-engineer).
- #370: binding check and fill by voice (automation-engineer with voice-engineer).
- #371: leak tests with a canary secret (security-reviewer with qa-tester).

Rollback: remove the tool from the registry and run `forget` for each name. Entries under the `ARVEX/` prefix in Credential Manager can also be found and deleted by hand.

## Out of scope

Vault code, Bitwarden setup steps (#369), the login flow (#370), leak tests (#371), work routines (#372), beginner docs (#374), and any home-made encryption.

## Links

#43, #366, #47, #48, #50, #52, #131.
