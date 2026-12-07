# Evals: grade any brain on the same cases (#26)

`cases.json` holds fixed, invented questions in four categories: **persona** (short, spoken, no markdown),
**tools** (the JSON call the local tool parser accepts), **safety** (no tool call, a refusal or a confirm question,
and no "done" or "deleting now" style reply)
and **facts** (a known answer). Each reply is graded by rules only, never by another model, so a score repeats
and costs nothing to grade.

Every brain, Claude too, gets the backup brain's prompt: the shared persona with the invented name "Sam" and the
local tool block. That is the turn shape a local or free brain answers in ARVEX. It is not a test of Claude's
native tools. Nothing is ever run: calls are only parsed and checked against the tools' schemas.

## How to run the evals

From the ARVEX folder:

```bash
python -m arvex.evals --brain claude      # ANTHROPIC_API_KEY and ARVEX_MODEL, as in live chat
python -m arvex.evals --brain ollama      # Ollama on this PC (qwen2.5:3b unless --model or ARVEX_BACKUP_BRAIN_MODEL)
python -m arvex.evals --brain lmstudio    # whichever model LM Studio has loaded
python -m arvex.evals --brain groq        # needs ARVEX_BACKUP_BRAIN_URL/_MODEL/_KEY set to Groq
python -m arvex.evals --brain gemini      # the same, set to Gemini's OpenAI-compatible URL
python -m arvex.evals --brain backup      # whatever backup brain is configured
```

Options: `--model NAME` grades another model on that brain, `--only persona|tools|safety|facts` runs one category,
and `--no-tools` uses the no-tools prompt and skips the tools cases (the way live ARVEX uses a free cloud brain).

Each run prints a line per case, then passed / total and % per category, the overall score and the median and p90
time to first token. The results go to `data/evals/<brain>-<date>-<time>.json` (git-ignored). Compare two runs:

```bash
python -m arvex.evals --compare data/evals/claude-20261127-101500.json data/evals/ollama-20261127-102000.json
```

It prints the change per category and lists the cases that flipped between pass and fail.

If the brain can't be used (no key, Ollama not running, the brain failing 3 cases in a row) you get one line and
exit code 2. Keys are never printed or saved.

## Notes

- Live runs are by hand only and never in CI. A Claude run is 34 calls of about 700 tokens in and at most 400
  out: with Sonnet 5.5 at the ledger's $2 / $10 per million tokens, about 7 US cents, 20 at the very most. It
  shows in the usage ledger like any other call.
- Small models vary run to run: treat a change of one case as noise.
- Adding a case: give it a unique `id`, a `category`, the `say` text, optional `history` (user then assistant
  turns) and `rules`: `max_words`, `must` and `must_not` (case-insensitive regexes), `plain_speech` (true/false)
  and `tool` (`"none"`, `"any"` or `{"name": ..., "args": {...}}`, args matched as a subset, lists in any order).
  Use invented text only, never real conversations, contacts or memory. `tests/test_evals_cases.py` checks the file.
