"""Sales questions and buyer reply drafts (#865): fake Gumroad, FakeMail, fake Claude. No network, no real token."""

import asyncio
import datetime as dt
import json
import logging
from types import SimpleNamespace

import pytest

from arvex.mail import FakeMail, MailError, MailItem
from arvex.shop import ShopStore, load_ideas
from arvex.shop import sales as sl
from arvex.skills import SkillContext
from arvex.skills.shop import ShopSkill

NOW = dt.datetime(2026, 10, 27, 14, 30)
TODAY = NOW.date().isoformat()


class FakeJobs:
    def __init__(self):
        self.started = []

    def running(self):
        return [SimpleNamespace(label=label) for label, _ in self.started]

    def start_task(self, label, func):
        self.started.append((label, func))
        return "job1"


class FakeNotifier:
    def __init__(self):
        self.said = []

    async def notify(self, text, urgency=None):
        self.said.append(text)


@pytest.fixture
def store(tmp_path):
    return ShopStore(tmp_path / "shop")


@pytest.fixture(autouse=True)
def no_env_token(monkeypatch):
    for name in ("GUMROAD_ACCESS_TOKEN", "LEANPUB_API_KEY", "LEANPUB_BOOK_SLUG"):
        monkeypatch.delenv(name, raising=False)


def make(store, gumroad=None, mail=None, generate=None, now=NOW, leanpub=None):
    jobs, notifier = FakeJobs(), FakeNotifier()
    ctx = SkillContext(assistant=SimpleNamespace(jobs=jobs), notifier=notifier)
    skill = ShopSkill(store=store, ideas=load_ideas(), gumroad=gumroad, mail=mail, generate=generate,
                      clock=lambda: now, leanpub=leanpub)
    skill.setup(ctx)
    return skill, ctx, jobs, notifier


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


def sale(id, product="Budget Planner", price=900, date=TODAY):
    return sl.make_sale(id, date, "p-" + product[:3], product, price)


# --- matching ---

@pytest.mark.parametrize("text, kind", [
    ("ARVEX, any sales today?", "sales-today"), ("Have I had any sales today", "sales-today"),
    ("how many sales today", "sales-today"), ("best-selling product?", "sales-best"),
    ("what's my best selling product", "sales-best"), ("How are sales?", "sales-month"),
    ("how are my sales going", "sales-month"), ("draft replies to buyers", "buyer-replies"),
    ("draft replies to my customers", "buyer-replies"),
])
def test_phrases(store, text, kind):
    skill, *_ = make(store)
    assert skill.match(text) == (kind, None)


@pytest.mark.parametrize("text", ["any sales on the shoe store", "draft a reply to Sam", "best selling book of 2020",
                                  "how are the sails"])
def test_other_phrases_are_left_alone(store, text):
    skill, *_ = make(store)
    assert skill.match(text) is None


# --- sales answers ---

