"""Built tickets in the needs-info sweep (#2373): a PM comment saying "nothing left to build" keeps a parked ticket
away from Dilshan and from another re-spec. Fake Gitea, fake clock, a temp data folder. No network."""

from datetime import datetime, timedelta, timezone

import pytest

import scripts.office_needs_info_sweep as sweep_module
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.office_status import OfficeStatusSkill
from arvex.watch.gitea import GiteaError
from arvex.watch.needs_info_log import LOG_FILE, built_on, live_line, log_line
from scripts.office.needs_info_sweep import BUILT_MARK, is_built
from scripts.office_queue_topup import top_up
from tests.test_office_needs_info_sweep import choose, parked
from tests.test_office_needs_info_sweep_run import FakeGitea, issue, run, sweep_log

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
TRUSTED = {"arvex-bot", "gitea-actions"}


def pm(text, login="gitea-actions"):
    return {"user": {"login": login}, "body": f"### product-manager\n\n{text}"}


@pytest.fixture(autouse=True)
def _no_env_limits(monkeypatch):
    for name in ("OFFICE_NEEDS_INFO_READY_TARGET", "OFFICE_NEEDS_INFO_SWEEP_MAX", "OFFICE_NEEDS_INFO_SWEEP"):
        monkeypatch.delenv(name, raising=False)


# -- the marker

def test_the_newest_trusted_pm_comment_decides():
    assert BUILT_MARK == "nothing left to build"
    assert is_built([pm("**Status: Nothing left to build on #2373.**")], TRUSTED)
    assert not is_built([pm("Status: nothing left to build."), pm("Re-spec: one gap found.")], TRUSTED)
    assert is_built([pm("Re-spec."), pm("Nothing left to build."),
                     {"user": {"login": "arvex-bot"}, "body": "### office\n\nback for a PM re-spec"}], TRUSTED)
    assert not is_built([], TRUSTED)
    assert not is_built([{"user": {"login": "gitea-actions"}, "body": "### tech-lead\n\nnothing left to build"}],
                        TRUSTED)


def test_a_marker_from_an_untrusted_user_is_ignored():
    assert not is_built([pm("nothing left to build", login="stranger")], TRUSTED)
    assert not is_built([pm("Re-spec: details missing."), pm("nothing left to build", login="stranger")], TRUSTED)


# -- the plan

def test_a_built_ticket_sent_back_before_is_not_sent_to_dilshan():
    assert choose([parked(1), parked(2, days=1)], swept={1}, built={1}) == choose([parked(2, days=1)])


def test_a_built_ticket_leaves_room_for_one_more_within_most():
    tickets = [parked(n, days=n) for n in range(1, 5)]
    assert [m.ticket.number for m in choose(tickets, most=2, built={1})] == [2, 3]
    assert [m.ticket.number for m in choose(tickets, ready=38, target=40, built={1, 2})] == [3, 4]


# -- the sweep inside the top-up

def comment_on(gitea, number, *comments):
    gitea.comments.setdefault(number, []).extend(comments)


class ReadCounting(FakeGitea):
    """Pages comment lists 50 at a time, as Gitea does, and records which tickets' comments were read."""

    def __init__(self, *issues):
        super().__init__(*issues)
        self.read = []

    async def call(self, method, path, params=None, body=None):
        if method == "GET" and path.endswith("/comments"):
            number, page = int(path.split("/")[2]), (params or {}).get("page", 1)
            self.read += [number] if page == 1 else []
            return self.comments.get(number, [])[(page - 1) * 50:page * 50]
        return await super().call(method, path, params, body)


