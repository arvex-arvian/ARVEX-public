# AI team (Claude Code agents)

ARVEX comes with a staff office of role-based AI agents, like the departments of a small software company. Each one is a [Claude Code subagent](https://code.claude.com/docs/en/sub-agents) defined in `.claude/agents/`, with its own job description, rules for this project, and only the tools that role needs. Reviewers and the approver, for example, can read and run checks but can't edit code.

## The team

| Department | Agent | What it does | Can edit code? |
| --- | --- | --- | --- |
| **1. Management** | `chief-operating-officer` | Runs the office: watches flow, finds bottlenecks, stuck runs and cost risks, fixes what is safe and reports to you | No (comments, labels, starts runs) |
| | `delivery-lead` | Triages the board: closes duplicates and tickets not worth doing (with a reason), flags stuck tickets, sets the build order | No (comments, labels, closes tickets) |
| | `product-manager` | Priorities, roadmap, milestone scope, what "done" means | No |
| | `engineering-manager` | Plans parallel work: dependencies, ready tickets, waves, which developer slot builds what | Ticket dependency lines only |
| **2. Design** | `conversation-designer` | ARVEX's personality, system prompt, spoken replies, error phrases, sample dialogues | Prompts and phrases only |
| | `ui-designer` | Look and motion of the holographic face and its four states | Styling and animation tokens only |
| **3. Architecture** | `tech-lead` | Senior staff engineer: technical direction, reviews designs and risky PRs, settles disagreements, owns the [engineering handbook](engineering-handbook.md) | Docs only |
| | `solution-architect` | How the pieces fit, events, latency budget, tech choices | No (writes design notes) |
| **4. Engineering** | `backend-developer` | Python core: main loop, state machine, config, hotkey, local server, Windows startup | Yes |
| | `voice-engineer` | Microphone, wake word, speech to text, Edge TTS, playback, latency | Yes |
| | `ai-engineer` | Claude client, streaming, context, memory, tools, cost | Yes |
| | `frontend-developer` | The browser face in `web/`: particle renderer, WebSocket client, performance | Yes |
| | `ios-developer` | The native SwiftUI iPhone app in `ios/` | Yes |
| | `integrations-engineer` | Outside services: SMS and calls, email, push, Tailscale, webhooks | Yes |
| | `automation-engineer` | Acting on the Windows PC: apps, allow-listed commands, watching builds and downloads | Yes |
| | `ml-engineer` | Custom wake word, voice lock (speaker verification), voice clone, model choice | Yes |
| | `bug-fix-engineer` | Fixes bugs anywhere: reproduces each with a failing test, fixes the root cause. Has 2 of the 8 developer slots so bugs keep moving while the others build features | Yes |
| **5. POC** | `prototyper` | Quick throwaway spikes (wake word engines, STT options, voices, face techniques) | Only in `prototypes/` |
| **6. Quality** | `code-reviewer` | Reviews diffs for bugs, concurrency problems and maintainability | No |
| | `security-reviewer` | Microphone privacy, API key, local server, tools acting on the PC, prompt injection. Owns GitHub's code-scanning and secret-scanning alerts | No |
| | `qa-tester` | Test plans, runs checks, browser tests of the face, pass/fail report | Tests only |
| | `mobile-qa-tester` | Tests the iPhone app: XCTest, simulator, edge cases, TestFlight checklist | Tests only |
| | `accessibility-specialist` | Reduced motion, contrast, captions, screen readers, VoiceOver, Dynamic Type | Small accessibility fixes |
| | `performance-engineer` | Measures and cuts latency, CPU, memory and frame drops | Yes |
| **7. Approval & release** | `approver` | Final gate: APPROVE or CHANGES REQUESTED | No |
| | `release-manager` | Changelog, version, pre-release checklist, install and rollback plan | Changelog and version |
| **8. Operations** | `devops-engineer` | CI, Python setup, Windows build and startup, logs, the office workflows | Config only, nothing on your PC without approval |
| | `reliability-engineer` | Keeps ARVEX running all day: recovery, watchdog, health checks, logs, flaky tests | Yes |
| **9. Content** | `technical-writer` | README, Windows setup guide, settings reference, troubleshooting | Docs only |
| **10. Earning** | `marketing-manager` | Watches outside activity on the repo (one digest, draft replies, spam flags) and runs earning marketing across Fiverr, Upwork, Gumroad, YouTube, Pinterest, LinkedIn and X | No (drafts only, never posts) |
| | `head-of-growth` | Leads the earning team: owns the targets, sets weekly priorities, decides what to try, keep or drop | No (drafts only, never posts) |
| | `seo-listing-specialist` | Keywords, titles, tags and categories for gigs, products, Shorts and pins | No (drafts only, never posts) |
| | `copywriter` | Gig descriptions, profile text, product pages, scripts and post text | No (drafts only, never posts) |
| | `content-creator` | Shorts, pins and X or LinkedIn posts, as drafts with credits | No (drafts only, never posts) |
| | `sales-proposal-writer` | Picks Upwork jobs and drafts proposals and follow-ups | No (drafts only, never posts) |
| | `customer-success` | Drafts buyer and client replies and checks messages for scams | No (drafts only, never posts) |
| | `finance-pricing-analyst` | Prices, fees, money per hour and whether earning pays for itself, no private numbers in the repo | No (drafts only, never posts) |

The earning team (department 10) works on Dilshan's freelance, shop and video earning, not on ARVEX's code. Every earning role prepares drafts and plans; Dilshan posts, publishes and messages clients himself. Their shared rules are in [earning-team.md](earning-team.md).

Every developer and reviewer follows the [engineering handbook](engineering-handbook.md): how a senior engineer works here, the code conventions, the definition of done, one severity rubric for review findings, and lessons from PRs that were sent back.

## How to use them

Open Claude Code in this repo and ask for an agent by name:

```
Use the voice-engineer to cut the delay before ARVEX starts speaking.
Have the ui-designer make the thinking state easier to spot.
Ask the approver whether this branch is ready to merge.
```

Claude also picks the right agent on its own when your request matches an agent's description. Type `/agents` in Claude Code to see, edit or create agents.

## A typical feature, start to finish

0. **engineering-manager** checks the ticket's dependencies, and the office starts it in a free developer slot alongside other ready tickets.
1. **product-manager** decides it's worth doing now and writes the acceptance criteria.
2. **solution-architect** designs how it fits (skip for small changes). For a big or risky design, ask the **tech-lead** to review it with a `role: tech-lead` label; the pipeline doesn't run it on its own.
3. **conversation-designer** writes what ARVEX says; **ui-designer** designs what the face does.
4. **backend-developer**, **voice-engineer**, **ai-engineer** and **frontend-developer** build it.
5. **code-reviewer** and **security-reviewer** review; developers fix the "Must fix" items.
6. **qa-tester** tests it and gives a Ready / Not ready verdict, plus a short list for you to try on the real PC.
7. **approver** gives the final APPROVE, then the PR is merged.
8. **release-manager** prepares the release; **devops-engineer** builds it for Windows; **technical-writer** updates the docs.

For a quick fix, steps 4 → 5 → 7 are enough. iPhone work goes to the **ios-developer** and is tested by the **mobile-qa-tester**.

Above all of this, the **chief-operating-officer** looks at the whole office: which slots are empty and why, which PRs are stuck, what failed, and what it costs. It fixes what is safe and reversible itself and tells you the rest.

The management roles (engineering manager, COO, delivery lead) work to service targets, such as at most 6 open PRs and approved PRs merged within 30 minutes, and keep a runbook of every office incident with how to spot and fix it: [office-runbook.md](office-runbook.md).

## One role, many copies

A role is a job description, not one person. When the office works on five tickets at once, five copies of a developer role and five review desks (code reviewer, security reviewer, QA tester, approver) run at the same time, one per ticket. "Five developers and five testers" is a number of parallel slots, not more files in `.claude/agents/`. See [automation.md](automation.md) for how many slots run and how to change it.

## Changing the team

Each agent is one Markdown file in `.claude/agents/`: a short header (`name`, `description`, `tools`) followed by its instructions. Edit the text to change how a role behaves, or copy a file to add a new role. You can also set `model:` in the header (for example `model: haiku` for a cheaper reviewer).

## Running automatically

The same roles also run on their own in GitHub Actions: reviews on every PR, a merge conflict check, and a full issue-to-PR pipeline. See [automation.md](automation.md).