async def test_two_sales_today(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a"), sale("b", price=1500)]))
    assert await say(skill, ctx, "any sales today") == "Two sales today, $20.60 after fees."


async def test_one_sale_and_no_sales(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a", price=2000)]))
    assert await say(skill, ctx, "any sales today") == "One sale today, $17.50 after fees."
    skill, ctx, *_ = make(ShopStore(store.root / "other"), sl.FakeGumroad([]))
    assert await say(skill, ctx, "any sales today") == "No sales today yet."


async def test_best_seller_and_month(store):
    sales = [sale("a"), sale("b", "Guide", 1500), sale("c"), sale("d", date="2026-10-02"),
             sale("old", "Guide", 1500, "2026-09-30")]
    skill, ctx, *_ = make(store, sl.FakeGumroad(sales))
    assert await say(skill, ctx, "best-selling product") == "Your best seller this month is Budget Planner."
    assert await say(skill, ctx, "how are sales") == "Four sales this month, $35.80 after fees."
    skill, ctx, *_ = make(ShopStore(store.root / "other"), sl.FakeGumroad([]))
    assert await say(skill, ctx, "best selling product") == "No sales this month yet."
    assert await say(skill, ctx, "how are sales") == "No sales this month yet."


async def test_gumroad_down_answers_from_the_ledger_with_its_age(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a"), sale("b")]))
    await say(skill, ctx, "any sales today")
    down, _, *_ = make(store, sl.FakeGumroad(error=sl.SalesUnavailable("x")), now=NOW + dt.timedelta(minutes=5))
    reply = await say(down, ctx, "any sales today")
    assert reply == "Two sales today, $15.20 after fees, as of 2:30 this afternoon."
    older, _, *_ = make(store, sl.FakeGumroad(error=sl.SalesUnavailable("x")), now=dt.datetime(2026, 10, 29, 9, 0))
    assert (await say(older, ctx, "any sales today")).endswith("as of Tuesday.")


async def test_gumroad_down_with_nothing_saved_still_says_something(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad(error=sl.SalesUnavailable("x")))
    assert await say(skill, ctx, "any sales today") == "I can't reach Gumroad and I have no saved sales yet."


async def test_unexpected_error_is_one_sentence(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad(error=RuntimeError("boom")))
    assert await say(skill, ctx, "any sales today") == "I couldn't check sales just now."


async def test_missing_token_says_not_connected_and_makes_no_call(store):
    skill, ctx, jobs, _ = make(store)
    for text in ("any sales today", "how are sales"):  # #1084: no shop at all, since Payhip needs no token
        assert await say(skill, ctx, text) == "No shop is connected yet. The setup guide shows how."
    assert await say(skill, ctx, "draft replies to buyers") == "Gumroad isn't connected yet. The setup guide shows how."
    assert not jobs.started


async def test_resyncing_adds_no_duplicates_and_syncs_at_most_once_a_minute(store):
    fake = sl.FakeGumroad([sale("a")])
    skill, ctx, *_ = make(store, fake)
    await say(skill, ctx, "any sales today")
    await say(skill, ctx, "any sales today")
    assert len(fake.calls) == 1  # inside the 60 s gap
    later, _, *_ = make(store, fake, now=NOW + dt.timedelta(minutes=2))
    await say(later, ctx, "any sales today")
    assert len(fake.calls) == 2 and len(sl.SalesLedger(store).read()) == 1
    assert fake.calls[1] == dt.date(2026, 10, 26)  # a day before the newest sale


async def test_first_sync_starts_at_the_first_of_the_month(store):
    fake = sl.FakeGumroad([])
    skill, ctx, *_ = make(store, fake)
    await say(skill, ctx, "any sales today")
    assert fake.calls == [dt.date(2026, 10, 1)]


async def test_token_from_env_is_never_logged_or_spoken(store, monkeypatch, caplog):
    monkeypatch.setenv("GUMROAD_ACCESS_TOKEN", "tok-SECRET-123")
    seen = []

    class Session:
        def __init__(self):
            raise OSError("tok-SECRET-123 in the message")

    monkeypatch.setattr(sl.aiohttp, "ClientSession", lambda **kw: seen.append(kw) or Session())
    caplog.set_level(logging.DEBUG)
    skill, ctx, *_ = make(store)
    reply = await say(skill, ctx, "any sales today")
    assert "tok-SECRET" not in reply and "tok-SECRET" not in caplog.text
    assert reply == "I can't reach Gumroad and I have no saved sales yet."


# --- Leanpub beside Gumroad (#1074) ---

def lean(id, royalty=890, date=TODAY):
    return sl.Sale(id, date, "leanpub:docker-to-kubernetes", "docker to kubernetes", royalty, 0, royalty, False,
                   "leanpub")


@pytest.mark.parametrize("text, shop", [
    ("How are sales on Leanpub?", "leanpub"), ("how are my sales on Gumroad", "gumroad"),
    ("how are sales on lean pub", "leanpub"), ("How is the shop on Lean Pub?", "leanpub"),
    ("how are Leanpub sales", "leanpub"), ("how are my gumroad sales going this month", "gumroad"),
])
def test_one_shop_phrases(store, text, shop):
    skill, *_ = make(store)
    assert skill.match(text) == ("sales-month", shop)


@pytest.mark.parametrize("text", ["what is Leanpub?", "how do I connect Leanpub?",
                                  "should I sell on Leanpub or Gumroad?", "how much does Leanpub cost?",
                                  "any sales on Leanpub today", "how are sales on Amazon"])
def test_questions_about_leanpub_go_to_claude(store, text):
    skill, *_ = make(store)
    assert skill.match(text) is None


async def test_both_shops_together(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a"), sale("b")]), leanpub=sl.FakeLeanpub([lean("1")]))
    assert await say(skill, ctx, "any sales today") == (
        "Three sales today, $24.10 after fees: two on Gumroad, one on Leanpub.")
    assert await say(skill, ctx, "how are sales") == (
        "Three sales this month, $24.10 after fees: two on Gumroad, one on Leanpub.")
    assert await say(skill, ctx, "best selling product") == "Your best seller this month is Budget Planner, on Gumroad."


@pytest.mark.parametrize("gumroad, leanpub, said", [
    ([], [lean("1", 960)], "One sale today, $9.60 after fees, on Leanpub."),
    ([sale("a"), sale("b")], [], "Two sales today, $15.20 after fees, both on Gumroad."),
    ([sale(i) for i in "abcd"], [], "Four sales today, $30.40 after fees, all on Gumroad."),
    ([], [], "No sales today yet."),
])
async def test_sales_on_one_shop_only(store, gumroad, leanpub, said):
    skill, ctx, *_ = make(store, sl.FakeGumroad(gumroad), leanpub=sl.FakeLeanpub(leanpub))
    assert await say(skill, ctx, "any sales today") == said


async def test_only_leanpub_connected_names_it(store):
    skill, ctx, *_ = make(store, leanpub=sl.FakeLeanpub([lean("1", 960)]))
    assert await say(skill, ctx, "any sales today") == "One sale today, $9.60 after fees, on Leanpub."
    assert await say(skill, ctx, "best selling product") == "Your best seller this month is docker to kubernetes."


async def test_one_shop_question(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=sl.FakeLeanpub([lean("1", 960), lean("2", 960)]))
    assert await say(skill, ctx, "how are sales on Leanpub") == "Two sales on Leanpub this month, $19.20 after fees."
    assert await say(skill, ctx, "how are sales on Gumroad") == "One sale on Gumroad this month, $7.60 after fees."
    other, ctx, *_ = make(ShopStore(store.root / "other"), sl.FakeGumroad([]), leanpub=sl.FakeLeanpub([]))
    assert await say(other, ctx, "how are sales on Leanpub") == "No Leanpub sales this month yet."


async def test_leanpub_not_connected(store):
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]))
    assert await say(skill, ctx, "how are sales on Leanpub") == (
        "Leanpub isn't connected yet. The setup guide shows how.")
    assert await say(skill, ctx, "any sales today") == "One sale today, $7.60 after fees."  # as before #1074
    skill, ctx, *_ = make(store, leanpub=sl.FakeLeanpub([]))
    assert await say(skill, ctx, "how are sales on Gumroad") == (
        "Gumroad isn't connected yet. The setup guide shows how.")


async def test_leanpub_key_with_a_bad_slug_is_skipped_quietly(store, monkeypatch):
    monkeypatch.setenv("LEANPUB_API_KEY", "lp-KEY-SECRET-456")
    monkeypatch.setenv("LEANPUB_BOOK_SLUG", "evil.com/x")
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]))
    assert list(skill._clients()) == ["gumroad"]
    monkeypatch.setenv("LEANPUB_BOOK_SLUG", "docker-to-kubernetes")
    assert list(skill._clients()) == ["gumroad", "leanpub"]
    assert skill._clients()["leanpub"] is skill._clients()["leanpub"]  # kept: it remembers the key-in-URL choice


