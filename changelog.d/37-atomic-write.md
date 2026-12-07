## Fixed
- **Training set builds are all-or-nothing for "forget a day".** Each training file is now written to a temp file and swapped in, with the list of days kept a superset of every chat on disk, so a crash or failed write mid-build can't leave chats that "forget yesterday" would miss. Leftover temp files are cleared by the next build and by forgetting.
