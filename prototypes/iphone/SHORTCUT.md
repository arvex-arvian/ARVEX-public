# Shortcut recipe: call ARVEX, then act on the phone

Build this once in the Shortcuts app on the iPhone. The Tailscale app must be on. Use the address from [README.md](README.md); below it is written `https://PC.ts.net`. The Shortcut only shows that each action can run. It does not send anything real unless you fill the fields in.

1. New Shortcut, name it **ARVEX spike**.
2. **Get Contents of URL**: URL `https://PC.ts.net/api/ping`, Method GET.
3. **Get Dictionary Value**: Get *Value* for key `say` in *Contents of URL*.
4. **Show Result** (or **Speak Text**) with that value. If you see `hello`, the Shortcut can call the HTTP API.
5. Add these actions one at a time, run the Shortcut after each, and write down in FINDINGS.md whether it ran alone or asked for a tap:
   - **Send Message**: your own number, text `ARVEX test`. Note whether it sends or waits for you to press Send.
   - **Add New Reminder**: title `ARVEX test`, no date.
   - **Create Alarm**: a time 10 minutes ahead. Delete the alarm afterwards.
   - **Call**: a number you own (a second phone, or your own). Note whether the call starts or asks first.
   - **Open App**: pick any app, for example Notes.
6. Turn off **Ask Before Running** only for the ones you want to try unattended, and note which actions ignore that setting.
7. Say "Hey Siri, ARVEX spike" to check it also starts by voice.
8. Delete the test reminder, alarm and message when you are done.
