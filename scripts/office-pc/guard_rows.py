"""Rows of the guard status page (#1515), moved out of guard_status.py (#1778), which re-exports them."""
from __future__ import annotations

import time

import private_report  # sits next to this file (#1665)

PLANNED_PAUSE_LATE = 2 * 3600


def task_of(runner: str) -> str:
    """The runner's scheduled task name (#2211), from runner_windows.RUNNERS when it sits next to this file."""
    try:
        import runner_windows
        return runner_windows.RUNNERS[runner][0]
    except (ImportError, KeyError):
        return "ARVEX runner task"


def red_numbers(state: dict) -> list[int]:
    """Tickets red_tickets.py filed for what is still red (a cause that went green drops out). Only real ints, so the
    page's `ticket_url + n` is always a number (#1572)."""
    return sorted({n for e in (state.get("red_tickets") or {}).values() if "cleared" not in e
                   for n in [e.get("number")] if isinstance(n, int) and not isinstance(n, bool) and n > 0})


def docker_row(docker: dict, now: float, running: list[str] | None = (), disabled: list[str] | None = ()) -> dict:
    """The Docker guard's row (#1533), from its own state file: empty means Docker works and the runners are on.

    `running` (#1687): the runners with an act_runner process while paused; None when that could not be checked.
    `disabled` (#2211): with no pause saved, the runners whose task is disabled, so they won't start at logon."""
    kind = docker.get("paused_by")
    if not kind and disabled:
        names = ", ".join(disabled)
        enable = " and ".join(f'schtasks /Change /TN "{task_of(n)}" /ENABLE' for n in disabled)
        return {"name": "Docker guard", "state": "alert",
                "detail": f"No pause is on, but the task for {names} is disabled, so it won't start at logon. "
                          f"Enable it: {enable}."}
    if not kind:
        return {"name": "Docker guard", "state": "ok", "detail": "Docker works and the runners are on."
                + (" (Could not check the runner tasks.)" if disabled is None else "")}
    names = ", ".join(docker.get("runners") or []) or "none"
    since = time.strftime("%I:%M%p", time.localtime(docker.get("since") or now)).lstrip("0").lower()
    held = f"Work mode: runners held since {since} ({str(kind)[:30]}). "
    if kind == "guard":
        row = {"name": "Docker guard", "state": "alert",
               "detail": f"Docker isn't working on DILSHAN since {since}. Runners {names} are stopped, so jobs wait "
                         "instead of failing. They start again by themselves when Docker works."}
    elif kind == "plan":
        late = now - (docker.get("since") or now) > PLANNED_PAUSE_LATE
        row = {"name": "Docker guard", "state": "alert" if late else "ok",
               "detail": f"Runners {names} are paused on purpose for Docker work since {since}."
                         + (" That is over 2 hours: someone may have forgotten to resume them." if late else "")}
    else:  # disk, or a kind this page doesn't know: still a pause (runner_pause.py)
        row = {"name": "Docker guard", "state": "ok", "detail": f"Runners {names} are paused by the Docker guard."}
    row["detail"] = held + row["detail"]
    if running:
        row["state"] = "alert"
        row["detail"] += f" But {', '.join(running)} is running anyway: stop its task by hand."
    elif running is None:
        row["detail"] += " (Could not check whether a runner is running anyway.)"
    return row


def speed_row(speed: dict | None) -> dict:
    """The Speed row (#1571), from speed_guard_state.json. No file or an unreadable one: no numbers yet."""
    try:
        hq, gitea, slow = float(speed["hq"]), float(speed["gitea"]), bool(speed["slow"])
    except (KeyError, TypeError, ValueError):
        return {"name": "Speed", "state": "ok", "detail": "No data yet: the speed guard has not run."}
    rnd = speed.get("round")
    last = f"{rnd:g} s" if isinstance(rnd, (int, float)) and not isinstance(rnd, bool) else "no data"
    wal = speed.get("wal_mb")  # #1570; a state file from before it has none
    wal_text = f"WAL {wal:g} MB" if isinstance(wal, (int, float)) and not isinstance(wal, bool) else "WAL: no data"
    return {"name": "Speed", "state": "alert" if slow else "ok",
            "detail": f"HQ {hq:g} s, Gitea {gitea:g} s, {wal_text}, last round {last}: " + ("SLOW" if slow else "OK")
            + " (limits 5 s, 5 s, 300 MB, 5 min)."}


