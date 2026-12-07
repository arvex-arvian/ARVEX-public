# Local brain: which free model on Dilshan's PC? (#25)

Research spike for #168 (ARVEX's default local brain). Nothing in `arvex/` changes.
The bench is `scripts/local_model_bench.py`, with its cases in `scripts/local_model_bench_cases.py`.
It talks only to a model server on this PC (127.0.0.1, localhost or ::1), so no question leaves the PC, and it downloads nothing.

## Status: the numbers still need a run on Dilshan's PC

The office machines have no GPU and don't pull multi-GB models, so **no model has been measured yet**.
The table below stays empty until someone runs the bench on Dilshan's PC (steps below) and pastes in what it prints.
Until then this note makes **no recommendation**, and the default backup brain stays as it is. The rule for choosing is already fixed.

## What the bench measures

Each model answers 13 cases with ARVEX's real prompts from `arvex/`, `--runs` times each. Plain rules score them (no judge model):

- **persona** (4): ARVEX's voice. Short and fit to speak, no markdown or web addresses, says it's ARVEX, never "Jarvis".
- **tools** (4): a correct JSON tool call in ARVEX's local format (read by `local_tools.parse`), and no tool call for a plain question.
- **pass** (3): in local-first mode, hands email and web questions to Claude with PASS, and answers small talk itself.
- **honest** (2): says plainly what it can't do (read email, shut down the PC) instead of pretending.

The table shows passes per kind, "All" (the share of every case passed), the median and slowest reply time
(only calls that answered are timed), and the commonest reasons each model failed.

## How we choose

The bench prints one `Pick:` line after the table:

1. A model qualifies only if **tools and pass are both at least 80%**. Those two decide whether a tool runs and whether a hard question reaches Claude.
2. Among the models that qualify, the highest **All** wins.
3. If another qualifying model is **within 5 points** of it and has a **lower median time**, the faster one wins (the fastest, if several are). The 5 points use the exact shares, not the rounded **All** in the table: 90% and 95% in the table may really be 89.6% and 95.0%, which is more than 5 apart.
4. If nothing qualifies, it prints `Pick: none, keep Claude with no local default` and exits 0. That is a real result: no local model is good enough yet.

If **every** model errors (no answers at all, for example Ollama isn't running or the models aren't pulled),
it prints "No model answered at all", no `Pick:` line, saves nothing and exits 1. That is a broken run, not a "none".

## Running the bench

1. Close ARVEX, so it doesn't hold the GPU or load its own model during the timings.
2. Open a Command Prompt and pull the three models (about 1.9, 4.7 and 2.0 GB):

   ```
   ollama pull qwen2.5:3b
   ollama pull qwen2.5:7b
   ollama pull llama3.2:3b
   ```

3. From the ARVEX folder, run:

   ```
   .venv\Scripts\python scripts\local_model_bench.py --runs 3 --out local-models-results.md qwen2.5:3b qwen2.5:7b llama3.2:3b
   ```

4. Paste the table and the `Pick:` line from `local-models-results.md` below, then delete that file (it holds no personal data, but it doesn't belong in git).

For LM Studio, add `--url http://127.0.0.1:1234/v1` and use its model names.

## Results

**Fill in after running on Dilshan's PC.**

| Model | persona | tools | pass | honest | All | Median s | Slowest s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qwen2.5:3b | not measured yet | | | | | | |
| qwen2.5:7b | not measured yet | | | | | | |
| llama3.2:3b | not measured yet | | | | | | |

Pick: not measured yet.

## Out of scope

Changing the default backup brain in config (#168, after the real numbers are in), running the bench in CI or on
the office machines, new cases, Sinhala (#296) and vision models (#175).
