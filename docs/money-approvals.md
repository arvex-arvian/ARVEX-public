# Money approvals

Dilshan pays only for his Claude and Gemini subscriptions (#2303). Anything else that costs money (an upgrade,
a paid plan, pay-as-you-go use, an auto-renewing trial, a card or payment step, a paid API or a paid tool)
needs his explicit yes first.

When he says yes, the PR that adds the paid item adds one row here, in the same PR. `scripts/money_guard.py`
passes a flagged line only when a row added by the same PR names it in **Item** (for example `Stripe` for a
line that adds the Stripe SDK), and the row has an **Amount** and a **When he said yes** with a number in
each. Quote his words on the ticket as `Dilshan: "..."`.

| Item | Amount | When he said yes | Ticket |
| --- | --- | --- | --- |
