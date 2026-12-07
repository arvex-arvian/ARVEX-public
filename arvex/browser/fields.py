"""Pure rules for ARVEX's browser: which fields it never types into and which buttons need a yes.

Everything here works on plain data read from the page, so it is tested without a browser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# A button whose name holds one of these words (whole word, any case) sends, pays, deletes or signs up.
# Every click asks for a yes unless the button is plainly one of HARMLESS_BUTTONS. A risky button is asked
# about again when the button actually found isn't the one named, and gets a "check it went through" line.
RISKY_WORDS = ("submit", "send", "post", "publish", "share", "upload", "pay", "payment", "buy", "purchase", "order",
               "checkout", "check out", "subscribe", "donate", "tip", "transfer", "withdraw", "hire", "bid",
               "book", "reserve", "delete", "remove", "erase", "deactivate", "close account", "cancel subscription",
               "apply", "sign up", "signup", "register", "join", "sign in", "signin", "log in", "login",
               "continue with", "authorize", "authorise", "allow", "grant", "connect", "link account", "confirm",
               "accept", "agree", "approve", "verify", "invite")
_RISKY = re.compile(r"\b(?:" + "|".join(w.replace(" ", r"[\s-]*") for w in RISKY_WORDS) + r")\b", re.I)
# View-only buttons that change nothing anywhere: pressed without asking. Matched on the whole name.
HARMLESS_BUTTONS = ("show more", "show less", "see more", "see less", "read more", "load more", "more", "less",
                    "expand", "collapse", "close", "dismiss", "search", "next", "previous", "back", "next page",
                    "previous page", "refresh")

# Fields that are Dilshan's to type. "code" catches Postal code and Promo code too: refused in v1 on purpose.
_SENSITIVE_WORDS = re.compile(r"pass(?:word|wd|code)?\b|password|card|cvv|cvc|code|captcha|otp\b", re.I)
_SENSITIVE_AUTOCOMPLETE = re.compile(r"^(?:cc-.*|one-time-code|current-password|new-password)$", re.I)

# Frames from these hosts are CAPTCHAs: ARVEX never touches them.
CAPTCHA_HOSTS = ("google.com/recaptcha", "recaptcha.net", "hcaptcha.com", "challenges.cloudflare.com",
                 "arkoselabs.com", "funcaptcha.com")


@dataclass
class Field:
    """One form field as read from the page. `ref` is how the session finds the element again."""

    ref: str
    label: str = ""
    kind: str = "text"  # input type, or select / textarea
    autocomplete: str = ""
    name: str = ""
    id: str = ""
    placeholder: str = ""
    aria_label: str = ""
    options: list[str] = field(default_factory=list)  # a select's option labels

    @property
    def title(self) -> str:
        """The name ARVEX says for this field: its label, else the best hint the page gives."""
        for text in (self.label, self.aria_label, self.placeholder, self.name, self.id):
            text = " ".join(str(text or "").split())
            if text:
                return text[:60]
        return "a field with no name"

    @property
    def sensitive(self) -> str | None:
        return is_sensitive(self)


@dataclass
class Button:
    ref: str
    name: str


@dataclass
class FillReport:
    filled: list[str] = field(default_factory=list)  # labels, never values
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (label, reason)
    not_found: list[str] = field(default_factory=list)
    stopped: bool = False
    total: int = 0
    url_changed: bool = False
    captcha: bool = False  # the page has a check to prove you're human


def is_sensitive(f: Field) -> str | None:
    """Why ARVEX must not type into `f` ("password", "card", "code", "captcha"), or None if it may."""
    if f.kind.lower() == "password":
        return "password"
    auto = f.autocomplete.strip()
    if auto and any(_SENSITIVE_AUTOCOMPLETE.match(part) for part in auto.split()):
        return "card" if auto.lower().startswith("cc-") or " cc-" in auto.lower() else "code"
    for text in (f.label, f.name, f.id, f.placeholder, f.aria_label):
        found = _SENSITIVE_WORDS.search(str(text or ""))
        if found:
            word = found.group(0).lower()
            if word.startswith("pass"):
                return "password"
            if word in ("card", "cvv", "cvc"):
                return "card"
            if word == "captcha":
                return "captcha"
            return "code"
    return None


def is_risky_button(name: str) -> bool:
    """True when a button named `name` sends, posts, publishes, pays, orders, deletes, applies, signs in or up,
    grants access or confirms something."""
    return bool(_RISKY.search(" ".join(str(name or "").split())))


def is_harmless_button(name: str) -> bool:
    """True only for a view-only button ("Show more", "Next page"): the one kind pressed without a yes."""
    return _plain(name) in HARMLESS_BUTTONS and not is_risky_button(name)


def is_captcha_frame(src: str) -> bool:
    s = str(src or "").lower()
    return any(host in s for host in CAPTCHA_HOSTS)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def find_by_label(fields: list[Field], label: str) -> Field | None:
    """The field Claude meant by `label`: an exact match first, then one that contains it, then the reverse.

    Several fields containing the words is ambiguous only when none matches exactly; the first one wins,
    in page order, which is what a person reading the form top to bottom would pick.
    """
    want = _plain(label)
    if not want:
        return None
    names = [(f, [_plain(t) for t in (f.label, f.aria_label, f.placeholder, f.name, f.id) if t]) for f in fields]
    for f, texts in names:
        if want in texts:
            return f
    for f, texts in names:
        if any(want in t for t in texts):
            return f
    for f, texts in names:
        if any(t and t in want for t in texts):
            return f
    return None


def find_button(buttons: list[Button], name: str) -> Button | None:
    """The button Claude meant by `name`, matched the same way as a field label."""
    want = _plain(name)
    if not want:
        return None
    for b in buttons:
        if _plain(b.name) == want:
            return b
    for b in buttons:
        if want in _plain(b.name):
            return b
    return None


def say_labels(labels: list[str], limit: int = 3) -> str:
    """'A, B and C', or 'A, B, C and 2 more' past `limit`."""
    if not labels:
        return ""
    shown = labels[:limit]
    rest = len(labels) - len(shown)
    if rest:
        return ", ".join(shown) + f" and {rest} more"
    if len(shown) == 1:
        return shown[0]
    return ", ".join(shown[:-1]) + " and " + shown[-1]


def report_line(report: FillReport) -> str:
    """The spoken report of a fill: labels only, never values."""
    n = len(report.filled)
    parts = [f"Filled {n} field{'' if n == 1 else 's'}" if not report.stopped
             else f"Stopped after {n} of {report.total} fields. The window's still open"]
    if report.stopped and not n:
        parts = ["Stopped. The window's still open"]
    extra = []
    if report.skipped:
        extra.append(f"I skipped {say_labels([label for label, _ in report.skipped])}, which "
                     f"{'is' if len(report.skipped) == 1 else 'are'} yours to type")
    if report.not_found:
        extra.append(f"{'and ' if extra else 'I '}couldn't find {say_labels(report.not_found)}")
    line = parts[0] + "." + (" " + ", ".join(extra) + "." if extra else "")
    if report.captcha:
        line += " There's a check to prove you're human. That one's yours."
    if report.url_changed:
        line += " The page moved on by itself after I filled it, so please check it before anything else."
    elif not report.stopped and n:
        line += " It's ready for you to check and submit."
    return line
