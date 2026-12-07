
### Shop sales and buyer replies

ARVEX answers these itself. It asks Gumroad and Leanpub for new sales only when you ask (read-only requests to both shops at once, 2 seconds at most, never more than once a minute per shop) and keeps one line per sale in `data\shop\sales.jsonl`: shop, date, product, price, fee and what you keep. No buyer name or email is ever saved. Set `GUMROAD_ACCESS_TOKEN` and, for Leanpub, `LEANPUB_API_KEY` and `LEANPUB_BOOK_SLUG` (see [earning-handover.md](earning-handover.md)); a shop that isn't set up is left out, and with neither ARVEX says Gumroad isn't connected yet. Gumroad fees are 10% plus 50 cents, or 30% for Discover sales; refunds and payment processing fees are not taken off. Leanpub counts the royalty Leanpub reports (80% of the price when it reports none). Leanpub doesn't give a purchase date, so a Leanpub sale counts on the day ARVEX first sees it. Sales already there on the first Leanpub sync are from before ARVEX was watching: they are saved but never counted as today's or this month's.

Shop names are said only when Leanpub is connected; with Gumroad alone the answers are as below.

| Say | What happens |
| --- | --- |
| "any sales today?" | "Two sales today, $15.20 after fees." or "No sales today yet." With both shops: "Three sales today, $24.10 after fees: two on Gumroad, one on Leanpub." |
| "best-selling product?" | The product with the most sales this month, with both shops "…, on Leanpub." |
| "how are sales?" | This month's count and what you keep after fees, from both shops |
| "how are sales on Leanpub?" / "how are my sales on Gumroad?" / "how are Leanpub sales?" | One shop, this month: "Two sales on Leanpub this month, $19.20 after fees." or "No Leanpub sales this month yet." Not set up: "Leanpub isn't connected yet. The setup guide shows how." |
ARVEX answers these itself. It asks Gumroad for new sales only when you ask (one read-only request, 2 seconds at most, never more than once a minute) and keeps one line per sale in `data\shop\sales.jsonl`: date, product, price, fee and what you keep. No buyer name or email is ever saved. Set `GUMROAD_ACCESS_TOKEN` first (see the setup guide); without it ARVEX answers from saved sales only (Payhip, or an earlier Gumroad sync), and says "No shop is connected yet" when there are none. Fees are 10% plus 50 cents, or 30% for Discover sales, and 5% on Payhip; refunds and payment processing fees are not taken off.

| Say | What happens |
| --- | --- |
| "any sales today?" | Both shops: "Two sales today, $15.20 after fees.", "Three sales today, $22.70 after fees: two on Gumroad, one on Payhip." or "No sales today yet." |
| "best-selling product?" | The product with the most sales this month on both shops (by product name, so use the same title on each) |
| "how are sales?" | This month's count on both shops and what you keep after fees |
| "draft replies to buyers" | Says "Checking buyer mail.", then saves at most five reply drafts for unread mail from people who bought in the last 30 days. They land in your mail drafts; you check and send them yourself. ARVEX never sends buyer mail. Claude sees the product facts and the buyer's question with no name or email, and a plain template is used if Claude fails |

If Gumroad can't be reached, the sales questions answer from the last sync and say how old it is ("as of 9:40 this morning"). With both shops, a shop that can't be reached gets its own short sentence: "Leanpub as of 7:00 this morning." or "I couldn't reach Leanpub." Replies to buyers need Gumroad to be reachable, because that is how ARVEX knows who bought; they also need a connected mail account, which isn't built yet ("Mail isn't connected yet" until then).