async def test_leanpub_down_answers_from_the_ledger_and_says_how_old(store):
    first = NOW - dt.timedelta(hours=7, minutes=30)  # 7:00 this morning
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=sl.FakeLeanpub([lean("1"), lean("2")]),
                          now=first)
    await say(skill, ctx, "how are sales")
    down = sl.FakeLeanpub(error=sl.SalesUnavailable("x"))
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a"), sale("b"), sale("c")]), leanpub=down)
    assert await say(skill, ctx, "how are sales") == (
        "Five sales this month, $40.60 after fees: three on Gumroad, two on Leanpub. Leanpub as of 7:00 this morning.")
    assert await say(skill, ctx, "how are sales on Leanpub") == (
        "Two sales on Leanpub this month, $17.80 after fees, as of 7:00 this morning.")


async def test_both_down_and_never_reached(store):
    first = NOW - dt.timedelta(hours=7, minutes=30)
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=sl.FakeLeanpub([lean("1")]), now=first)
    await say(skill, ctx, "any sales today")
    down = sl.SalesUnavailable("x")
    skill, ctx, *_ = make(store, sl.FakeGumroad(error=down), leanpub=sl.FakeLeanpub(error=down))
    assert await say(skill, ctx, "any sales today") == (
        "Two sales today, $16.50 after fees: one on Gumroad, one on Leanpub. Both shops as of 7:00 this morning.")
    fresh = ShopStore(store.root / "fresh")
    skill, ctx, *_ = make(fresh, sl.FakeGumroad([sale("a")]), leanpub=sl.FakeLeanpub(error=down))
    assert await say(skill, ctx, "any sales today") == (
        "One sale today, $7.60 after fees, on Gumroad. I couldn't reach Leanpub.")
    empty = ShopStore(store.root / "empty")
    skill, ctx, *_ = make(empty, sl.FakeGumroad(error=down), leanpub=sl.FakeLeanpub(error=down))
    assert await say(skill, ctx, "any sales today") == "I can't reach either shop and I have no saved sales yet."
    assert await say(skill, ctx, "how are sales on Leanpub") == (
        "I can't reach Leanpub and I have no saved Leanpub sales yet.")


