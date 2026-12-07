"""The publish check (#1102): saved HTML fixtures, a fake fetcher, tmp_path, a fake clock. No network."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex.autopilot import jobs as autopilot_jobs
from arvex.autopilot.routine import NotBuiltYet
from arvex.publish import __main__ as publish_cli
from arvex.publish import check, runsheet
from arvex.publish.fetch import AiohttpFetcher, FakeFetcher, Page, Unreachable, _check_host
from arvex.publish.pages import Blocked, HandCheck, Live, parse
from arvex.skills import SkillContext, discover
from arvex.skills.publish_check import PublishCheckSkill

FIXTURES = Path(__file__).parent / "fixtures" / "publish"
OK_HTML = (FIXTURES / "gumroad_ok.html").read_text(encoding="utf-8")
CAPTCHA_HTML = (FIXTURES / "gumroad_captcha.html").read_text(encoding="utf-8")
URL = "https://dilshan.gumroad.com/l/budget"
LINK = "https://example.com/guide"
NOW = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)


def data(**over):
    base = {"id": "budget", "platform": "gumroad", "url": URL, "title": "Budget Planner Excel Template",
            "price": "9", "currency": "USD", "description": "Plan every month in one sheet.\nWorks in Excel and "
            "Google Sheets.", "tags": [], "links": [LINK], "images": 3, "ai_disclosure": "Made with AI help",
            "extras": {"bonus": "free checklist PDF"},
            "planned": ["title", "price", "description", "images", "ai_disclosure", "extras", "links"],
            "published_at": "2026-11-12T09:00:00+00:00"}
    return base | over


def put(root, d=None):
    d = d or data()
    runsheet.write(runsheet.path_of(d["platform"], d["id"], root), d)
    return d


def fetcher(html=OK_HTML, status=200, link=200, **extra):
    pages = {URL: Page(status, URL, html), LINK: Page(link, LINK, "")}
    return FakeFetcher(pages | extra)


async def run(root, f, now=NOW):
    return await check.check_due(root, f, now)


def ids_failed(result):
    return {i.id for i in result.failed}


# ---- runsheet ----

def test_runsheet_round_trip_and_planned_missing_field(tmp_path):
    sheet = runsheet.parse(data())
    assert sheet.price == Decimal("9") and sheet.missing() == []
    assert runsheet.parse(data(price=None)).missing() == ["price"]
    assert runsheet.parse(data(description=" ")).missing() == ["description"]


@pytest.mark.parametrize("bad", [
    {"url": "http://dilshan.gumroad.com/l/x"}, {"url": URL + "?token=abc"}, {"platform": "etsy"},
    {"planned": []}, {"planned": ["colour"]}, {"price": "abc"}, {"published_at": "2026-11-12T09:00:00"},
    {"links": ["javascript:alert(1)"]}, {"links": [LINK] * 21}, {"id": "../x"}, {"images": -1}])
def test_runsheet_refuses_bad_files(bad):
    with pytest.raises(runsheet.RunsheetError):
        runsheet.parse(data(**bad))


async def test_a_planned_field_missing_from_the_runsheet_is_a_failure(tmp_path):
    put(tmp_path, data(price=None))
    [r] = await run(tmp_path, fetcher())
    assert r.result == "failed" and "runsheet" in ids_failed(r)


async def test_an_unreadable_runsheet_fails(tmp_path):
    (tmp_path / "gumroad").mkdir()
    (tmp_path / "gumroad" / "broken.json").write_text("{nope", encoding="utf-8")
    [r] = await run(tmp_path, fetcher())
    assert r.result == "failed" and ids_failed(r) == {"runsheet"}


# ---- the compare, one check at a time ----

async def test_all_ok(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, f := fetcher())
    assert r.result == "ok" and not r.failed
    assert {i.id for i in r.items} >= {"live", "title", "price", "description", "images", "ai_disclosure", "links"}
    assert [c[0] for c in f.calls] == ["GET", "GET"]  # read only: the page and the one link
    assert (tmp_path / "gumroad" / "budget.check.json").is_file()


@pytest.mark.parametrize("over,failed", [
    ({"title": "Another title"}, "title"), ({"price": "12"}, "price"),
    ({"description": "A line that is not on the page"}, "description"),
    ({"images": 9}, "images"), ({"ai_disclosure": "Written by a robot"}, "ai_disclosure"),
    ({"extras": {"pinned": "a pinned note"}}, "extras")])
async def test_each_check_fails_on_its_own(tmp_path, over, failed):
    put(tmp_path, data(**over))
    [r] = await run(tmp_path, fetcher())
    assert r.result == "failed" and ids_failed(r) == {failed}


def test_price_is_compared_as_a_number_and_text_is_normalised():
    sheet = runsheet.parse(data(price="9.0", title="  budget   PLANNER excel template "))
    live = parse("gumroad", Page(200, URL, OK_HTML))
    assert isinstance(live, Live) and live.price == Decimal("9.00")
    assert all(i.ok for i in check.compare(sheet, live, {LINK: 200}))


def test_script_text_is_not_page_text():
    live = parse("gumroad", Page(200, URL, OK_HTML))
    assert "not for sale" not in live.text.casefold()


async def test_page_404_is_not_live(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(status=404))
    assert r.result == "failed" and "live" in ids_failed(r)


async def test_a_page_that_says_gone_is_not_public(tmp_path):
    put(tmp_path)
    gone = "<html><head><title>Gumroad</title></head><body><h1>Page not found</h1></body></html>"
    [r] = await run(tmp_path, fetcher(gone))
    assert r.result == "failed" and "live" in ids_failed(r)


async def test_a_redirect_off_the_platform_is_not_live(tmp_path):
    put(tmp_path)
    off = Page(200, "https://evil.example/landing", OK_HTML)
    [r] = await run(tmp_path, fetcher(**{URL: off}))
    assert r.result == "failed" and "live" in ids_failed(r)


@pytest.mark.parametrize("status", [404, 410, 500, 503])
async def test_a_dead_link_fails(tmp_path, status):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(link=status))
    assert r.result == "failed" and ids_failed(r) == {"links"}


async def test_a_redirecting_link_is_fine(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(link=301))
    assert r.result == "ok"


async def test_a_planned_field_the_page_cannot_show_is_never_ok(tmp_path):
    put(tmp_path, data(tags=["excel"], planned=["title", "tags"]))
    [r] = await run(tmp_path, fetcher())
    assert r.result == "failed" and ids_failed(r) == {"uncheckable"}


# ---- unreached, blocked, and the saved-state rules ----

async def test_unreachable_page_is_unreached_not_ok(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(**{URL: Unreachable("timed out")}))
    assert r.result == "unreached" and r.note == "timed out" and r.failed == []


async def test_captcha_and_block_are_unreached(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(CAPTCHA_HTML, status=200))
    assert r.result == "unreached" and "captcha" in r.note
    assert isinstance(parse("gumroad", Page(429, URL, "")), Blocked)
    assert isinstance(parse("gumroad", Page(403, URL, CAPTCHA_HTML)), Blocked)


async def test_an_unreachable_link_is_unreached_not_ok(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(**{LINK: Unreachable("timed out")}))
    assert r.result == "unreached"


async def test_ok_is_final_until_the_weekly_recheck(tmp_path):
    put(tmp_path)
    await run(tmp_path, fetcher())
    quiet = FakeFetcher()
    [r] = await run(tmp_path, quiet, NOW + timedelta(days=6))
    assert r.result == "ok" and quiet.calls == []
    again = fetcher(status=404)
    [r] = await run(tmp_path, again, NOW + timedelta(days=7, minutes=1))
    assert r.result == "failed" and len(again.calls) >= 1


async def test_failed_is_checked_again_and_turns_ok(tmp_path):
    put(tmp_path)
    [r] = await run(tmp_path, fetcher(link=404))
    assert r.result == "failed"
    [r] = await run(tmp_path, fetcher(), NOW + timedelta(hours=1))
    assert r.result == "ok"


async def test_unreached_never_overwrites_a_saved_failed(tmp_path):
    put(tmp_path)
    await run(tmp_path, fetcher(link=404))
    [r] = await run(tmp_path, fetcher(**{URL: Unreachable("couldn't connect")}), NOW + timedelta(hours=1))
    assert r.result == "failed" and r.note == "couldn't connect" and ids_failed(r) == {"links"}
    saved = json.loads((tmp_path / "gumroad" / "budget.check.json").read_text(encoding="utf-8"))
    assert saved["result"] == "failed"
    [r] = await run(tmp_path, fetcher(CAPTCHA_HTML), NOW + timedelta(hours=2))
    assert r.result == "failed"


async def test_unreached_is_tried_again_next_run(tmp_path):
    put(tmp_path)
    await run(tmp_path, fetcher(**{URL: Unreachable("timed out")}))
    [r] = await run(tmp_path, fetcher(), NOW + timedelta(hours=1))
    assert r.result == "ok"


# ---- Fiverr and Upwork: no page request, ever ----

@pytest.mark.parametrize("platform", ["fiverr", "upwork"])
async def test_fiverr_and_upwork_make_no_page_request(tmp_path, platform):
    d = data(platform=platform, id="my-gig", url=f"https://www.{platform}.com/x/my-gig",
             planned=["links"], title="")
    put(tmp_path, d)
    f = fetcher()
    [r] = await run(tmp_path, f)
    assert d["url"] not in [c[1] for c in f.calls] and f.calls == [("GET", LINK)]
    assert r.result == "unreached" and r.note == check.HAND and r.by_hand
    f2 = FakeFetcher()
    [r] = await run(tmp_path, f2, NOW + timedelta(hours=1))  # settled: not re-tried every hour
    assert f2.calls == [] and r.by_hand
    assert isinstance(parse(platform, Page(200, d["url"], "")), HandCheck)


async def test_a_dead_off_platform_link_on_a_gig_still_fails(tmp_path):
    put(tmp_path, data(platform="fiverr", id="my-gig", url="https://www.fiverr.com/x/my-gig", planned=["links"]))
    [r] = await run(tmp_path, fetcher(link=404))
    assert r.result == "failed" and ids_failed(r) == {"links"}


# ---- what is said and pushed ----

def result(platform="gumroad", res="ok", items=(), note="", title="Budget"):
    return check.Result(platform, "x", title, res, tuple(items), note)


def test_summary_line():
    results = [result(), result(), result(),
               result(res="failed", items=[check.Item("price", False)]),
               result("fiverr", "unreached", note=check.HAND), result("upwork", "unreached", note=check.HAND)]
    assert check.summary_line(results) == ("publish check: 3 OK, 1 needs you (Gumroad: price differs), "
                                           "2 to check by hand (Fiverr, Upwork)")
    assert check.summary_line([]) == "publish check: nothing to check yet"
    assert check.summary_line([result(res="unreached", note="timed out")]) == \
        "publish check: 1 not checked, couldn't reach the page"


def test_summary_line_counts_saved_youtube_results():
    yt = SimpleNamespace(folder="a", title="t", result="ok", items=(), failed=[])
    bad = SimpleNamespace(folder="b", title="t", result="failed", items=(), failed=[SimpleNamespace(id="question")])
    line = check.summary_line([result()], [yt, bad])
    assert line == "publish check: 2 OK, 1 needs you (YouTube: no question comment)"


def test_push_text_is_short_and_has_no_query():
    r = result(res="failed", title="x" * 400 + " https://a.example/p?token=SECRET",
               items=[check.Item("price", False), check.Item("links", False)])
    text = check.push_text(r)
    assert len(text) <= 300 and "SECRET" not in text
    short = check.push_text(result(res="failed", items=[check.Item("price", False), check.Item("links", False)]))
    assert short == 'Gumroad "Budget" has problems: price differs, link broken.'


def test_spoken():
    assert check.spoken([], True) == "You have nothing published to check yet."
    assert check.spoken([result(), result()], True) == "2 of 2 are fine."
    said = check.spoken([result(), result(res="failed", items=[check.Item("price", False)])], False)
    assert said == ("I couldn't check, so this is the last saved result. "
                    "1 of 2 is fine, and 1 needs you: Gumroad, price differs.")
    assert "Check Fiverr by hand" in check.spoken([result("fiverr", "unreached", note=check.HAND)], True)
    assert check.spoken([result(res="unreached", note="x")], False).endswith("1 couldn't be checked.")


# ---- the fetcher's own safety ----

@pytest.mark.parametrize("url", ["https://localhost/x", "https://127.0.0.1/x", "https://10.0.0.5/x",
                                 "https://192.168.1.1/x", "https://169.254.169.254/x", "https://[::1]/x",
                                 "http://example.com/x", "file:///etc/passwd"])
async def test_the_fetcher_refuses_private_and_non_https_addresses(url):
    with pytest.raises(Unreachable):
        await _check_host(url)
    with pytest.raises(Unreachable):
        await AiohttpFetcher().get(url)


def test_the_fetcher_has_a_get_method_and_nothing_that_writes():
    assert not any(hasattr(AiohttpFetcher, m) for m in ("post", "put", "delete", "patch", "request"))
    assert not any(hasattr(FakeFetcher, m) for m in ("post", "put", "delete", "patch"))


# ---- the add command ----

def test_add_gumroad_from_the_approved_listing(tmp_path, capsys):
    from arvex.shop.store import ShopStore
    store = ShopStore(tmp_path / "shop")
    folder = store.product_dir("budget") / "listing"
    folder.mkdir(parents=True)
    (folder / "listing.json").write_text(json.dumps({"title": "Budget", "description": "Plan it.", "tags": ["x"],
                                                     "price_usd": 9.0, "source": "template"}), encoding="utf-8")
    root = tmp_path / "publish"
    assert publish_cli.main(["add", "gumroad", "budget", URL], root=root, store=store) == 0
    sheet = runsheet.load(root / "gumroad" / "budget.json")
    assert sheet.title == "Budget" and sheet.price == Decimal("9.0") and "tags" not in sheet.planned


def test_add_gumroad_without_a_price_plans_it_so_it_fails_later(tmp_path):
    from arvex.shop.store import ShopStore
    store = ShopStore(tmp_path / "shop")
    folder = store.product_dir("budget") / "listing"
    folder.mkdir(parents=True)
    (folder / "listing.json").write_text(json.dumps({"title": "Budget", "description": "Plan it.", "tags": [],
                                                     "price_usd": None, "source": "template"}), encoding="utf-8")
    assert publish_cli.main(["add", "gumroad", "budget", URL], root=tmp_path / "p", store=store) == 0
    assert runsheet.load(tmp_path / "p" / "gumroad" / "budget.json").missing() == ["price"]


def test_add_gig_from_markdown_and_refusals(tmp_path, capsys):
    md = tmp_path / "gig.md"
    md.write_text("# I will tidy your sheet\nPrice: 25\nTags: excel, sheets\nSee [guide](https://example.com/guide)\n",
                  encoding="utf-8")
    root = tmp_path / "publish"
    assert publish_cli.main(["add", "fiverr", "tidy-sheet", "https://www.fiverr.com/x/tidy", "--from", str(md)],
                            root=root) == 0
    sheet = runsheet.load(root / "fiverr" / "tidy-sheet.json")
    assert sheet.links == ("https://example.com/guide",) and sheet.planned == {"links"}
    assert publish_cli.main(["add", "fiverr", "bad", "http://www.fiverr.com/x", "--from", str(md)], root=root) == 1
    assert publish_cli.main(["add", "fiverr", "Bad Id", "https://www.fiverr.com/x", "--from", str(md)], root=root) == 1
    assert publish_cli.main(["add", "gumroad", "nothing", URL], root=root,
                            store=SimpleNamespace(product_dir=lambda i: tmp_path / "nope")) == 1
    assert not (root / "fiverr" / "bad.json").exists()


# ---- the autopilot job ----

class Notifier:
    def __init__(self):
        self.sent: list[tuple[str, dict]] = []

    async def notify(self, text, **kw):
        self.sent.append((text, kw))


def job_for(tmp_path, f, notifier, skills=()):
    ctx = SimpleNamespace(assistant=SimpleNamespace(skills=list(skills)), notifier=notifier)
    jobs = autopilot_jobs.Adapters(lambda: ctx)
    jobs.publish_root, jobs.publish_fetcher = tmp_path, f
    return jobs


async def test_job_pushes_once_per_failed_item_and_nothing_when_ok(tmp_path):
    put(tmp_path)
    notifier = Notifier()
    jobs = job_for(tmp_path, fetcher(), notifier)
    assert await jobs.publish_check() == "publish check: 1 OK"
    assert notifier.sent == []
    put(tmp_path, data(price="12", id="second", url="https://dilshan.gumroad.com/l/second"))
    f = fetcher(**{"https://dilshan.gumroad.com/l/second": Page(200, "https://dilshan.gumroad.com/l/second",
                                                                  OK_HTML)})
    jobs = job_for(tmp_path, f, notifier)
    assert "1 needs you (Gumroad: price differs)" in await jobs.publish_check()
    assert len(notifier.sent) == 1 and notifier.sent[0][1] == {"budget": "office"}
    assert notifier.sent[0][0].startswith('Gumroad "Budget Planner Excel Template" has problems: price differs')
    await jobs.publish_check()  # still failed: no second push for the same episode
    assert len(notifier.sent) == 1


async def test_job_with_no_runsheets_is_not_built_yet(tmp_path):
    with pytest.raises(NotBuiltYet):
        await job_for(tmp_path, FakeFetcher(), None).publish_check()


def test_the_job_is_scheduled_hourly():
    jobs = {j.key: j for j in autopilot_jobs.default_jobs()}
    assert jobs["publish_check"].schedule == jobs["post_check"].schedule


# ---- by voice ----

@pytest.mark.parametrize("text", ["did everything I published go live okay", "Did everything I published go live ok?",
                                  "ARVEX, check my listings", "check my listings please"])
def test_voice_matches(text):
    assert PublishCheckSkill().match(text) == "check"


@pytest.mark.parametrize("text", ["check my uploads", "did today's uploads go live okay", "check my email",
                                  "list my listings", "did everything go live okay"])
def test_voice_ignores_other_commands(text):
    assert PublishCheckSkill().match(text) is None


async def test_voice_speaks_the_live_result_and_offline_the_last_saved(tmp_path):
    put(tmp_path)
    skill = PublishCheckSkill(tmp_path, fetcher(link=404), clock=lambda: NOW)
    assert await skill.run(SkillContext(), "check my listings") == "1 needs you: Gumroad, link broken."
    offline = PublishCheckSkill(tmp_path, fetcher(**{URL: Unreachable("x")}), clock=lambda: NOW + timedelta(hours=1))
    said = await offline.run(SkillContext(), "check my listings")
    assert said == ("I couldn't check, so this is the last saved result. "
                    "1 needs you: Gumroad, link broken.")


async def test_voice_slow_pages_fall_back_to_the_saved_result(tmp_path, monkeypatch):
    import asyncio

    import arvex.skills.publish_check as mod

    put(tmp_path)
    await run(tmp_path, fetcher(link=404))

    async def slow(*a, **k):
        await asyncio.sleep(5)

    monkeypatch.setattr(mod, "REFRESH_TIMEOUT", 0.01)
    monkeypatch.setattr(mod.check, "check_due", slow)
    said = await PublishCheckSkill(tmp_path, FakeFetcher()).run(SkillContext(), "check my listings")
    assert said.startswith("I couldn't check, so this is the last saved result.") and "link broken" in said


async def test_voice_with_no_runsheets(tmp_path):
    assert await PublishCheckSkill(tmp_path, FakeFetcher()).run(SkillContext(), "x") == \
        "You have nothing published to check yet."


def test_the_skill_is_found_automatically():
    assert any(s.name == "publish_check" for s in discover())


async def test_a_failure_that_comes_back_after_a_fix_is_pushed_again(tmp_path):
    put(tmp_path)
    notifier = Notifier()
    await job_for(tmp_path, fetcher(link=404), notifier).publish_check()
    assert len(notifier.sent) == 1
    [r] = await run(tmp_path, fetcher(), NOW + timedelta(hours=1))  # fixed: saved ok, flag reset
    assert r.result == "ok" and not r.pushed
    saved = json.loads((tmp_path / "gumroad" / "budget.check.json").read_text(encoding="utf-8"))
    assert saved["result"] == "ok" and saved["pushed"] is False
    [r] = await run(tmp_path, fetcher(link=404), NOW + timedelta(days=8))  # the weekly re-check breaks again
    assert r.result == "failed" and not r.pushed  # so the job pushes it again


async def test_a_broken_runsheet_is_pushed_once_not_every_run(tmp_path):
    (tmp_path / "gumroad").mkdir()
    (tmp_path / "gumroad" / "broken.json").write_text("{nope", encoding="utf-8")
    notifier = Notifier()
    jobs = job_for(tmp_path, fetcher(), notifier)
    await jobs.publish_check()
    await jobs.publish_check()
    assert len(notifier.sent) == 1


async def test_a_malformed_host_is_unreachable_not_a_crash():
    with pytest.raises(Unreachable):
        await _check_host("https://" + "a" * 70 + ".example.com/")
