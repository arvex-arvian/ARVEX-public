## Google sign-in (YouTube)

| Setting | Meaning |
| --- | --- |
| `GOOGLE_CLIENT_ID` | The id of your Desktop OAuth client ([docs/YOUTUBE_SETUP.md](YOUTUBE_SETUP.md)). Without it, "connect YouTube" says the setup step is missing |
| `GOOGLE_CLIENT_SECRET` | The matching secret. Google calls it a secret, but for a desktop app it is not truly one; keep it in `.env` anyway |

The sign-in itself (a refresh token) is kept in Windows Credential Manager as `ARVEX/oauth/youtube`, never in `.env` or a file.
## YouTube Shorts ideas

| Setting | Meaning |
| --- | --- |
| `ARVEX_YT_IDEAS` | `0` turns the "give me Short ideas" commands off. On by default. |
| `ARVEX_YT_IDEAS_STATS` | `0` stops the ideas using this week's best and worst Shorts (their titles only go to Claude). On by default. |
| `ARVEX_YT_NICHE` | The niche the ideas are for. Default `AI assistant tips`. |
| `ARVEX_YT_FEEDS` | RSS or Atom feed addresses, separated by commas, `https://` only, at most 5. Empty by default, so ARVEX makes no network request for this. Each feed has a 4 second limit and a 512 KB cap. |

Ideas are kept in `data/youtube/ideas.json` (plain JSON, git-ignored). Delete it to start over.