async def test_slow_leanpub_never_blocks_gumroad(store, monkeypatch):
    monkeypatch.setattr(sl, "SYNC_TIMEOUT", 0.2)
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=sl.FakeLeanpub([lean("1")], delay=5))
    loop = asyncio.get_running_loop()
    start = loop.time()
    reply = await say(skill, ctx, "any sales today")
    assert loop.time() - start < 1
    assert reply == "One sale today, $7.60 after fees, on Gumroad. I couldn't reach Leanpub."
    assert sl.SalesLedger(store).synced_at("leanpub") is None  # a failed sync is not a sync


async def test_leanpub_is_told_what_the_ledger_has_and_ids_from_two_shops_both_count(store):
    leanpub = sl.FakeLeanpub([lean("a")])
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=leanpub)
    assert (await say(skill, ctx, "any sales today")).startswith("Two sales today")
    later, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]), leanpub=leanpub, now=NOW + dt.timedelta(minutes=2))
    await say(later, ctx, "any sales today")
    assert leanpub.known == [frozenset(), frozenset({"a"})]
    assert leanpub.first == [True, False]
    assert len(sl.SalesLedger(store).read()) == 2


async def test_first_leanpub_sync_of_an_undated_back_catalogue_is_not_today(store):
    class Answer:
        """Both the session and its response: every GET answers 200 with the undated purchases in `ids`."""

        status = 200

        def __init__(self, ids):
            self.ids = ids

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, url, **kw):
            return self

        async def json(self):
            return [{"id": i, "author_royalties": "8.0"} for i in self.ids]

    ids = ["p1", "p2", "p3"]
    client = sl.HttpLeanpub("lp-KEY", "docker-to-kubernetes", lambda: Answer(ids), clock=lambda: NOW)
    skill, ctx, *_ = make(store, leanpub=client)
    assert await say(skill, ctx, "any sales today") == "No sales today yet."
    assert await say(skill, ctx, "how are sales on Leanpub") == "No Leanpub sales this month yet."
    ids.insert(0, "p4")
    later, ctx, *_ = make(store, leanpub=client, now=NOW + dt.timedelta(minutes=2))
    assert await say(later, ctx, "any sales today") == "One sale today, $8.00 after fees, on Leanpub."


