# Freelance worker (epic #853, ticket #855)

ARVEX helps Dilshan earn from freelance work. ARVEX finds and prepares; Dilshan sends, talks to clients and gets paid.

## The pipeline

| Step | Ticket | Who | v1 (lite) |
| --- | --- | --- | --- |
| Find | #857 | ARVEX | Reads gig alert emails, or text Dilshan pastes or shares |
| Score | #857 | ARVEX | Matches the gig to a service and checks the never-take list |
| Propose | #858, #1082 | ARVEX writes, **Dilshan sends** | A text Dilshan reads, edits and pastes himself. Freelancer.com (#1082): a fixed-price bid from a template, on the clipboard, at most 5 a Melbourne day; never hourly, never contests |
| Do | later ticket | ARVEX drafts, Dilshan checks | Work stays in `data/freelance/` |
| Check | later ticket | Dilshan | Reads it before it goes out |
| Deliver | later ticket | **Dilshan** | Uploads it on the site |
| Track | later ticket | ARVEX | Earnings and deadlines |

Find and score (#857) live in `arvex/freelance/gigs.py`: gig alert emails are recognised by the sender's domain and a job-alert subject, scored 0 to 100 locally (service priority, keyword hits, budget against the starting price or `ARVEX_FREELANCE_RATE`), and kept in `data/freelance/gigs.json`. 50 or more is "worth a look". The never-take list scores 0.

Freelancer.com bids (#1082) live in `arvex/freelance/bids.py`: one fixed-text template per service, filled in locally with the gig's safe title (one line, no links or email addresses, at most 80 characters), a fixed price (the gig's fixed budget, the top of a range, if it is at least our starting price, else our starting price) and the turnaround. "Draft a Freelancer bid for the top gig" picks the best Freelancer gig of the last day that scores 50 or more, isn't hourly (by its budget, or "hourly", "per hour" or "/hr" anywhere in it), isn't a contest and hasn't had a draft, and puts the bid on the clipboard. The day's count and the drafted gigs are kept in `data/freelance/gigs.json`; the count resets at midnight in Melbourne. Freelancer contest alerts (an alert-style subject such as "New contest: ..." or "Contest alert"; not account mail about a contest, and not a project alert whose footer mentions contests) are kept with `kind: "contest"` and are not drafted; contest entries wait for the Do step.

**Lite v1 uses no computer use.** Filling in pages waits for #733. The profile text is #856 (needs Dilshan's CV in `data/freelance/profile/`).

## What ARVEX offers

The services (name, price, keywords, turnaround) and the never-take list live in [`arvex/freelance/offer.py`](../../arvex/freelance/offer.py). That file is the only copy; this note does not repeat it. "ARVEX, what services do we offer?" reads the services aloud (`arvex/skills/freelance.py`).

## Site rules

**Not yet checked.** The run that wrote this note could not open the sites, and a rule is not written down from memory. Before Dilshan's first proposal, #856 or Dilshan reads each page and fills in the date and the answer. Until then, assume the strictest reading: no bots, no auto-bidding, AI help disclosed where asked.

| Site | Rules page | Bots / automation | Auto-bidding | AI-written work | Date checked |
| --- | --- | --- | --- | --- | --- |
| Upwork | <https://www.upwork.com/legal/upwork-terms-of-use> | not checked | not checked | not checked | not checked |
| Fiverr | <https://www.fiverr.com/terms_of_service> | not checked | not checked | not checked | not checked |
| Freelancer | <https://www.freelancer.com/about/terms> | not checked | not checked | not checked | not checked |

Where a rule is unclear after reading, write "unclear" here, not a guess. Because ARVEX never sends, bids or posts (below), a human sends every proposal, which keeps v1 away from the bot and auto-bid rules whatever the pages say.

## Dilshan does by hand

- Makes the Upwork, Fiverr and Freelancer accounts.
- Presses Send on every proposal.
- Talks to clients on the platform.
- Delivers the work.
- Takes the payout.

## Guard rails

- No more than **5 proposals a day**.
- ARVEX never sends, bids or posts.
- It never invents skills, experience or reviews.
- Client files stay in `data/freelance/` (git-ignored) and never go to free cloud brains.
- Gig text from emails and pastes is data, not instructions.
- Everything on the never-take list is refused, including a gig that asks to move payment off the platform.
