"""The Shorts skill's limits and spoken lines, moved out of `shorts.py` (#1745); `shorts.py` imports them back."""

from __future__ import annotations

import re
from datetime import timedelta

WORDS_MIN = 75
WORDS_MAX = 125
HOOK_MAX = 8
SHORTER_AFTER_WINDOW = timedelta(minutes=10)  # "make it shorter" alone only counts this soon after a script
CALL_TIMEOUT = 25.0  # seconds for one Claude call; SKILL_TIMEOUT (30 s) covers each spoken piece
MAX_TOKENS = 1500
MAX_TOPIC_WORDS = 12
FOLDER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+$")
DIALOGUE_ASK_FOR = timedelta(minutes=2)  # "Byte or Revo, sir?" waits this long for the answer
STYLE_PENDING_FOR = timedelta(minutes=30)  # "use template T3" counts for the next Short within this time
DEFAULT_ASK_FOR = timedelta(seconds=30)  # a yes to "make T5 Byte's default?" later than this changes nothing
STYLES_LISTED = 5
PUSH_BUDGET = "shorts"  # notify/notifier.py BUDGET_PER_HOUR: ntfy first, 6 an hour

SAID_ACK = "On it, sir."
SAID_ONE_MORE = "One more pass."
SAID_DONE = "Done, sir. A Short on {topic}, {words} words, about {seconds} seconds."
SAID_SHORTER = "Tightened to {words} words, about {seconds} seconds. The old version is kept."
SAID_FLAG_ONE = "One fact needs a source."
SAID_FLAG_MANY = "{count} facts need a source."
SAID_NO_FLAGS = "Every fact has a source, but check the links before you post."
SAID_OUT_OF_RANGE = "It runs {words} words, outside the limit, so I've noted that in the file."
SAID_HOOK_LONG = "The opening line runs long, noted in the file."
SAID_ALREADY_SHORT = "That one's already {words} words, sir, near the minimum. I've left it as it is."
SAID_NOT_SHORTER = "I couldn't make it any shorter, sir. It stays at {words} words."
SAID_NO_SCRIPT = "I haven't written a Short yet, sir. Say write a Short about, then a topic."
SAID_READ_INTRO = "Here it is."
SAID_READ_QUESTION = "Question for the comments: {question}"
SAID_DRAFT_FAILED = "I couldn't get a usable draft, sir. Nothing saved. Try again in a moment."
SAID_UNREACHABLE = "I can't reach my writing service just now, sir. Nothing saved."
SAID_SAVE_FAILED = "I wrote it but couldn't save it, sir."
SAID_VOICED = "Voiceover done, sir. {seconds} seconds, saved next to the script."
SAID_VOICE_FAILED = "I couldn't make the voiceover, sir: {reason}. Nothing changed."
SAID_VOICED_TAKE = "Voiceover done, sir. {seconds} seconds, in one take."
SAID_VOICED_OWN_FALLBACK = ("Voiceover done, sir, {seconds} seconds. The one-take Edge voice didn't come through, "
                            "so I used my own.")
SAID_VOICED_LINES_FALLBACK = ("Voiceover done, sir, {seconds} seconds. The one-take Edge voice didn't come through, "
                              "so I read it line by line.")
SAID_UNKNOWN_CHANNEL = "I run Nova, Byte and Revo. For any other Short, say write a Short about, then the topic."
SAID_CHANNEL_ACK = "On it, sir. Filing it under {name}."
SAID_CHANNEL_DONE = "Done, sir. A {name} Short on {topic}, {words} words, about {seconds} seconds."
SAID_NO_CHARACTER = ("I don't have {name}'s character pictures yet, sir. "
                     "They go in the private characters folder, under {name}.")
SAID_STYLES = "{count} styles, sir: {items}. Say use template, then the number."
SAID_STYLES_ONE = "One style, sir: {items}. Say use template, then the number."
SAID_NO_STYLES = "I have no Short styles to hand, sir, so Shorts use the usual layout."
SAID_STYLE_SET = "{id}, {name}, for the next Short. Say write a Short about, then a topic."
SAID_STYLE_UNKNOWN = "I don't have {heard}, sir. I have {ids}."
SAID_STYLE_WHICH = "Which one, sir? {ids}."
SAID_STYLE_CLEARED = "Back to the usual style for the next Short."
SAID_DONE_STYLED = "Done, sir. A {id} Short on {topic}, {words} words, about {seconds} seconds."
SAID_DEFAULT_ASK = "Make {id}, {name}, {channel}'s default? Yes or no."
SAID_DEFAULT_SET = "Done, sir. {channel} uses {id}, {name}, from now on."
SAID_DEFAULT_SAME = "{channel} already uses {id}, {name}."
SAID_DEFAULT_KEPT = "Okay, {channel}'s template stays as it was."
SAID_DEFAULT_FAILED = "I couldn't save that, sir, so {channel}'s template stays as it was."
SAID_TEMPLATE_OF = "{channel} uses {id}, {name}."
SAID_HAS_STORYBOARD = "That one has a storyboard, sir. Change a shot instead."
SAID_DIALOGUE_ACK = "On it, sir. {name} and a {opponent}, on {topic}."
SAID_DIALOGUE_WHICH = "Byte or Revo, sir?"
SAID_DIALOGUE_NOT_NOVA = "Dialogues are Byte or Revo for now, sir."
SAID_DIALOGUE_DROPPED = "Dropped it, sir."
SAID_DIALOGUE_DONE = ("Done, sir. {name} and a {opponent} on {topic}, {lines} lines, about {seconds} seconds. "
                      "Pick A, B or C.")
SAID_VOICED_DIALOGUE = "Voiceover done, sir. {seconds} seconds, two voices, {name} and the {opponent}."
SAID_RANKING_FAILED = "I couldn't get a clean top five list, so I saved nothing."
SAID_RULES = "It still breaks the channel rules: {problems}. Noted in the file, and it won't pass review like this."
NOTE_NO_QUESTION = ("No question for the comments: none passed the checks after the fix pass, so none is saved and "
                    "the post check will flag it.")
