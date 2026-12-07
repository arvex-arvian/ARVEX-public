# Design note: the digital-product shop

Ticket #862, part of the earning tracks (epic #854). Docs and data only: no code, no new dependencies, no network calls, nothing published. It is the plan for the shop build tickets.

## 1. Pipeline

| Step | Who | Output |
| --- | --- | --- |
| Idea | ARVEX suggests, **Dilshan picks** | an entry in `docs/product/shop-ideas.json` |
| Make | ARVEX, as a background job | files in `data/shop/<id>/` |
| Check | ARVEX runs automatic checks (file opens, formulas work, no placeholder text, AI-use note present), then **Dilshan opens and tries the product** | `data/shop/<id>/check.json` |
| List | ARVEX drafts title, description and cover. **Dilshan uploads and publishes on Gumroad by hand** | `listing.md`, `cover.png` |
| Track | ARVEX reads sales (read-only) and drafts replies to buyers. **Dilshan sends every reply** | `data/shop/sales.jsonl` |

Hard rules:
- ARVEX never publishes, edits a listing or replies to a buyer on its own.
- ARVEX code never calls a Gumroad endpoint that creates, edits or publishes anything. Sales tracking uses a read-only token (`GUMROAD_ACCESS_TOKEN`, added to `.env.example` without a value when the sync ticket lands).
- The build ticket for the shop code includes a test that it has no POST, PUT or DELETE calls to Gumroad.

## 2. Storage

Tracked in git: `docs/product/shop-ideas.json`, a JSON list of the ideas on offer (JSON, so the standard library reads it and we add no YAML package). Each entry has `id` (kebab-case, also the folder name), `title`, `type` (`excel`, `notion`, `pdf` or `prompt-pack`), `one_line`, `price_usd`, `effort` (`S`, `M` or `L`) and `status`, which is always `"idea"` in git. `tests/test_shop_ideas.py` checks the shape. It lives in `docs/`, not `data/`, because `data/` is git-ignored.

Git-ignored, under `data/shop/`:

```
data/shop/
  <id>/product.json   # live status: idea|making|checked|ready|listed|retired, made_at, gumroad_url
  <id>/files/...      # the .xlsx / .pdf / .md deliverables
  <id>/cover.png
  <id>/listing.md
  <id>/check.json
  sales.jsonl         # one line per sale: date, product id, price, fee, net. No buyer email
```

ARVEX never rewrites the tracked ideas file at runtime. Progress lives in `product.json`, so ARVEX work never leaves `git status` dirty. Buyer emails and names stay out of `sales.jsonl` and out of Claude prompts.

## 3. Planned code (later tickets, not built here)

- `arvex/shop/`: `load_ideas(path)`, a `ShopStore` for `data/shop/`, `make_product`, `check_product`, `draft_listing`.
- `arvex/skills/shop.py`: the voice commands below.
- A read-only sales sync (integrations-engineer).
- Making a product uses Claude: cap each make job (for example one draft and one revision) and log tokens per product, so cost can be compared with sales.

### Planned voice commands

| Say | What happens |
| --- | --- |
| "ARVEX, give me a shop idea" | Picks a random `idea` entry locally, no Claude call. Under 1 s to first word. |
| "ARVEX, how are sales?" | Totals this month from `sales.jsonl`. Says how old the numbers are when offline. |
| "ARVEX, make the <title>" | Starts a background make job and reports when done. |
| "ARVEX, what is ready to list?" | Lists products that passed the check. |

They are built in the shop build tickets and added to `docs/VOICE_COMMANDS.md` then.

## 4. Tools and dependencies

Only free tools: `openpyxl` (MIT, Excel), `python-docx` (MIT, Word), Pillow (already in `requirements.txt`, for covers) and Gumroad's free API. This PR adds none of them; later tickets add `openpyxl` and `python-docx` when they need them. PDF guides: write Markdown, turn it into HTML and print with headless Edge (`msedge --headless --print-to-pdf`), which adds no package (alternative: `reportlab`, BSD; the approver signs off when the PDF ticket comes up). Notion templates are built in Notion by hand from a Markdown outline, with no Notion API work.

## 5. Gumroad rules

**Not yet checked against Gumroad's pages.** The author had no web access, so the facts below come from memory of Gumroad's published terms. Fees change. Before the first listing, open each link, confirm the fact, and replace "not yet checked" with "checked on <date>".

| Fact | Link | Status |
| --- | --- | --- |
| Per-sale fee on sales through your own link: 10% plus 50 cents per sale | [gumroad.com/pricing](https://gumroad.com/pricing) | not yet checked |
| Discover / marketplace sales (the buyer found you on Gumroad): 30% | [gumroad.com/pricing](https://gumroad.com/pricing) | not yet checked |
| No listing fee and no monthly fee | [gumroad.com/pricing](https://gumroad.com/pricing) | not yet checked |
| Payment processing fees may be charged on top of Gumroad's fee | [gumroad.com/pricing](https://gumroad.com/pricing) | not yet checked |
| Payouts: sent on a regular schedule to a bank account or PayPal once a minimum balance is reached; payout details must be set up first | [Gumroad help center](https://gumroad.com/help) | not yet checked |
| Content: your own original work or work you have the rights to sell; no misleading claims about what a product does or earns | [Gumroad prohibited products](https://gumroad.com/prohibited) | not yet checked |
| AI use: read Gumroad's current rule on AI-generated content and any disclosure it asks for. Until then, every listing says plainly that AI helped make the product | [Gumroad prohibited products](https://gumroad.com/prohibited) | not yet checked |

Example, if the 10% + $0.50 figure holds: a $9 product sold through Dilshan's own link costs $0.90 + $0.50 = $1.40, leaving about $7.60 before processing fees.

What matters to us: original work only (no copied templates), no invented reviews or income claims in a listing, and the AI note in every listing.

## 6. Honest outlook

Most digital products sell little or nothing. A first batch of ten low-priced products may earn nothing for weeks, and at a few dollars per sale after fees it takes many sales to reach a small monthly sum. Traffic is the hard part, and ARVEX does not create it. Treat the shop as a cheap experiment: the only cost is Claude's tokens for making products, and Dilshan drops any product that doesn't sell. No income is promised.

## 7. Risks and rollback

- **Accidental publishing or buyer contact:** prevented by design (no write calls; Dilshan does every upload and reply).
- **Quality and originality:** the Check step blocks listing, and Dilshan tries every product.
- **Cost:** capped make jobs, tokens logged per product.
- **Rollback:** this PR is docs and data only, so a revert is enough.
