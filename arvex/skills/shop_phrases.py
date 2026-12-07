"""The shop skill's phrases, spoken replies and small helpers, moved out of `shop.py` (#1745)."""

from __future__ import annotations

import datetime as dt
import difflib
import logging
import re

from ..shop.ideas import SPOKEN, Idea

log = logging.getLogger("arvex.skills.shop")  # the old module's name, so log records keep it (#1745)

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")
_MAKE = re.compile(r"(?:make|build) (?:me )?(?:(?:the|a|an) )?(.+)")
_SAVINGS = re.compile(r"add (?:a |the )?savings (?:tab|sheet)")
_PRODUCT_WORD = re.compile(r"\b(?:planner|tracker|guide|pack|calendar|template)$")
_PAREN = re.compile(r"\s*\([^)]*\)")
_WRITE = re.compile(
    r"(?:write|make|draft|create|build) (?:me )?(?:(?:the|a|my) )?listing(?: text)?(?: for (?:the |my )?(.+))?")
_COVERS = r"(?:the |my )?(?:covers?|cover images?|listing images?|listing covers?)"
_SHOW = re.compile(rf"(?:show|open|display) (?:me )?{_COVERS}")
_TOGGLE = re.compile(rf"toggle {_COVERS}")
_HIDE = re.compile(rf"(?:hide|close) {_COVERS}|close (?:that|this)")
_READ = re.compile(r"read (?:me )?(?:the |my )?listing")
_SALES_TODAY = re.compile(r"(?:(?:have i had|did i make|did i get|how many) )?(?:any )?sales(?: so far)? today")
_BEST = re.compile(
    r"(?:what(?: s| is) )?(?:my |the |our )?(?:best selling|bestselling) (?:product|one)(?: this month)?")
_HOW = re.compile(r"how (?:are|is) (?:my |the )?(?:shop )?sales(?: going)?(?: this month)?|how s the shop")
_ON_SHOP = re.compile(r"how (?:are|is) (?:my |the )?(?:shop )?sales(?: going)?(?: this month)? on (leanpub|gumroad)"
                      r"|how (?:are|is) (?:my |the )?(leanpub|gumroad) sales(?: going)?(?: this month)?"
                      r"|how (?:is|s) the shop on (leanpub|gumroad)")
_PAYHIP = r"pay ?hip"  # speech to text often hears "pay hip"
_PAYHIP_IMPORT = re.compile(rf"(?:import|check|update|sync) (?:my |the )?{_PAYHIP}(?: sales| export| csv)?")
_PAYHIP_TODAY = re.compile(rf"(?:(?:have i had|did i make|did i get|how many) )?(?:any )?{_PAYHIP} sales(?: so far)? "
                           rf"today|(?:any|how many) sales (?:on|from) {_PAYHIP} today")
_PAYHIP_HOW = re.compile(rf"how (?:are|is) (?:my |the )?{_PAYHIP} sales(?: going)?(?: this month)?"
                         rf"|how (?:s|is) {_PAYHIP} doing")
_REPLIES = re.compile(r"(?:draft|write|prepare) (?:the |my )?(?:replies|reply|responses) (?:to|for) (?:my )?"
                      r"(?:buyers|customers)|draft (?:the |my )?(?:buyer|customer) (?:replies|responses)")
# The shop check's tally (#1077). "how s the shop" stays the Gumroad month: these need "shops" or "shop messages".
_TALLY = re.compile(r"how are (?:the |my )?(?:new )?shops doing|(?:what s|whats|what is) new on (?:the |my )?shops"
                    r"|any (?:new )?shop (?:sales or messages|sales and messages|messages)(?: today)?")
_SITE_MAIL = re.compile(r"read (?:me )?(?:the |my )?(?:apify|leanpub|gumroad|people per hour|peopleperhour|shop) "
                        r"(?:message|messages|mail|sale|sales)")
ONLY_COUNTS = "The details are in your mail; I only keep counts."
_NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
LISTING_MAX_TOKENS = 600
LISTING_CUTOFF = 0.6  # a spoken product name is matched loosely: there are only a few products
CUTOFF = 0.8  # close enough to the title; "wedding planner" must not become the budget planner
NEAR = 0.5  # close enough to a title to answer with the canned line; below it the question goes to Claude

CAN_MAKE = "I can make the budget planner or the AI assistant guide."
ALREADY = "Already on it."
PAUSED = "Tools are paused, so I can't start that."
BUSY = "I'm too busy with other jobs to start that."
NO_JOBS = "I can't run jobs right now."
NOT_MADE = "The budget planner isn't made yet. Say 'make the budget planner' first."
SAVINGS_FAILED = "I couldn't add the savings tab."
SAVINGS_WAIT = "The budget planner is still being made. Ask again in a moment."
NOTHING_TO_LIST = "There's nothing to list yet. Say 'make the budget planner' first."
UNKNOWN_PRODUCT = "I don't have a product called that."
SHOP_NOT_CONNECTED = "{shop} isn't connected yet. The setup guide shows how."
NOT_CONNECTED = SHOP_NOT_CONNECTED.format(shop="Gumroad")
LEANPUB_NOT_CONNECTED = SHOP_NOT_CONNECTED.format(shop="Leanpub")
SHOP_NO_DATA = "I can't reach {shop} and I have no saved sales yet."
NO_SALES_DATA = SHOP_NO_DATA.format(shop="Gumroad")
NO_SHOP_DATA = "I can't reach either shop and I have no saved sales yet."
ONE_SHOP_NO_DATA = "I can't reach {shop} and I have no saved {shop} sales yet."
NO_PAYHIP_EXPORT = "I don't see a Payhip export. Put the CSV in data, shop, imports."
BAD_PAYHIP_EXPORT = "I couldn't read that Payhip export. Download it again from Payhip and try once more."
PAYHIP_FAILED = "I couldn't import the Payhip sales."
NOTHING_NEW_PAYHIP = "Nothing new in the Payhip export."
NO_PAYHIP_YET = ("I have no Payhip sales yet. Drop the export in data, shop, imports and say "
                 "'import my Payhip sales'.")
LAST_EXPORT = ", going by your last export."
NONE_CONNECTED = "No shop is connected yet. The setup guide shows how."  # no token, no Payhip sales (#1084)
SALES_FAILED = "I couldn't check sales just now."
NO_MAIL = "Mail isn't connected yet."
CHECKING = "Checking buyer mail."
NO_GUMROAD_FOR_MAIL = "I can't reach Gumroad, so I can't tell which mail is from buyers."
MAIL_FAILED = "I couldn't read your mail just now."
DRAFTS_FAILED = "I couldn't draft the replies."
NO_BUYER_MAIL = "No new buyer mail."
PLAIN_TEMPLATE = " I used the plain template; say 'write the listing' again later for a better draft."


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _count(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


def _money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _when(then: dt.datetime, now: dt.datetime) -> str:
    """"9:40 this morning" for today, the weekday name for an older sync."""
    if then.date() == now.date():
        part = "morning" if then.hour < 12 else "afternoon" if then.hour < 18 else "evening"
        return f"{then.hour % 12 or 12}:{then.minute:02d} this {part}"
    return then.strftime("%A")


def _first_sentence(description: str) -> str:
    first = description.split("\n\n", 1)[0]
    return re.split(r"(?<=[.!?])\s", first, maxsplit=1)[0][:300]


def _score(query: str, idea: Idea) -> float:
    names = [_PAREN.sub("", idea.title).lower()]
    if idea.id in SPOKEN:
        names.append(SPOKEN[idea.id].lower())
    return max(difflib.SequenceMatcher(None, query, n).ratio() for n in names)
