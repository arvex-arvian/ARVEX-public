## Added
- **"Build your training set" by voice.** ARVEX rebuilds its persona training set from the daily log on this PC and says how many chats it kept and left out; "how many chats could you use for training?" only counts. It never reads a chat aloud, never calls Claude, and never replaces a good set with an empty one (the `python -m arvex.training_set` command now keeps that rule too).