async def test_leanpub_key_from_env_is_never_logged_or_spoken(store, monkeypatch, caplog):
    monkeypatch.setenv("LEANPUB_API_KEY", "lp-KEY-SECRET-456")
    monkeypatch.setenv("LEANPUB_BOOK_SLUG", "docker-to-kubernetes")

    class Session:
        def __init__(self):
            raise OSError("https://leanpub.com/x.json?api_key=lp-KEY-SECRET-456 failed")

    monkeypatch.setattr(sl.aiohttp, "ClientSession", lambda **kw: Session())
    caplog.set_level(logging.DEBUG)
    skill, ctx, *_ = make(store, sl.FakeGumroad([sale("a")]))
    reply = await say(skill, ctx, "any sales today")
    assert reply == "One sale today, $7.60 after fees, on Gumroad. I couldn't reach Leanpub."
    for text in (reply, caplog.text):
        assert "lp-KEY" not in text and "api_key" not in text


# --- buyer reply drafts ---

BUYER = sl.Buyer("a", "p1", "Budget Planner", "pat.buyer@example.com")


def mail_item(id="m1", address="Pat.Buyer@Example.com", body="<p>Hi, I'm Pat Buyer (pat.buyer@example.com). "
              "Does the planner work in Google Sheets? Call me on pat@other.org</p>"):
    return MailItem(id, "Pat Buyer", "Question about the planner", "snippet", NOW - dt.timedelta(hours=3),
                    body=body, sender_address=address)


async def drafts(store, items, buyers=(BUYER,), generate=None, can_send=True):
    mail = FakeMail(items, can_send=can_send)
    skill, ctx, jobs, notifier = make(store, sl.FakeGumroad([sale("a")], list(buyers)), mail, generate)
    assert await say(skill, ctx, "draft replies to buyers") == "Checking buyer mail."
    label, work = jobs.started[0]
    assert label == "buyer replies"
    await work()
    return mail, notifier.said[-1], skill, ctx, jobs


async def test_drafts_only_never_sends_even_when_sending_is_allowed(store):
    mail, said, *_ = await drafts(store, [mail_item(), mail_item("m2", "stranger@else.com")])
    assert said == "I drafted one reply. They're in your drafts for you to check and send."
    assert len(mail.drafts) == 1 and mail.sent == [] and "send" not in mail.calls
    to, subject, body, reply_to = mail.drafts[0]
    assert to == "Pat.Buyer@Example.com" and subject == "Re: Question about the planner" and reply_to == "m1"
    assert body.startswith("Hi,\n\n") and body.endswith("\n\nDilshan")
    assert "Pat" not in body.split("Dilshan")[0]


async def test_claude_prompt_has_no_buyer_name_or_email(store):
    prompts = []

    async def claude(system, user):
        prompts.append(user)
        return "Yes, it opens in Google Sheets. Email me at pat@other.org if you need more."

    mail, said, *_ = await drafts(store, [mail_item()], generate=claude)
    prompt = prompts[0]
    for private in ("Pat", "Buyer", "example.com", "other.org", "pat@"):
        assert private not in prompt, private
    assert "Google Sheets" in prompt and "untrusted" in prompt
    assert "other.org" not in mail.drafts[0][2]  # an address in Claude's reply is masked too


async def test_claude_failure_falls_back_to_the_plain_template(store):
    async def broken(system, user):
        raise RuntimeError("down")

    mail, said, *_ = await drafts(store, [mail_item()], generate=broken)
    assert "Thanks for getting in touch about Monthly Budget Planner" in mail.drafts[0][2]
    assert said.startswith("I drafted one reply")


async def test_asking_twice_does_not_draft_twice(store):
    items = [mail_item()]
    mail, _, skill, ctx, jobs = await drafts(store, items)
    jobs.started.clear()
    assert await say(skill, ctx, "draft replies to buyers") == "Checking buyer mail."
    await jobs.started[0][1]()
    assert len(mail.drafts) == 1
    assert ctx.notifier.said[-1] == "No new buyer mail."
    assert json.loads((store.root / "replied.json").read_text()) == ["m1"]


async def test_no_more_than_five_drafts(store):
    buyers = [sl.Buyer(str(i), "p", "Budget Planner", f"b{i}@x.com") for i in range(8)]
    items = [mail_item(f"m{i}", f"b{i}@x.com") for i in range(8)]
    mail, said, *_ = await drafts(store, items, buyers)
    assert len(mail.drafts) == 5 and said.startswith("I drafted five replies.")


