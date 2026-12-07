"""The daily log's yes or no to "Shall I start?" (#1963), split out of `daily_log.py` (size rule).

It reads the answer with the same shared lists as every spoken confirm (`memory_words.confirm_answer`), so
"yes start" and "yep" switch the log on and "not now" leaves it off. A short answer that is neither gets one
"Sorry, was that a yes?"; a second one leaves the log off and says so. Only a clear no says "Very well, no log."
"""

from __future__ import annotations

from collections.abc import Callable

from ..confirm_lines import REASK
from ..daylog import SAID_DAYLOG_DECLINED, SAID_DAYLOG_UNCLEAR
from ..memory_words import confirm_answer

_ANSWERS = {"yes": True, "no": False, "unclear": None}


class DailyLogConsent:
    """The consent parts of `DailyLogSkill`: what an answer means and what ARVEX says back."""

    _pending: tuple[str, int, float] | None
    _turn: int
    _clock: Callable[[], float]
    _reasked = False  # the one re-ask for the open consent question

    def _ask_consent(self) -> None:
        self._pending = ("consent", self._turn, self._clock())
        self._reasked = False

    def _consent_request(self, text: str, short: bool) -> tuple[str, bool | None] | None:
        """("consent", True / False / None for unclear), or None when a longer unclear answer is a new request."""
        answer = confirm_answer(text)
        if answer == "unclear" and not short:
            return None
        return ("consent", _ANSWERS[answer])

    def _consent_reply(self, yes: bool | None) -> str | None:
        """What to say to the answer, or None after a clear yes: the caller then switches the log on."""
        if yes is None and not self._reasked:
            self._pending = ("consent", self._turn, self._clock())  # the question stays open for one more answer
            self._reasked = True
            return REASK
        self._pending = None
        if yes:
            return None
        return SAID_DAYLOG_DECLINED if yes is False else SAID_DAYLOG_UNCLEAR
