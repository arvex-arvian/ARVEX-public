"""The autopilot skill's files, timings and said lines, and the phrases it hears (moved out of autopilot.py, #1745)."""

from __future__ import annotations

import re
from pathlib import Path

CHECK_SECONDS = 30.0
STATE_FILE = Path("autopilot") / "state.json"  # under the data folder; git-ignored
OKS_FILE = Path("autopilot") / "oks.json"
PLANS_DIR = Path("autopilot") / "plans"
FOLLOW_UP_SECONDS = 300.0
# What a yes really does today: sending, publishing and uploading by ARVEX aren't built yet (#976).
SAID_AT_THE_PC = "Do that at the PC, please."
SAID_NOT_STARTED = "That didn't start, so it stays on the list."
APPROVED_LINES = {
    "send": "Approved. Sending isn't built yet, so the drafts are waiting in your mail drafts.",
    "publish": "Approved. Publishing isn't built yet, so it's ready for you to publish.",
    "upload": "Approved. Uploading isn't built yet, so it's ready for you to upload.",
}  # "yes, send it" counts only this long after ARVEX read the item out
SAID_PLATFORM_APPROVED = "Approved. They're in your mail drafts. Paste each one on its site."

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|now)\b")
_ON = re.compile(r"(?:start|turn on|switch on|put on|enable|resume) autopilot"
                 r"|(?:turn|switch|put) autopilot on|autopilot on")
_OFF = re.compile(r"(?:stop|turn off|switch off|disable|pause|cancel) autopilot"
                  r"|(?:turn|switch) autopilot off|autopilot off")
_IS_ON = re.compile(r"is autopilot (?:on|off|running)|autopilot status")
_DOING = re.compile(r"(?:whats|what is) autopilot (?:doing|up to|working on)|(?:whats|what is) (?:next )?on autopilot")
_DAY = re.compile(r"(?:what did|what has|whats) autopilot (?:do|done|did) (?:today|so far today)"
                  r"|autopilot (?:day )?summary|autopilot today|(?:today s|todays) autopilot summary")
# "now" is filler
_RUN = re.compile(r"(?:run|do) (?:the |an |a )?(?:(gig|email|mail|sales|apify|shop|platform) check|(niche) scan)")
_NICHE = re.compile(r"what did (?:the |todays |the latest )?niche scan (?:find|say)"
                    r"|(?:whats|what is) in (?:the |todays |the latest )?niche scan")
_SHORT = re.compile(r"(?:make|do) (?:a|the|one) (?:youtube )?short")
_OKS = re.compile(r"(?:whats|what is|is anything|anything|is there anything) waiting for (?:my )?(?:ok|okay)"
                  r"|what needs my (?:ok|okay)")
_YES = re.compile(r"yes (publish|send|upload|do) it")  # the verb must match the item read out
# "now" is filler: "not now" is "not", "not right now" is "not right"
_LATER = re.compile(r"(?:no )?(?:not(?: right)?|not yet|later|ask me later|maybe later)")
# A yes that is too loose to approve (G#693): ARVEX says the exact words instead of quietly ignoring it.
_LOOSE = re.compile(r"(?:yes|yeah|yep|ok|okay|sure)(?: (?:go ahead|do it|(?:publish|send|upload) it))?|go ahead|do it")
_DROP = re.compile(r"(?:no )?drop (?:it|that)")
# "What's today's plan?" on its own is a calendar question, so the autopilot's plan needs its name or "jobs" (G#414).
_PLAN = re.compile(r"(?:whats|what is) todays autopilot plan"
                   r"|(?:whats|what is) (?:the )?autopilots? plan(?: (?:for )?today)?"
                   r"|todays autopilot plan|autopilot plan(?: (?:for )?today)?"
                   r"|(?:which|what) (?:autopilot )?jobs (?:run|are running|will run) today")
_SKIP = re.compile(r"skip (?:the |todays )?"
                   r"(short|youtube short|niche scan|gig check|email check|mail check|sales check|apify check|"
                   r"shop check|platform check)"
                   r" today")
_MORE = re.compile(r"(?:make|do) (two|three|2|3) (?:youtube )?shorts today")
_SKIP_KEYS = {"short": "short", "youtube short": "short", "niche scan": "niche_scan", "gig check": "gig_check",
              "email check": "email_check", "mail check": "email_check", "sales check": "sales_check",
              "shop check": "shop_check", "platform check": "platform_check", "apify check": "apify_check"}
_COUNTS = {"two": 2, "three": 3, "2": 2, "3": 3}
_CHECKS = {"gig": "gig_check", "email": "email_check", "mail": "email_check", "sales": "sales_check",
           "shop": "shop_check", "niche": "niche_scan", "platform": "platform_check", "apify": "apify_check"}
# The round-3 platforms (#1090). The plural "platforms" with "check" runs the job; one name only reads today's counts.
_NAME = r"(free ?lancer(?: dot com| com)?|legiit|legit|pay ?hip|tee ?public|t public|red ?bubble)"
_MINE = r"(?:my |the )?(?:new )?platforms"
_NEWS_ON = r"(?:any news|anything new|whats new|what is new|any messages or sales|any sales or messages) on "
_PLATFORMS_NEWS = re.compile(_NEWS_ON + _MINE + r"|how are " + _MINE + r"(?: doing)?")
_PLATFORM_NEWS = re.compile(r"check " + _NAME
                            + r"|(?:" + _NEWS_ON + r"|anything on |any (?:sales|messages) on )" + _NAME)
_PLATFORMS_RUN = re.compile(r"check " + _MINE)
_PLATFORM_OFF = re.compile(r"(?:stop checking|dont check|do not check) " + _NAME)
_PLATFORM_ON = re.compile(r"start checking " + _NAME + r"(?: again)?|check " + _NAME + r" again")
_PLATFORMS_OFF = re.compile(r"stop checking " + _MINE)
