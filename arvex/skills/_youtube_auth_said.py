"""What "connect YouTube" (`youtube_auth.py`) says, and the grant it keeps.

Split out of `youtube_auth.py` (#1753); `youtube_auth` re-exports these names. The leading underscore keeps skill
discovery from loading this module as a skill.
"""

from __future__ import annotations

from ..youtube.signin import ALL_SCOPES

PRODUCT = "youtube"
SCOPES = ALL_SCOPES  # read the numbers (#848), post comment replies (#849) and upload approved Shorts

SAID_NO_CLIENT = ("A step of the YouTube setup guide is missing: the Google client id and secret aren't in .env. "
                  "See docs/YOUTUBE_SETUP.md.")
SAID_NOT_CONNECTED = "YouTube isn't connected yet. Say 'connect YouTube' after the setup guide."
SAID_CONNECTED = "Yes, YouTube is connected."
SAID_RECONNECT = "YouTube needs you to sign in again. Say 'connect YouTube'."
SAID_OFFLINE = "You're signed in, but I can't reach Google right now."
SAID_REJECTED = "Google didn't accept the client id and secret in .env. Check them against the YouTube setup guide."
SAID_STORE = "I couldn't use Windows Credential Manager to keep the sign-in."
SAID_AT_THE_PC = "Do that at the PC, please."
SAID_OPENED = "I've opened Google's sign-in in your browser. Click Allow, and I'll tell you when it's done."
SAID_NO_BROWSER = "I couldn't open your browser. Open the link in the console, then click Allow."
SAID_RUNNING = "A YouTube sign-in is already waiting for you in the browser."
SAID_NOW_CONNECTED = "YouTube is connected."
SAID_NOT_FINISHED = "Sign-in didn't finish. Say 'connect YouTube' to try again."
SAID_NOTHING_TO_REMOVE = "YouTube isn't connected, so there's nothing to remove."
SAID_DISCONNECTED = "YouTube is disconnected."
SAID_DISCONNECTED_LOCAL = ("Disconnected here. Google didn't answer, so remove ARVEX from your Google account's "
                           "third-party access page to finish.")
