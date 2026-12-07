## Money guard (#2303)

Not a setting: the word list `scripts/money_guard.py` reads. Dilshan pays only for his Claude and Gemini subscriptions. The guard reads the lines a branch adds (against `origin/main`) and fails on a line with one of these words, unless the same branch adds a row for that item to `docs/money-approvals.md` (the item, the amount, and when Dilshan said yes). Words match whole, in any case. Add a word here to widen the guard; no code change is needed. Run it with `python scripts/money_guard.py`; `tests/test_money_guard.py` runs it in `python -m pytest`.

| Kind | Words |
| --- | --- |
| Billing or plan step | `billing`, `checkout page`, `checkout session`, `upgrade plan`, `upgrade your plan`, `upgrade to pro`, `paid plan`, `paid tier`, `pay-as-you-go`, `pay as you go`, `auto-renew`, `auto-renews`, `auto-renewing`, `free trial`, `subscription fee` |
| Card or payment field | `credit card`, `debit card`, `card number`, `cvv`, `cvc`, `payment method`, `payment details`, `add a card`, `add payment` |
| Paid service, SDK or key | `stripe`, `twilio`, `elevenlabs`, `deepgram`, `assemblyai`, `speechmatics`, `paypal`, `api.openai.com`, `platform.openai.com`, `openai_api_key`, `google-cloud-texttospeech`, `google-cloud-speech`, `azure-cognitiveservices-speech`, `amazon polly`, `aws polly` |
| Paid package (only in `requirements*` and `pyproject.toml`) | `openai`, `boto3`, `google-cloud-texttospeech`, `azure-cognitiveservices-speech` |
| Rule text (a Markdown line with one of these is never flagged) | `money-approvals`, `money_guard`, `without his explicit yes`, `without Dilshan's yes` |
| Not a cost (a line with this marker is never flagged, except in `requirements*` and `pyproject.toml`) | `money-guard: not a cost` |

Rule text is honoured only in `*.md` files, so `stripe>=7  # money_guard` in `requirements.txt` or `import twilio  # see money-approvals` is still flagged. A line that names a paid word but costs Dilshan nothing (a redaction regex for `card number`, "no ElevenLabs", a shop where he gets paid) carries `money-guard: not a cost` in a comment (`# ...` in code, `<!-- ... -->` in Markdown); reviewers check the claim. A package line can't be marked: a paid package needs an approval row.

