# Air Drums samples (#1278)

Put licence-free drum samples here, with a `manifest.json` that maps each drum to its file:

```json
{"kick": "kick.wav", "snare": "snare.wav", "hat-closed": "hat-closed.wav", "hat-open": "hat-open.wav",
 "crash": "crash.wav", "ride": "ride.wav", "tom": "tom.wav"}
```

`sound.js` loads them when the page opens; any drum without a sample (or all of them, with no manifest) uses the
synthesised sound, so the kit always plays. Keep each file short (under 2 s, 44.1 kHz mono WAV or OGG): they are
decoded before the first hit, so a big file only slows the page start, never a hit.

**Only samples you may share and sell with ARVEX's videos.** Use CC0 (public domain) packs, and fill in the table
for every file before committing it. None are in the repo yet: picking them is a listening job, and each pack's
licence page must be read first. CC0 places to look:

- Freesound, filtered to "Creative Commons 0" (freesound.org; free account to download)
- 99Sounds drum packs marked royalty-free (99sounds.org; read each pack's licence, some ask for credit)
- The "Sonic Pi" sample set (CC0, github.com/sonic-pi-net/sonic-pi, `etc/samples`)

| File | Drum | Source (link) | Licence | Credit needed |
| --- | --- | --- | --- | --- |
| (none yet) | | | | |
