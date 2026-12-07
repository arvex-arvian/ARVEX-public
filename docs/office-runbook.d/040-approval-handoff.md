## Approval handoff (#1484)

On 9 Nov Dilshan's yes to the new Engine video reached the coordinator but not the video thread, which waited all day. The rule:

**When the coordinator gets a yes (or any answer), in the same turn it:**
1. sends Dilshan's words to the thread that owns the work;
2. comments on the ticket with a line `Dilshan: "<his words>"`;
3. removes `waiting-on-dilshan` from the ticket.

**Hourly watch.** `scripts/hq_data.py` writes `answered_waiting` in `hq-extra.json`: open tickets still labelled `waiting-on-dilshan` whose newest comment is Dilshan's own (his login is `OFFICE_OWNER`) or an office comment with a `Dilshan: "…"` line (the coordinator quoting him). A newer office comment (a new question) takes the ticket off the list. Today this only shows on HQ INBOX under **ANSWERED – NOT PASSED ON**, not as waiting on Dilshan; nothing yet tells the coordinator or the owning thread, so work steps 1 to 3 above when you see one. The script only reads Gitea: removing the label stays a person's (or the coordinator's) step. Its owner and its answers for Gitea down, 10x load and who notices are in the `hq_data.py` row of "Office processes" below.

