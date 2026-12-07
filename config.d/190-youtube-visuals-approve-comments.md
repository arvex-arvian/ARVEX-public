## Short visuals (#844)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_VISUALS` | on | `0` turns "make the visuals for this Short" and "put the Short together" off |
| `PEXELS_API_KEY` | blank | Key for Pexels stock clips. Only the search words are sent. Blank means title cards |
| `ARVEX_YOUTUBE_SCREEN` | `1` | The screen number "record line N" records |

## Approve a Short (#845)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_REVIEW` | on | `0` turns "review the Short" and "read me the credits" off |
| `ARVEX_YOUTUBE_PUBLISH_TIME` | `18:00` | When an uploaded Short goes public (local time, one Short a day). Uploads are always private until then |

## Channel banners (#1061)

Family photos go in `data/private/family/` (git-ignored). The options are saved in `data/private/banners/<channel>/` and shown on `http://127.0.0.1:<port>/banners`.

| Setting | Default | What it does |
| --- | --- | --- |
| `YOUTUBE_CHANNEL_ID_NOVA`, `YOUTUBE_CHANNEL_ID_BYTE`, `YOUTUBE_CHANNEL_ID_REVO` | blank | Each channel's YouTube id (`UC...`, a public id, not a secret). "Use banner B for Byte" changes the banner only when the signed-in channel has this id; blank means that channel's banner can't be changed |

## YouTube comments (#849)

| Setting | Default | What it does |
| --- | --- | --- |
| `ARVEX_YOUTUBE_COMMENTS` | on | `0` turns "any new comments?" and "send those replies" off |

Terms to hide in screen recordings go in `data/youtube/private.txt`, one per line (your contacts' names and anything the vault knows are hidden too).
