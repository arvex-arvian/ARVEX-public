# Configuration

ARVEX reads settings from environment variables, and from `.env` in the repo folder (copy `.env.example`). A non-empty variable set in the real environment wins over `.env` (an empty one is filled from `.env`). An invalid value, such as text where a number is expected, stops ARVEX at start-up with a message naming the setting. Restart ARVEX after changing a setting.

## Settings

| Setting | Default | What it does |
| --- | --- | --- |
