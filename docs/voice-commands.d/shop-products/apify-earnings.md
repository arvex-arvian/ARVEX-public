### Apify earnings

ARVEX answers itself (#1073, #1250) from the Apify Analytics export you save in `data\earning\apify\` (the newest `.csv` file there is read; steps in the setup guide). It is a local file read, with no network and no token: Apify has no earnings API we could confirm. The last value seen for each month is kept in `data\earning\apify.json`, amounts only. With no export saved, ARVEX says "I don't have an Apify export yet; save it to data/earning/apify." The amount is what you keep after Apify's 20% and the platform cost, and it can move until Apify's payout invoice on the 14th of the next month, so ARVEX says "about".

| Say | What happens |
| --- | --- |
| "how much did Apify make this month?" / "how much has Apify earned so far this month?" | "Apify made about $12.40 so far this month." or "Apify made nothing so far this month." |
| "how much did Apify make last month?" | "Apify made about $12.40 last month." Before the 14th, or from an export saved before then: "..., not final yet." |

If the export has no row for that month: "The Apify export has nothing for October yet; save a newer one." If it can't be read: "I couldn't read the Apify export. Last I saw, it had made about $12.40 this month." (or "I couldn't read the Apify export." with nothing saved yet). It never guesses or says $0 for a month the export doesn't have. The amount is spoken only: it never goes to Claude, memory or the face.
#### Payhip

Payhip has no API for sales, so ARVEX reads the CSV export you download from the Payhip dashboard and save as `data\shop\imports\payhip-<anything>.csv` (steps: [earning/payhip-plan.md](earning/payhip-plan.md)). No network call, no token. Only the sale id, date, price, product and currency are read; buyer names, emails and addresses are never saved or logged. Refunds and non-US-dollar rows are skipped. Delete old exports yourself.

| Say | What happens |
| --- | --- |
| "import my Payhip sales", "import the Payhip export", "check Payhip", "update Payhip", "sync my Payhip sales" | Reads the newest export: "Added three Payhip sales." (plus "I skipped two rows I couldn't use." when some rows were refunds or unreadable), "Nothing new in the Payhip export." when it's all there already, "I don't see a Payhip export. Put the CSV in data, shop, imports." or "I couldn't read that Payhip export. Download it again from Payhip and try once more." |
| "Payhip sales today?", "any Payhip sales today", "how many Payhip sales today", "any sales on Payhip today" | Payhip only: "Two Payhip sales today, $9.50 after fees, going by your last export." |
| "how are Payhip sales?", "how's Payhip doing?" | This month on Payhip only, going by your last export |

Questions about Payhip itself ("what is Payhip?", "what fees does Payhip charge?") go to the brain as before.