async def test_a_built_ticket_swept_before_stays_parked_not_sent_to_dilshan(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    await run(gitea, tmp_path)  # sent back once
    gitea.find(1)["labels"] = [{"id": 7, "name": "needs-info"}]  # the wrap-up parked it again after go=false
    comment_on(gitea, 1, pm("**Status: nothing left to build on #1.** Needs a live check."))
    gitea.writes.clear()
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"} and gitea.writes == []
    assert "needs-info sweep: built, waiting for a live check: #1" in done.note
    assert "2026-12-04T10:00:00Z BUILT #1 Ticket 1" in sweep_log(tmp_path)


async def test_a_built_ticket_never_swept_is_not_requeued_and_the_next_takes_its_place(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", days=1), issue(3, "needs-info", days=2))
    gitea.variables["OFFICE_NEEDS_INFO_SWEEP_MAX"] = "2"
    comment_on(gitea, 1, pm("Nothing left to build."))
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"}
    assert gitea.labels(2) == gitea.labels(3) == {"office-queue"}
    assert "needs-info sweep moved: #2, #3" in done.note and done.note.count("#1") == 1


async def test_the_built_line_is_logged_once_a_day(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    comment_on(gitea, 1, pm("nothing left to build"))
    await run(gitea, tmp_path)
    await run(gitea, tmp_path)
    assert [line for line in sweep_log(tmp_path) if " BUILT " in line] == ["2026-12-04T10:00:00Z BUILT #1 Ticket 1"]
    assert gitea.writes == []


async def test_a_marker_from_an_untrusted_user_does_not_stop_the_sweep(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    comment_on(gitea, 1, pm("nothing left to build", login="stranger"))
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"office-queue"} and "live check" not in done.note


async def test_a_plain_second_go_false_still_goes_to_waiting_on_dilshan(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"))
    await run(gitea, tmp_path)
    gitea.find(1)["labels"] = [{"id": 7, "name": "needs-info"}]
    comment_on(gitea, 1, pm("Which colour should the face be? Only Dilshan can say."))
    await run(gitea, tmp_path)
    assert gitea.labels(1) == {"waiting-on-dilshan"}


async def test_a_dry_run_names_built_tickets_and_writes_nothing(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", days=1))
    comment_on(gitea, 1, pm("nothing left to build"))
    done = await run(gitea, tmp_path, dry_run=True)
    assert "would move: #2" in done.note and "waiting for a live check: #1" in done.note
    assert gitea.writes == [] and sweep_log(tmp_path) == []


# -- by voice

def test_built_on_counts_each_ticket_once_on_the_day():
    text = "\n".join([log_line("2026-12-03T09:00:00Z", "BUILT", 7), log_line("2026-12-04T09:00:00Z", "BUILT", 9),
                      log_line("2026-12-04T10:00:00Z", "BUILT", 9), log_line("2026-12-04T10:00:00Z", "BUILT", 3),
                      log_line("2026-12-04T10:00:00Z", "requeuing", 4)])
    assert built_on(text, NOW.date(), timezone.utc) == [3, 9]


@pytest.mark.parametrize("numbers, said", [
    ([2373], "Today's needs-info sweep met 1 built ticket waiting for a live check: 2373."),
    ([2373, 2380], "Today's needs-info sweep met 2 built tickets waiting for a live check: 2373, 2380."),
    (list(range(1, 13)), "Today's needs-info sweep met 12 built tickets waiting for a live check: "
                         "1, 2, 3, 4, 5, 6, 7, 8, 9, 10, and 2 more."),
])
def test_the_live_check_answer(numbers, said):
    assert live_line("\n".join(log_line("2026-12-04T09:00:00Z", "BUILT", n) for n in numbers), NOW) == said


@pytest.mark.parametrize("ready, said", [
    ("", "The needs-info sweep hasn't run today, so I don't know which tickets wait for a live check."),
    ("2026-12-03T09:00:00Z ready 12 of 40",
     "The needs-info sweep hasn't run today, so I don't know which tickets wait for a live check."),
    ("2026-12-04T09:00:00Z ready 12 of 40",
     "The needs-info sweep met no built tickets today. It only reads the tickets it picks."),
    ("2026-12-04T09:00:00Z ready 40 of 40",
     "The needs-info sweep met no built tickets today. It only reads the tickets it picks, and none once the target is "
     "met: 40 ready of target 40."),
])
def test_no_built_line_today_never_says_no_ticket_waits(ready, said):
    assert live_line(ready, NOW) == said


async def test_with_the_target_met_the_answer_says_the_sweep_read_nothing(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(5, "office-queue"))
    gitea.variables["OFFICE_NEEDS_INFO_READY_TARGET"] = "1"
    comment_on(gitea, 1, pm("nothing left to build"))
    await run(gitea, tmp_path)
    assert "BUILT" not in "\n".join(sweep_log(tmp_path))
    text = (tmp_path / LOG_FILE).read_text(encoding="utf-8")
    assert live_line(text, NOW) == ("The needs-info sweep met no built tickets today. It only reads the tickets it "
                                    "picks, and none once the target is met: 1 ready of target 1.")


async def test_a_built_ticket_is_logged_again_after_local_midnight_not_utc_midnight(tmp_path, monkeypatch):
    here = timezone(timedelta(hours=5, minutes=30))
    monkeypatch.setattr(sweep_module, "LOCAL", here)
    gitea = FakeGitea(issue(1, "needs-info"))
    comment_on(gitea, 1, pm("nothing left to build"))
    for hour in (17, 19):  # 22:30 on the 3rd and 00:30 on the 4th here; both on the 3rd in UTC
        await top_up(gitea, datetime(2026, 12, 3, hour, 0, tzinfo=timezone.utc), tmp_path / "office_topup.log")
    assert [line[:20] for line in sweep_log(tmp_path) if " BUILT " in line] == [
        "2026-12-03T17:00:00Z", "2026-12-03T19:00:00Z"]
    skill = OfficeStatusSkill(now=lambda: datetime(2026, 12, 4, 0, 45, tzinfo=here), data_dir=tmp_path)
    assert await skill.run(SkillContext(), ("live", False)) == (
        "Today's needs-info sweep met 1 built ticket waiting for a live check: 1.")


# -- reads that fail, run long or page

async def test_unreadable_comments_are_named_and_the_next_ticket_takes_the_place(tmp_path):
    gitea = FakeGitea(issue(1, "needs-info"), issue(2, "needs-info", days=1))
    gitea.variables["OFFICE_NEEDS_INFO_SWEEP_MAX"] = "1"
    gitea.fail[("GET", "/issues/1/comments")] = GiteaError(500)
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"needs-info"} and gitea.labels(2) == {"office-queue"}
    assert "needs-info sweep: comments unreadable: #1" in done.note


async def test_comment_reads_stop_at_the_cap_and_the_note_says_so(tmp_path):
    gitea = ReadCounting(*(issue(n, "needs-info", days=n) for n in range(1, 6)))
    gitea.variables["OFFICE_NEEDS_INFO_SWEEP_MAX"] = "1"
    for n in range(1, 5):
        comment_on(gitea, n, pm("nothing left to build"))
    done = await run(gitea, tmp_path)
    assert gitea.read == [1, 2, 3]  # 3 x most; #4 and #5 wait for a later hour
    assert gitea.labels(5) == {"needs-info"} and gitea.writes == []
    assert "built, waiting for a live check: #1, #2, #3; stopped after reading 3 tickets' comments" in done.note


async def test_the_newest_pm_comment_is_found_past_the_first_page(tmp_path):
    gitea = ReadCounting(issue(1, "needs-info"))
    filler = [{"user": {"login": "someone"}, "body": "a note"}] * 55  # the re-spec is comment 57, on page 2
    comment_on(gitea, 1, pm("nothing left to build"), *filler, pm("Re-spec: details were missing."))
    done = await run(gitea, tmp_path)
    assert gitea.labels(1) == {"office-queue"} and "live check" not in done.note


def test_a_pm_comment_starting_with_a_blank_line_still_counts():
    assert is_built([{"user": {"login": "gitea-actions"}, "body": "\n\n### product-manager\n\nNothing left to build."}],
                    TRUSTED)


@pytest.mark.parametrize("text", ["ARVEX, how many tickets wait for a live check?",
                                  "which tickets are waiting for a live check",
                                  "how many tickets are left for live checks today"])
def test_the_question_goes_to_office_status(text):
    assert OfficeStatusSkill().match(text) == ("live", False)
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_status"


async def test_the_answer_reads_todays_built_lines_in_local_time(tmp_path):
    here = NOW.astimezone(timezone(timedelta(hours=5, minutes=30))).replace(hour=18)
    (tmp_path / LOG_FILE).write_text("2026-12-03T17:00:00Z BUILT #1 Yesterday here\n"  # 22:30 on the 3rd
                                     "2026-12-03T19:00:00Z BUILT #2373 Today here\n"  # 00:30 on the 4th
                                     "2026-12-04T09:00:00Z requeuing #5 B\n", encoding="utf-8")
    skill = OfficeStatusSkill(now=lambda: here, data_dir=tmp_path)
    assert await skill.run(SkillContext(), ("live", False)) == (
        "Today's needs-info sweep met 1 built ticket waiting for a live check: 2373.")
    assert await OfficeStatusSkill(now=lambda: here).run(SkillContext(), ("live", False)) == (
        "I couldn't read the needs-info sweep's log.")
