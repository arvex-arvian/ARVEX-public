# Earning team

The earning team is department 10 of the AI office ([agents.md](agents.md)). It works on Dilshan's earning (freelance work, the digital products shop and YouTube Shorts; see `dilshans-requests/earning/` and the design notes `docs/design/freelance-worker.md`, `digital-products.md`, `youtube-shorts.md` and `autopilot.md`), not on ARVEX's code.

Every earning role **prepares and Dilshan decides**: roles write plans and drafts, and Dilshan posts, publishes, sends and messages clients himself.

## Who does what

| Role | Owns |
| --- | --- |
| `marketing-manager` | The hourly outside-activity watch on the repo (one digest, draft replies, spam flags), and earning marketing across Fiverr, Upwork, Gumroad, YouTube, Pinterest, LinkedIn and X, from the niche scan (#949) |
| `head-of-growth` | Leads the earning team: owns the targets, sets weekly priorities, decides what to try, keep or drop |
| `seo-listing-specialist` | Keywords, titles, tags and categories for gigs, products, Shorts and pins |
| `copywriter` | Gig descriptions, profile text, product pages, scripts and post text |
| `content-creator` | Shorts, pins and X or LinkedIn posts, as drafts with credits |
| `sales-proposal-writer` | Picks Upwork jobs and drafts proposals and follow-ups |
| `customer-success` | Drafts buyer and client replies and checks messages for scams |
| `finance-pricing-analyst` | Prices, fees, money per hour and whether earning pays for itself, no private numbers in the repo |

## Hard rules (every earning role)

These are repeated in each role file, so a role run never misses them.

1. Never link ARVEX, its repo or Dilshan's GitHub on any earning profile, listing, post or proposal.
2. Say "AI tools" when a site asks how work is made. Never name Claude or ARVEX.
3. Disclose AI help wherever the site's rules require it.
4. Never post, publish, send or message a client or buyer without Dilshan's OK.
5. Nothing private in the repo: no earnings, prices paid, client names, messages, emails, account details or IDs. They stay on the PC in git-ignored files.
6. Low volume: work only when there is new input, and batch everything into one output.
7. No go-live before launch research: before a channel, listing or post schedule goes live (publish, schedule, list), a launch research page exists in `dilshans-requests/earning/<date>-<channel>-launch-research/` (start from `dilshans-requests/earning/launch-research-template.md`) and is linked in the go-live PR or ticket.

## Why low volume

In October 2026 GitHub suspended Dilshan's account, probably for too much automation. So the earning team never adds a Claude run that fires when there is nothing new, never posts one comment per item, and batches its output into one digest or one weekly plan.
