# Hybrid brain: Claude-level answers for A$0

Ticket #684, part of Phase 3 (epic #161). Approved by Dilshan on 2026-10-26.

## Why now

- ARVEX's brain is Claude (Sonnet 5.5). The $100 Claude API promo credit ends on **2026-11-28**. After that every answer costs real money.
- Phase 3 already planned a free local brain (#161, "local first" in #171), but it was queued behind the whole of Phase 2 and the iPhone app, and nobody had checked what Dilshan's laptop can run. This plan pulls the money-saving part forward and fits it to the real PC.
- Rule: free only. No paid plans, no rented GPUs, no new laptop.

## The idea

Each request goes to the cheapest brain that can answer it well:

| Tier | Brain | Handles | Cost | Speed |
| --- | --- | --- | --- | --- |
| 1 | **Ready-made rules** (no AI) | time, date, volume, mute, open or close an app, face, sleep, wake, stop | free | instant, offline |
| 2 | **Local model** (Qwen2.5 3B or 7B, 4-bit, Ollama) | short chat, simple questions, simple tool calls | free | a second or two, offline |
| 3 | **Claude** | hard questions: reasoning, coding, long documents, anything the local model is unsure of | API credit | as today |
| 4 | **Free cloud backups** (Groq, then Gemini free tiers) | Claude's job when the credit is low or over, Claude is down, or the monthly cap is reached | free | close to Claude |

Tiers 1 and 4 land first, because they save the most and protect ARVEX before the credit ends. Tier 2 comes after, because it needs more work to match Claude's quality.

## Fit and cost check

**Dilshan's PC:** i7-13620H (10 cores), 32 GB RAM with about 23 GB in use when idle, Intel UHD graphics only (no AI GPU), about 61 GB free disk.

- No GPU means the local model runs on the CPU. A 4-bit **3B** model needs about 2.5 GB RAM and should reply at roughly 15 to 25 words a second. A 4-bit **7B** model needs about 5 GB and roughly 6 to 10 words a second. These are estimates; #164 measures the real numbers.
- With 23 GB already in use, a 7B model is tight while Docker and WSL are running. #687 shows what is using memory and how to free it (cap WSL memory, stop Docker starting with Windows). Start with 3B and move to 7B only if the evals (#166) need it.
- Speech to text (Whisper `small.en`) and the face already use some CPU, so the local model stays loaded but idle between turns (#222).

**Running costs:**

| Item | Today | After this plan |
| --- | --- | --- |
| Claude API | promo credit, ends 2026-11-28 | only hard questions, under a monthly cap (#223) |
| Groq free tier | not used | free backup, rate limited per minute and per day. Private turns never go there by default (#690) |
| Gemini free tier | not used | second free backup. Google may use free-tier prompts to improve its products. Private turns never go there by default (#690) |
| Ollama, Qwen2.5 | not used | free, runs on the PC, nothing leaves it |

**Risks raised now:**
- Free tiers can change their limits or end. That is why there are two of them, and the local brain behind them.
- Small local models make more tool mistakes. They go through the same permission gate, and risky tools need one extra confirmation with a local brain (#172).
- Free cloud terms can change, so both Groq and Gemini are treated as "shares data": private turns (email, notes, memory, screen, contacts) stay with Claude or the local brain unless Dilshan turns on `ARVEX_PRIVATE_TO_FREE_CLOUD`.
- If #164 shows the 3B model is too slow on this PC, tier 2 is skipped and ARVEX runs on tiers 1, 3 and 4. That still costs nothing beyond the Claude cap.
- Groq and Gemini need a free API key each. ARVEX works without them; adding a key is a two-minute step with beginner instructions (#686, #689).

## Work order

The office starts this track after the accent work (#678 to #683) and voice tickets (#274). Every ticket below says "Starts after #274 and #684".

| # | Ticket | Depends on | ETA |
| --- | --- | --- | --- |
| 1 | #685 Instant answers with no AI | #274, #684 | 2026-10-31 |
| 2 | #167 Brain provider interface | #684, #46 | 2026-11-01 |
| 3 | #223 Track Claude spending with a monthly cap | #167 | 2026-11-02 |
| 4 | #686 Groq free tier backup | #167 | 2026-11-03 |
| 5 | #689 Gemini free tier backup | #686 | 2026-11-04 |
| 6 | #690 Switch to a free backup when credit runs low, expires or Claude is down | #223, #686, #689 | 2026-11-07 |
| 7 | #218 Run with no Anthropic key | #167 | 2026-11-07 |
| 8 | #164 Hardware check | #684 | 2026-11-04 |
| 9 | #687 Free memory for the local brain | #164 | 2026-11-05 |
| 10 | #168 Ollama provider | #167 | 2026-11-06 |
| 11 | #222 Keep the local model ready | #168 | 2026-11-08 |
| 12 | #219 Fit the conversation into the local model's memory | #168 | 2026-11-08 |
| 13 | #166 Evals: one test suite to grade any brain | #684 | 2026-11-06 |
| 14 | #221 Short ARVEX persona for local models | #168, #166 | 2026-11-10 |
| 15 | #220 Reliable tool calls from small models | #168, #166 | 2026-11-11 |
| 16 | #172 Local models go through the same safety gate | #167, #47, #53 | 2026-11-09 |
| 17 | #170 Online and offline fallback | #168, #690 | 2026-11-12 |
| 18 | #171 Local first, Claude only for hard questions | #170, #166, #223, #685, #172 | 2026-11-14 |

Rows 1 to 6 are the free safety net and must be live before 2026-11-28. The accent tickets and #274 are due by 2026-10-30, so there are four weeks of slack. If they slip past 2026-11-14, rows 1 to 6 jump ahead of them so the deadline still holds. The rest of Phase 3 (local voice, vision, fine-tuning, installers) keeps its original order after Phase 2.

## Work jobs and the Max plan

Bigger work jobs (drafts, proposals, products) run through Claude Code on the Max plan instead of the API, with on/off switches per source and a cap so the office isn't starved. See `brain-sources.md` (#961).

## How we'll know it works

- The usage log shows what share of turns each brain answered and the Claude spend per day. Goal: under a third of turns reach Claude once #171 is live.
- The eval suite (#166) shows no drop in persona, tool-call or safety scores against Claude-only. Run it with
  `python -m arvex.evals --brain claude` and `--brain ollama`, then `--compare` the two results files: see
  "How to run the evals" in `tests/evals/README.md`. First Claude and Ollama numbers: not recorded yet.
- ARVEX keeps answering with the Claude key removed (#218, #690).

## Process fix

This plan came late because phase planning never checked hardware fit or running costs. #688 adds a "Fit and cost check" to every phase plan (product manager and COO), and the COO flags any credit or trial ending within 30 days.
