
### Family voices

Enrol a family member from a WAV recording of them: `python -m arvex --enroll-voice amma.wav --profile amma` (`--delete-voice --profile amma` removes it). ARVEX then knows who is speaking, and each person has a level:

| Level | Who | What ARVEX does for them |
| --- | --- | --- |
| owner | you (`dilshan`), always | Everything, with the usual confirmations |
| family | anyone you name ("make amma family") | The simple helper with nothing personal, plus: change the volume, play or pause, open a well-known site |
| guest | everyone else, and anyone new | The guest helper above: chat, time, weather, timers, a coin |

Family and guests never get your notes, mail, memory, earning, office, passwords or messages, and never an action that needs a yes. To change what a level may do, edit the tool lists in `arvex/voiceroles.py`.

| Say | What happens |
| --- | --- |
| "who's enrolled?", "whose voices do you know?" | "I know three voices: Dilshan, the owner; Amma, family; Thambi, a guest." |
| "make amma family", "make thambi a guest" | Changes their level. Needs your voice. "Done. Amma is family now." |
| "forget thambi's voice" | Deletes their voiceprint and level. Needs your voice |
