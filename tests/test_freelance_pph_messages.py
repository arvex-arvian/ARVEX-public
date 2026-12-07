"""PeoplePerHour message alerts (#1076): detection by sender domain, announced once, count-only lines."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from arvex.autopilot.jobs import Adapters
from arvex.freelance.gigs import (
    GigStore,
    check_mail,
    count_messages,
    is_gig_alert,
    is_pph_message,
    new_messages,
    remember_messages,
)
from arvex.mail import FakeMail, MailError, MailItem, MailNotSignedIn
from arvex.skills import SkillContext
from arvex.skills.freelance import (
    SAID_PPH_COUNT_ONE,
    SAID_PPH_NO_MAIL,
    SAID_PPH_NONE,
    SAID_PPH_ONE,
    FreelanceSkill,
)
from arvex.skills.shop import MAIL_FAILED

NOW = dt.datetime(2026, 10, 29, 9, 0)
BUYER = "Hi, I'm Jane Buyer. See https://example.com/brief and call me on 0400 000 000."


def pph(id="m1", subject="You have a new message", address="noreply@peopleperhour.com",
        sender="PeoplePerHour", body=BUYER):
    return MailItem(id, sender, subject, body[:40], NOW, body=body, sender_address=address)


def job_alert(id="j1"):
    return pph(id, "New project: Docker deploy to Cloud Run",
               body="Docker deploy to Cloud Run for our app. Budget: $400")


class ReadOnlyMail(FakeMail):
    async def send(self, *args, **kwargs):
        raise AssertionError("tried to send mail")

    async def save_draft(self, *args, **kwargs):
        raise AssertionError("tried to save a draft")


class FakeNotifier:
    def __init__(self):
        self.said: list[str] = []

    async def notify(self, text, urgency=None, budget=None):
        self.said.append(text)


# Detection


@pytest.mark.parametrize("subject", [
    "You have a new message", "Jane sent you a message", "New messages on your offer", "Jane replied to your offer",
    "You have 3 unread messages",
])
def test_a_pph_message_is_found_by_domain_and_subject(subject):
    assert is_pph_message(pph(subject=subject))
    assert is_pph_message(pph(subject=subject, address="Messages <alerts@mail.peopleperhour.com>"))


@pytest.mark.parametrize("address", [
    "notify@someothersite.com", "noreply@peopleperhour.com.evil.example", "noreply@notpeopleperhour.com", "",
])
def test_the_same_subject_from_another_domain_is_ignored(address):
    item = pph(address=address, sender="PeoplePerHour")  # a display name anyone can set
    assert not is_pph_message(item)


def test_other_pph_mail_is_not_a_message():
    assert not is_pph_message(pph(subject="Your weekly PeoplePerHour newsletter"))
    assert not is_pph_message(job_alert())
    assert is_gig_alert(job_alert())


# Announced once


@pytest.mark.parametrize("subject", ["Jane replied to your brief", "New message about your brief"])
def test_a_reply_about_a_brief_is_a_message_not_a_gig(subject):
    assert is_pph_message(pph(subject=subject))
    assert not is_gig_alert(pph(subject=subject))


def test_a_brief_alert_is_still_a_gig():
    assert is_gig_alert(pph(subject="New brief: Kubernetes cluster setup"))
    assert not is_pph_message(pph(subject="New brief: Kubernetes cluster setup"))


async def test_new_messages_are_kept_only_once_remembered(tmp_path):
    mail = ReadOnlyMail([pph("m1"), pph("m2", "Jane sent you a message"), job_alert(),
                         pph("x1", address="notify@someothersite.com")])
    store = GigStore(tmp_path / "gigs.json")
    assert await new_messages(mail, store) == ["m1", "m2"]
    assert await new_messages(mail, GigStore(tmp_path / "gigs.json")) == ["m1", "m2"]  # nothing kept yet
    remember_messages(store, ["m1", "m2"])
    assert await new_messages(mail, GigStore(tmp_path / "gigs.json")) == []  # saved, not said again
    assert set(json.loads((tmp_path / "gigs.json").read_text(encoding="utf-8"))["mail_ids"]) == {"m1", "m2"}
    assert mail.calls == ["unread", "unread", "unread"]  # read-only: no read, send or draft


async def test_remember_messages_survives_a_store_that_cannot_save(tmp_path, monkeypatch):
    store = GigStore(tmp_path / "gigs.json")

    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(store, "save", broken)
    mail = ReadOnlyMail([pph()])
    remember_messages(store, await new_messages(mail, store))
    assert await new_messages(mail, store) == []  # still remembered while ARVEX runs


async def test_job_alerts_go_to_the_gig_scorer_not_the_message_path(tmp_path):
    store = GigStore(tmp_path / "gigs.json")
    mail = ReadOnlyMail([job_alert(), pph("m1")])
    assert await new_messages(mail, store) == ["m1"]
    found = await check_mail(mail, store, lambda: NOW)
    assert [g.mail_id for g, _ in found] == ["j1"]  # the message is never scored as a gig
    assert found[0][0].site == "PeoplePerHour"
    assert await count_messages(mail) == 1


# The alert, through the hourly gig check


def gig_check_setup(tmp_path, items):
    notifier = FakeNotifier()
    skill = FreelanceSkill(store=GigStore(tmp_path / "gigs.json"), clock=lambda: NOW)
    ctx = SkillContext(notifier=notifier)
    skill.setup(ctx)
    mail = ReadOnlyMail(items)
    ctx.assistant = SimpleNamespace(skills=[skill], mail=mail)
    return Adapters(lambda: ctx), notifier, mail


async def test_one_message_gives_the_fixed_line_without_buyer_text(tmp_path):
    adapters, notifier, _ = gig_check_setup(tmp_path, [pph()])
    assert await adapters.gig_check() == "1 new PeoplePerHour message; no new gigs"
    assert notifier.said == [SAID_PPH_ONE]
    for private in ("Jane", "example.com", "0400", "You have a new message"):
        assert private not in notifier.said[0]


async def test_several_messages_give_one_line_then_nothing_next_check(tmp_path):
    adapters, notifier, _ = gig_check_setup(tmp_path, [pph("m1"), pph("m2"), pph("m3"), job_alert()])
    line = await adapters.gig_check()
    assert line.startswith("3 new PeoplePerHour messages; 1 new gig")
    assert notifier.said == ["You have 3 new PeoplePerHour messages."]
    assert await adapters.gig_check() == "no new gigs"
    assert len(notifier.said) == 1


async def test_a_message_from_another_site_says_nothing(tmp_path):
    adapters, notifier, _ = gig_check_setup(tmp_path, [pph(address="notify@someothersite.com")])
    assert await adapters.gig_check() == "no new gigs"
    assert notifier.said == []


async def test_the_alert_uses_the_notifier_so_quiet_hours_hold_it(tmp_path):
    from datetime import time

    from arvex.notify.notifier import Notifier

    adapters, _, _ = gig_check_setup(tmp_path, [pph()])
    quiet = Notifier([], quiet_hours=(time(0, 0), time(23, 59)), wall_clock=lambda: NOW)
    adapters.context().notifier = quiet
    await adapters.gig_check()
    assert list(quiet.held) == [SAID_PPH_ONE]  # held, count-only, said when quiet hours end


async def test_no_notifier_still_finishes_the_check(tmp_path):
    adapters, _, _ = gig_check_setup(tmp_path, [pph()])
    adapters.context().notifier = None
    assert await adapters.gig_check() == "1 new PeoplePerHour message; no new gigs"
    notifier = FakeNotifier()
    adapters.context().notifier = notifier
    await adapters.gig_check()
    assert notifier.said == [SAID_PPH_ONE]  # not marked as said, so it comes once the notifier is there


async def test_an_alert_that_times_out_is_tried_again_next_check(tmp_path, monkeypatch):
    class HangingNotifier:
        async def notify(self, text, urgency=None, budget=None):
            await asyncio.sleep(10)

    monkeypatch.setattr("arvex.skills.freelance.NOTIFY_TIMEOUT", 0.01)
    adapters, notifier, _ = gig_check_setup(tmp_path, [pph()])
    adapters.context().notifier = HangingNotifier()
    assert await adapters.gig_check() == "1 new PeoplePerHour message; no new gigs"
    adapters.context().notifier = notifier
    await adapters.gig_check()
    assert notifier.said == [SAID_PPH_ONE]
    await adapters.gig_check()
    assert notifier.said == [SAID_PPH_ONE]  # and then only once


# Voice


def voice_skill(tmp_path, mail):
    s = FreelanceSkill(store=GigStore(tmp_path / "gigs.json"), clock=lambda: NOW)
    s.setup(SkillContext())
    return s, SkillContext(assistant=SimpleNamespace(skills=[s], mail=mail))


@pytest.mark.parametrize("text", [
    "ARVEX, any PeoplePerHour messages?", "any new people per hour messages", "do I have any PeoplePerHour messages",
    "how many PeoplePerHour messages", "any messages on people per hour", "any PPH messages",
    "check PeoplePerHour messages",
])
def test_the_question_matches(text):
    assert FreelanceSkill().match(text) == ("pph", "")


@pytest.mark.parametrize("text", [
    "what is PeoplePerHour", "should I publish today's PeoplePerHour offer", "how do I reply on PeoplePerHour",
    "read my PeoplePerHour message", "any new email", "any messages",
])
def test_other_questions_do_not_match(text):
    assert FreelanceSkill().match(text) is None


def test_any_new_gigs_stays_on_the_gig_path():
    assert FreelanceSkill().match("any new gigs") == ("new", "")


async def test_the_question_counts_unread_messages(tmp_path):
    s, ctx = voice_skill(tmp_path, ReadOnlyMail([]))
    assert await s.run(ctx, s.match("any PeoplePerHour messages")) == SAID_PPH_NONE
    s, ctx = voice_skill(tmp_path, ReadOnlyMail([pph(), job_alert()]))
    assert await s.run(ctx, s.match("any PeoplePerHour messages")) == SAID_PPH_COUNT_ONE
    s, ctx = voice_skill(tmp_path, ReadOnlyMail([pph("m1"), pph("m2"), pph("m3")]))
    remember_messages(s.store, await new_messages(ctx.assistant.mail, s.store))  # already announced, still unread
    assert await s.run(ctx, s.match("any people per hour messages")) == "3 new PeoplePerHour messages."


@pytest.mark.parametrize("mail, said", [
    (None, SAID_PPH_NO_MAIL),
    (FakeMail(error=MailNotSignedIn()), SAID_PPH_NO_MAIL),
    (FakeMail(error=MailError("down")), MAIL_FAILED),
])
async def test_the_question_when_mail_is_missing_or_failing(tmp_path, mail, said):
    s, ctx = voice_skill(tmp_path, mail)
    assert await s.run(ctx, s.match("any PeoplePerHour messages")) == said


async def test_the_question_times_out_politely(tmp_path, monkeypatch):
    class SlowMail(FakeMail):
        async def unread(self, limit, sender=None, since=None):
            await asyncio.sleep(10)

    monkeypatch.setattr("arvex.skills.freelance.MAIL_TIMEOUT", 0.01)
    s, ctx = voice_skill(tmp_path, SlowMail())
    assert await s.run(ctx, s.match("any PeoplePerHour messages")) == MAIL_FAILED