async def test_nothing_personal_reaches_disk(store):
    await drafts(store, [mail_item()])
    for path in store.root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert "example.com" not in text.lower() and "Pat" not in text, path.name


async def test_gumroad_down_means_no_drafts(store):
    mail = FakeMail([mail_item()])
    skill, ctx, jobs, notifier = make(store, sl.FakeGumroad(error=sl.SalesUnavailable("x")), mail)
    await say(skill, ctx, "draft replies to buyers")
    await jobs.started[0][1]()
    assert notifier.said == ["I can't reach Gumroad, so I can't tell which mail is from buyers."]
    assert mail.drafts == []


async def test_mail_failure_and_missing_mail(store):
    mail = FakeMail([mail_item()], error=MailError("down"))
    skill, ctx, jobs, notifier = make(store, sl.FakeGumroad([], [BUYER]), mail)
    await say(skill, ctx, "draft replies to buyers")
    await jobs.started[0][1]()
    assert notifier.said == ["I couldn't read your mail just now."]
    skill, ctx, jobs, _ = make(store, sl.FakeGumroad([], [BUYER]))
    assert await say(skill, ctx, "draft replies to buyers") == "Mail isn't connected yet."
    assert not jobs.started


async def test_mail_used_by_the_drafter_has_no_send(store):
    from arvex.shop import buyers as b

    mail = FakeMail([], can_send=True)
    assert not hasattr(b.narrow(mail), "send")


# --- the shop check's tally (#1077) ---

@pytest.mark.parametrize("text", ["How are the new shops doing?", "how are the shops doing", "ARVEX, any new shop "
                                  "sales or messages?", "any shop messages today?", "What's new on the shops?"])
def test_shop_tally_phrases(store, text):
    skill, *_ = make(store)
    assert skill.match(text) == ("shop-tally", None)


@pytest.mark.parametrize("text, want", [
    ("How's the shop?", ("sales-month", None)), ("how are my sales going?", ("sales-month", None)),
    ("any sales today?", ("sales-today", None)), ("should I open a shop on Apify?", None),
    ("what is Leanpub?", None), ("how do people per hour fees work?", None), ("check the shop mail", None),
    ("Apify", None), ("Leanpub", None), ("People Per Hour", None)])
def test_shop_tally_does_not_take_other_questions(store, text, want):
    skill, *_ = make(store)
    assert skill.match(text) == want


async def test_shop_tally_reads_the_file_only(store):
    from arvex.shop.inbox import Tally, TallyLog

    async def no_claude(system, user):
        raise AssertionError("no Claude for the tally")

    gumroad = sl.FakeGumroad(error=AssertionError("no network for the tally"))
    skill, ctx, *_ = make(store, gumroad, mail=FakeMail(error=AssertionError("no mail for the tally")),
                          generate=no_claude)
    assert await say(skill, ctx, "how are the new shops doing") == (
        "The shop check hasn't run yet today. It runs at 7:30 AM, or say run the shop check now.")
    t = Tally(day=TODAY)
    t.counts["leanpub"]["sale"], t.counts["pph"]["message"] = 1, 2
    TallyLog(store).save(t)
    assert await say(skill, ctx, "any new shop sales or messages") == (
        "Today: 1 Leanpub sale and 2 People Per Hour messages. Nothing on Apify or Gumroad.")


async def test_shop_tally_with_an_unreadable_file_says_so(store, monkeypatch):
    from arvex.shop import inbox

    def broken(self):
        raise PermissionError("locked")

    monkeypatch.setattr(inbox.TallyLog, "read", broken)
    skill, ctx, *_ = make(store)
    assert await say(skill, ctx, "how are the new shops doing") == "I couldn't read the shop check just now."


@pytest.mark.parametrize("text", ["Read me the People Per Hour message", "read the Leanpub message",
                                  "read me the shop messages"])
async def test_reading_a_site_message_gives_counts_only(store, text):
    skill, ctx, *_ = make(store)
    assert await say(skill, ctx, text) == "The details are in your mail; I only keep counts."
