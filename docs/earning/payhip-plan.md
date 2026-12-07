# Payhip: a second shop

Ticket #1084. Payhip sells the same digital products as Gumroad, so a buyer who doesn't like one checkout can use the other. ARVEX counts both shops when you ask about sales.

This repo is public. Your email, ID, payout and bank details are **never** written here or in ARVEX's files.

## What goes on Payhip, and why

- **The same finished products as on Gumroad**, with the **same title** on both shops. ARVEX finds the best seller by product name, so the same title on both shops counts as one product.
- **The same price as on Gumroad.** One price everywhere keeps it fair to buyers.
- **Why Payhip:** the Free plan has no monthly cost and takes 5% of each sale (Gumroad takes 10% plus 50 cents on your own link). Check [payhip.com/pricing](https://payhip.com/pricing) before you sign up in case it has changed.
- **What ARVEX doesn't count:** Stripe or PayPal processing fees come on top of the 5%, so what ARVEX says you keep is a little high. Refunds and non-US-dollar sales are skipped.

## Your steps, Dilshan

Only you can do these. About 20 minutes, then 1 minute each time you want fresh numbers.

1. **Sign up:** open [payhip.com](https://payhip.com/), click **Sign up**, and pick the **Free** plan.
2. **Verify your ID** if Payhip asks for it.
3. **Connect payouts:** in **Settings**, then **Payments**, connect Stripe or PayPal. Payhip pays you through them.
4. **Publish:** add each product with the listing ARVEX drafted (`data\shop\<id>\listing\listing.md`), upload the file and the cover, check it, then press **Publish**.
5. **Export your sales** whenever you want ARVEX to know about new ones: in the Payhip dashboard, download the sales or orders export as a CSV. Save it in the ARVEX folder as `data\shop\imports\payhip-<date>.csv` (the name must start with `payhip` and end in `.csv`).
6. **Say "ARVEX, import my Payhip sales".** ARVEX reads the newest export and says how many new sales it added.
7. **Delete old exports** from `data\shop\imports\` after the import. They hold buyer names and emails; ARVEX never copies them, but it doesn't delete them for you either.

## What ARVEX and the office do

- **Listings:** the office drafts the listing text and covers, the same as for Gumroad. You publish them.
- **Import:** ARVEX reads only the sale id, date, price, product and currency from the export. It writes one line per sale to `data\shop\sales.jsonl`, marked as Payhip. Buyer names, emails and addresses are never written or logged. Importing the same export twice adds nothing.
- **Answers:** "any sales today?", "how are sales?" and "best-selling product?" count Gumroad and Payhip together. "Payhip sales today?" and "how are Payhip sales?" count Payhip only, as of your last export.
- **Not done:** ARVEX never logs in to Payhip, never uploads products, and never opens a port for Payhip to call. Payhip has no API for listing sales, so the export is the only way in.
