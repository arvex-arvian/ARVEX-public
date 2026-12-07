
**Any other wording works too.** The phrases above are the fast path: ARVEX acts at once without asking
Claude. Anything worded differently ("make the other screens go away", "talk in a lower voice", "be
quiet for a bit, go rest", "stop interrupting me", "can you look different?") goes to Claude, which
picks one of ARVEX's control tools: `set_face`, `set_voice`, `set_screens`, `console`, `sleep`,
`interruptions`, `opening_music` and `memory_page` (`arvex/tools/controls.py`). They run the same
code as the phrases above, change only ARVEX itself, and need no confirmation. ARVEX never says it
can't do these; if it can't tell which one you mean, it asks.

Press **V** on the face to cycle faces too. See [CONFIGURATION.md](CONFIGURATION.md) for the settings.

