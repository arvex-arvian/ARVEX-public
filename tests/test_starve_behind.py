"""The starve guard's "behind" push (#2289, PR 3): more than 10 points behind the pacer line gives one push with the
gap and one likely cause, at most every 6 h, never 11pm-7am. Fake Gitea and ntfy, the clock passed in: no sleeps."""

import pytest

from tests.test_office_pc_starve_guard import NOON, H, Office, sg, ticket

sb = sg.sb  # starve_behind, as the guard imports it
M = 60


def pacer(office, gap=-12.5, reading=31.0, on=True, age=0):
    office.state["usage_pacer"] = {"step": 2, "changed_at": None, "on": on, "gap": gap, "reading": reading,
                                   "target": round(reading - gap, 1), "at": office.now - age}


def go(office, after=0, **kw):
    """One round with this round's pacer reading (the pacer step runs earlier in the same round)."""
    office.now += after
    pacer(office, **kw)
    return office.round()


@pytest.fixture
def office(tmp_path):
    return Office(tmp_path)


def behind_line(office):
    return next(m for _, m in office.pushes if "points behind" in m)


# ------------------------------------------------------------------ threshold and the line


def test_exactly_10_behind_sends_nothing_and_10_1_sends_one(office):
    assert go(office, gap=-10.0) == []
    assert go(office, 600, gap=-10.1) == ["behind"]
    assert office.pushes == [(sg.TITLE, "Usage 31% vs target 41.1% (10.1 points behind). Likely cause: cause unknown.")]


def test_ahead_or_a_little_behind_sends_nothing(office):
    assert go(office, gap=2.0) == [] and go(office, 600, gap=-5.0) == []
    assert office.pushes == []


# ------------------------------------------------------------------ one cause, first match wins


@pytest.mark.parametrize("why, name", [("the burn guard's office-paused ticket is open", "office-paused"),
                                       ("autopilot is off", "autopilot off"),
                                       ("quiet hours (Mon-Fri 09:00-17:00 Australia/Melbourne)", "quiet hours")])
def test_a_paused_office_is_the_cause_by_a_fixed_name(office, why, name):
    office.idle(free=0, waiting=4, paused=why)
    office.queue = [ticket(1)]  # too little ready as well: paused comes first
    go(office)
    assert f"Likely cause: office paused ({name})." in behind_line(office)
    assert "Australia" not in behind_line(office)


def test_a_round_cut_short_is_not_a_pause(office):
    office.idle(free=0, waiting=3, paused="round budget")
    go(office)
    assert behind_line(office).endswith("Likely cause: slots full (0 free, 3 jobs waiting).")


def test_full_slots_with_jobs_waiting_come_before_a_short_queue(office):
    office.idle(free=0, waiting=2)
    office.queue = [ticket(1)]
    go(office)
    assert behind_line(office).endswith("Likely cause: slots full (0 free, 2 jobs waiting).")


def test_full_slots_with_nothing_waiting_are_not_the_cause(office):
    office.idle(free=0, waiting=0)
    go(office)
    assert behind_line(office).endswith("Likely cause: cause unknown.")


def test_too_little_ready_names_the_startable_count(office):
    office.queue = [ticket(1), ticket(2), ticket(3, milestone=False)]
    go(office)
    assert behind_line(office).endswith("Likely cause: too little ready to start (2 startable).")


def test_stuck_tickets_are_named_by_number_up_to_10(office):
    office.queue += [ticket(n, "in-review") for n in range(7001, 7013)]
    office.round()  # the stuck hour starts
    go(office, H + M)
    assert behind_line(office).endswith(
        "Likely cause: stuck tickets (#7001, #7002, #7003, #7004, #7005, #7006, #7007, #7008, #7009, #7010 +2 more).")


def test_an_unreadable_queue_gives_cause_unknown_never_too_little(office):
    office.fail = {"/issues?state=open&type=issues&labels=office-queue"}
    go(office)
    assert behind_line(office).endswith("Likely cause: cause unknown.")


def test_the_ready_limit_is_the_starve_guards():
    assert sb.READY_LOW == sg.LOW


# ------------------------------------------------------------------ a reading that can't be used


@pytest.mark.parametrize("kw, why", [({"on": False}, "pacer off"), ({"age": 31 * M}, "pacer reading over 30 min old")])
def test_an_off_or_old_reading_sends_nothing_and_says_why_once(office, kw, why):
    assert go(office, **kw) == [] and go(office, 600, **kw) == []
    assert office.logs.count(f"starve guard: behind unknown ({why})") == 1
    assert office.pushes == []


def test_no_pacer_reading_sends_nothing_and_logs_again_only_when_the_reason_changes(office):
    office.round()
    office.round(600)
    go(office, 600, on=False)
    assert go(office, 600) == ["behind"]
    assert [x for x in office.logs if "behind" in x] == [
        "starve guard: behind unknown (no pacer reading)", "starve guard: behind unknown (pacer off)",
        "starve guard: pushed behind"]


def test_a_reading_with_a_missing_number_is_no_reading(office):
    pacer(office)
    del office.state["usage_pacer"]["gap"]
    assert office.round() == [] and "starve guard: behind unknown (no pacer reading)" in office.logs


# ------------------------------------------------------------------ 6 h limit, quiet hours, one push


def test_behind_pushes_at_most_every_6_hours(office):
    assert go(office) == ["behind"]
    assert go(office, 3 * H) == []  # the other checks' 3 h repeat does not apply
    assert go(office, 3 * H - M) == []
    assert go(office, M) == ["behind"]
    assert len(office.pushes) == 2


@pytest.mark.parametrize("clock, sent", [(10 * H + 59 * M, True), (11 * H, False), (18 * H + 59 * M, False),
                                         (19 * H, True)])
def test_quiet_from_11pm_to_7am(tmp_path, clock, sent):
    office = Office(tmp_path, now=NOON + clock)  # 22:59, 23:00, 06:59, 07:00 on the PC clock
    assert go(office) == (["behind"] if sent else [])


@pytest.mark.parametrize("gap_at_7, sent", [(-4.0, []), (-12.5, ["behind"])])
def test_held_overnight_it_goes_at_7am_only_if_still_behind(tmp_path, gap_at_7, sent):
    office = Office(tmp_path, now=NOON + 12 * H)  # midnight
    assert go(office) == []
    assert go(office, 7 * H, gap=gap_at_7) == sent  # 7:00am


def test_with_other_checks_due_it_all_goes_as_one_push(office):
    office.queue = [ticket(1)]
    office.round()
    assert go(office, 600) == ["low", "behind"]
    assert len(office.pushes) == 1
    msg = office.pushes[0][1]
    assert msg.startswith("Few tickets can start.") and msg.endswith("too little ready to start (1 startable).")


# ------------------------------------------------------------------ safe


def test_numbers_and_fixed_names_only_and_nothing_written_to_gitea(office):
    office.queue += [ticket(7001, "in-review")]
    office.round()
    methods = []
    call = office.call
    office.call = lambda method, path, body=None: methods.append(method) or call(method, path, body)
    go(office, H + M)
    assert set(methods) == {"GET"}
    assert "secret title" not in behind_line(office)
    assert all(isinstance(v, (int, float)) for v in sg.state_file.load(office.path, print, None)["told"].values())
