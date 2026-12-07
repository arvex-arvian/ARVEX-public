"""Everything ARVEX says aloud about meeting-note capture, in one place. Fixed lines: they never go to Claude."""

from __future__ import annotations

NOTICES = {
    "loopback_missing": "I can't hear the computer's sound, so I'll take notes from your microphone only.",
    "mic_missing": "I can't reach your microphone, so I'll take notes from the computer's sound only.",
    "loopback_lost": "I lost the computer's sound, so I'm carrying on with your microphone.",
    "mic_lost": "I lost your microphone, so I'm carrying on with the computer's sound.",
}
NOTHING_TO_HEAR = ("I can't hear anything to take notes from. "
                   "Check your microphone and sound output, then ask me again.")

SOURCE_REPLIES = {
    "mic": "Right. Next meeting, I'll listen to your microphone only.",
    "pc": "Right. Next meeting, I'll listen to the computer's sound only.",
    "both": "Right. Next meeting, I'll listen to you and the computer's sound.",
}
SOURCE_BUSY = "I can't change that while a meeting is running. It will apply to the next one."

# Meeting summary (#357). Fixed lines: they never go to Claude.
LOCAL_ON = "Local only is on. Meeting summaries stay on this computer, and they'll be rough."
LOCAL_ON_MEETING = "Local only is on. This meeting's summary stays on this computer."
LOCAL_OFF = "Local only is off. Meeting transcripts go to Claude for the summary again."
LOCAL_OFF_MEETING = "Local only is off. This meeting's transcript will go to Claude for the summary."
LOCAL_ALREADY_ON = "Local only is already on."
LOCAL_ALREADY_OFF = "Local only is already off."
NOTHING_TO_SUMMARISE = "There's nothing to summarise. I hardly heard a word."
NO_RECAP = "I haven't summarised a meeting since I started."
ROUGH_LOCAL = "This one stayed on the computer, so it's a rough list."
ROUGH_FAILED = "I couldn't write a proper summary just now, so here's a rough one."
NOTHING_DECIDED = "Nothing was decided and nobody took anything on."

# Saved meeting notes (#358). Fixed lines: they never go to Claude.
SAVE_FAILED = "I couldn't save these notes, I'm afraid. I'll keep the summary until I restart."
NO_NOTES_YET = "I haven't saved any meeting notes yet."
NO_NOTES_DAY = "No notes from {day}."  # "No notes from Tuesday." / "from yesterday."
NO_NOTES_NAME = "I have no {name} notes."  # "I have no standup notes."
NOTHING_TAKEN_ON = "You didn't take anything on {day}."  # day: "today", "yesterday", "on Tuesday"
ROUGH_NO_COMMITMENTS = ("That meeting stayed on this computer, so I only have a rough list. "
                        "Say open the last meeting notes to see it.")
COMMITMENTS = "{Day} you said you'd {items}."  # up to 3 items, "a, b and c"
COMMITMENTS_MORE = " And {n} more in the notes."
READ_HEADER = "Your {name} notes from {day}."  # then the spoken summary
MORE_THAT_DAY = "There's another meeting from that day."  # only when several matched a day
OPENING = "Opening your {name} notes."  # name = topic, or "meeting" if none
OPEN_FAILED = "I couldn't open the notes file, I'm afraid."

# Deleting meeting notes (#360). Fixed lines: they never go to Claude.
CONFIRM_DELETE_ONE = "Delete your {name} notes from {day}"  # the confirmer adds the "yes, do it" part
CONFIRM_DELETE_ALL = "Delete all {n} meeting notes"
CONFIRM_DELETE_OLD = "Delete {n} meeting notes older than {days} days"
DELETED_ONE = "Done. Your {name} notes are gone."
DELETED_ALL = "Done. All {n} meeting notes are gone."
DELETED_OLD = "Done. {n} old meeting notes are gone."
NO_OLD_NOTES = "No meeting notes are older than {days} days."
KEPT = "Kept them."
DELETE_FAILED = "I couldn't delete those notes. Is the file open somewhere? Close it and ask me again."