def milestone_row(ms: dict | None, today: str) -> dict:
    """The Milestones row (#1594), from milestone_guard_state.json: the same numbers the 10am and 5pm summaries carry."""
    if not isinstance(ms, dict) or ms.get("date") != today:
        return {"name": "Milestones", "state": "ok", "detail": "Not checked yet today (it runs once a day)."}
    stuck = ms.get("unclassified") or []
    line = f"{ms.get('found', 0)} found, {ms.get('fixed', 0)} fixed, {ms.get('closed', 0)} closed" \
        + (f", {ms['parked']} parked" if ms.get("parked") else "")
    return {"name": "Milestones", "state": "alert" if stuck else "ok",
            "detail": f"Tickets without milestone: {line}." + (f" {len(stuck)} could not be placed." if stuck else "")}


def disk_row(disk: dict | None, free: float | None) -> dict:
    """Disk space on C: (#1529). `disk` is ARVEX's disk guard state (data/disk_guard.json); None when not installed."""
    room = "" if free is None else f" {free:.0f} GB free."
    if disk is None:
        low = free is not None and free < 15
        return {"name": "Disk space (C:)", "state": "alert" if low else "ok",
                "detail": ("The disk is getting full." if low else "The disk has room.") + room
                          + " (ARVEX's disk guard is not installed yet, so this is read directly.)"}
    if disk.get("low"):
        return {"name": "Disk space (C:)", "state": "alert",
                "detail": "The disk is low." + room + " Docker, the runners and Gitea stop when it runs out."}
    return {"name": "Disk space (C:)", "state": "ok", "detail": "The disk has room." + room}


def power_row(battery: dict | None) -> dict:
    """Power on DILSHAN (#1655), from battery_guard_state.json. No file: the battery guard has not run yet."""
    if battery is None or "last" not in battery:
        return {"name": "Power (DILSHAN)", "state": "ok", "detail": "No data yet: the battery guard has not run."}
    last = battery["last"]
    if not isinstance(last, dict) or last.get("ac"):
        said = ("Plugged in." if isinstance(last, dict)
                else "No battery reading (no battery, or Windows didn't say this round).")
        if battery.get("paused_by") == "battery":  # lesson 21: a drain the guard can't end yet must show
            names = ", ".join(battery.get("runners") or [])
            return {"name": "Power (DILSHAN)", "state": "alert",
                    "detail": f"{said} {f'Runners {names}' if names else 'The runners'} are still paused by the "
                              "battery guard; start them by hand if this stays."}
        return {"name": "Power (DILSHAN)", "state": "ok" if isinstance(last, dict) else "info", "detail": said}
    paused = " Runners are paused so sleep doesn't cut jobs off." if battery.get("paused_by") == "battery" else ""
    return {"name": "Power (DILSHAN)", "state": "alert",
            "detail": f"On battery {last.get('pct')}%. Plug it in, or it sleeps and the office stops.{paused}"}


def private_row(reports: dict, now: float) -> dict:
    """PRIVATE's runner pause (#1665), from the report its beat carries (private_report.py): `PRIVATE: running`,
    `PRIVATE: paused (in use) since 11:55am` or `PRIVATE: paused (low memory) since ...`."""
    r = reports.get("PRIVATE")
    if not isinstance(r, dict):
        return {"name": "Runner pause (PRIVATE)", "state": "ok", "detail": "PRIVATE: no pause report."}
    if not private_report.fresh(r, now):
        return {"name": "Runner pause (PRIVATE)", "state": "ok",
                "detail": "PRIVATE: no pause report for 15 minutes, so its offline alarms count as usual."}
    since = private_report.epoch(r.get("since"))
    at = f" since {private_report.clock(since)}" if since is not None else ""
    state, reason = r.get("state"), r.get("reason")
    if state in private_report.PLANNED and reason in ("in use", "low memory"):
        detail = f"PRIVATE: paused ({reason}){at}" + (", running jobs finishing" if state == "draining" else "")
    elif state in private_report.PLANNED:
        detail = f"PRIVATE: restarting with fewer jobs at once (activity unknown){at}"
    else:
        detail = "PRIVATE: running"
    return {"name": "Runner pause (PRIVATE)", "state": "ok", "detail": detail + "."}


CUT_OFF_ALERT = 5  # a hand-cancelled run counts too, so one or two do not turn the page red for a day


def cut_off_row(count) -> dict:
    """Jobs cut off mid-way in the last 24 hours (#1617), from the digest's count. 0 shows as 0; no count is unknown."""
    if not isinstance(count, int) or isinstance(count, bool):
        return {"name": "Jobs cut off mid-way", "state": "ok", "detail": "Unknown: the digest could not count them."}
    return {"name": "Jobs cut off mid-way", "state": "alert" if count >= CUT_OFF_ALERT else "ok",
            "detail": f"Jobs cut off mid-way: {count} in the last 24 hours."
            + (" Their usage is lost. Check the runners and light mode." if count >= CUT_OFF_ALERT else
               " (A few can be hand-cancelled runs.)" if count else "")}
