
**Your own words:** put names and words you use in `data\vocabulary.txt`, one per line, so speech to text expects them (ARVEX, Arvian, Dilshan, Melbourne and Hisense are built in). For words it keeps mishearing, add lines like `acex => ARVEX` to `data\fixups.txt`. You can also teach these by voice (see `docs/VOICE_COMMANDS.md`), which takes effect at once; after editing a file by hand, restart ARVEX. Examples of both files are in `docs/examples/` (the `data\` folder itself is git-ignored). The newest words are listed to Whisper first, within a 400-character limit.

## Turn the wake word off and on by voice

Say "go quiet" or "stop listening for your name" and ARVEX stops answering to its name until you press the hotkey and say "listen for your name again" (or "start listening for your name"). This lasts until ARVEX restarts; after that the wake word follows `ARVEX_WAKE_ENABLED`. The hotkey, click and typed messages always work. If `ARVEX_WAKE_ENABLED` is `false` (or you started with `--no-wake`), ARVEX can't turn the wake word on by voice.

