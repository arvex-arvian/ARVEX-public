"""The PeoplePerHour offer skill's phrases and spoken lines (#1077). Day numbers, short names, prices and
delivery days only: ARVEX never reads an offer's text, a page's contents or account details aloud."""

from __future__ import annotations

import re

from ..browser.fields import say_labels
from ..freelance.pph_offers import Offer

SITE = "People Per Hour"

# How speech to text writes the site: PeoplePerHour, People Per Hour, PPH or P P H.
_PPH = r"(?:people ?per ?hour|pph|p p h)"
_WHICH = r"(?:today s |the |my |the next |today s next )?"
_POST = re.compile(rf"(?:post|fill in|fill out|fill|do) {_WHICH}{_PPH} offer(?: for today| today)?")
_NEXT = re.compile(rf"(?:which|what) {_PPH} offer (?:is |s )?(?:next|up next)"
                   rf"|(?:what s|whats|what is) (?:the )?next {_PPH} offer"
                   rf"|(?:which|what) offer (?:is |s )?next on {_PPH}")
_MARK = re.compile(rf"mark (?:the |today s |my )?{_PPH} offer (?:as )?(?:published|live|done)"
                   rf"|i (?:ve |have )?published (?:the |today s |my )?{_PPH} offer")
_PUBLISH = re.compile(rf"(?:publish|submit) (?:the |today s |my )?{_PPH} offer"
                      rf"|press (?:publish|submit)(?: on| for)? (?:the )?{_PPH}(?: offer)?")
_READ = re.compile(rf"read (?:me |out )?(?:the |today s |my )?{_PPH} offer|read (?:me |out )?today s offer")
PHRASES = (("post", _POST), ("next", _NEXT), ("mark", _MARK), ("publish", _PUBLISH), ("read", _READ))

STARTED = "Filling in Day {day}, the {short} offer, on People Per Hour. I'll say when it's ready."
ALREADY_TODAY = ("I've already filled in an offer today, so the next one waits until tomorrow. Once you've "
                 "published it, say mark the People Per Hour offer as published.")
ALL_DONE = "All 7 People Per Hour offers are done. There's nothing left to post."
NEXT = "Next is Day {day}, the {short} offer, at {price} dollars with {days} days' delivery."
MARKED = "Marked Day {day} as published. Tomorrow's is Day {next}, the {short} offer."
MARKED_LAST = "Marked Day {day} as published. That's all {n} done."
NEVER_FILLED = ("I haven't filled in Day {day} yet, so there's nothing to mark. "
                "Say post today's People Per Hour offer first.")
ALREADY_MARKED = ("I've already marked the last one I filled in, and I haven't filled in Day {day} yet. "
                  "Say post today's People Per Hour offer first.")
PUBLISH_YOURS = "Publishing is yours to press. Once you have, say mark the People Per Hour offer as published."
NOT_READ = "It's in the offers file. I'll type it in for you rather than read it out."
NOT_LISTED = ("People Per Hour isn't on my browser list yet. Add it in my settings on the PC, then sign in there "
              "in my Chrome window.")
NOT_SIGNED_IN = "You're not signed in to People Per Hour in my Chrome window. Sign in there, then ask me again."
NO_FORM = "I can't see the new offer form. Open it on People Per Hour in my Chrome window, then ask me again."
NO_BROWSER = "My browser isn't running, so I can't fill in the offer."
NO_FILE = "I can't read the offers file, so I've left it."
SAVE_FAILED = "I couldn't save that, so the People Per Hour progress stays as it was."

DONE = "Day {day} is filled in on People Per Hour."
PARTLY = "Day {day} is partly filled in on People Per Hour."
NOT_FOUND = " I couldn't find {labels}."
SKIPPED = " I left {labels} for you to type."
STOPPED_BEFORE = " I stopped before {button}, which is yours to press."
CAPTCHA = " There's a check to prove you're human. That one's yours."
MOVED = " The page moved on by itself, so please check it before anything else."
COVER = " Attach the {short} cover from the covers folder, then check it and press Publish."

# The offer's parts, in the order they are filled, with the words ARVEX says for each.
SPOKEN = {"title": "the title", "description": "the description", "deliverables": "the deliverables",
          "price": "the price", "delivery": "the delivery time"}


def finish_line(offer: Offer, not_found: list[str], skipped: list[str], before: str = "",
                captcha: bool = False, moved: bool = False) -> str:
    """The one spoken line when a fill ends: which parts were left, never the values."""
    whole = not not_found and not skipped and not before
    line = (DONE if whole else PARTLY).format(day=offer.day)
    if not_found:
        line += NOT_FOUND.format(labels=say_labels([SPOKEN[k] for k in not_found]))
    if skipped:
        line += SKIPPED.format(labels=say_labels([SPOKEN[k] for k in skipped]))
    if before:
        line += STOPPED_BEFORE.format(button=before)
    if captcha:
        line += CAPTCHA
    if moved:
        line += MOVED
    return line + COVER.format(short=offer.short)
