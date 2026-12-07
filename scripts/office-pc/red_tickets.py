"""Red tickets (#1515): every red on the health page gets one Gitea ticket, so it is fixed and does not come back.

Plain script, no Claude, run by the Delivery Lead each round, after the guards.

- One open ticket per cause. A cause is a stable key, for example `digest:sent_back` or `runner:offline:DILSHAN-3`.
  While its ticket is open, nothing new is filed, however long the red lasts.
- Known causes point at the ticket that already covers them (KNOWN), so no duplicate is filed.
- When a cause went green and then turns red again after its ticket was closed, a new ticket is filed that names
  the old one ("came back after #N"). That is the sign the first fix treated the symptom, not the cause.
  A ticket that closes while its cause never went green (the fix isn't live yet, or code can't clear it) is logged
  once and nothing new is filed.
- Each ticket asks for two things: fix it, and change the root cause or add a check so the same red can't return.
- New tickets get `mistake` and `office-queue`, and the milestone "Office wiring" when it exists, so the office
  robot's label counts and the office can start them without Dilshan (#1517). From a cause's second comeback on,
  the ticket gets no `office-queue`: it waits for Dilshan instead of another paid build.
- A cause no office build can clear (NO_QUEUE: `digest:dry`, the queue running dry while the hourly top-up's word on
  it is missing) never gets `office-queue` (#1763): queued, it started a paid build that couldn't fix it, the red
  stayed, and the loop went round again. Only Dilshan can pick more work, so the ticket waits for him.

At most 3 new tickets per round and 5 per day, so a bad hour can't flood the queue.
"""
from __future__ import annotations

import json
import pathlib
import time

DISK_STATE = pathlib.Path(r"C:\Users\dilsh\ARVEX\data\disk_guard.json")  # written by scripts/disk_guard.py
KNOWN = {"digest:never": 1517, "digest:sent_back": 1518, "digest:disk": 1528,
         "digest:audit": 1131}  # #1131 builds the audit; while it is open, a stale audit files nothing new
NO_QUEUE = {"digest:dry"}  # #1763: no office build can clear these; their tickets wait for Dilshan
# #1763: `digest:dry` once pointed at #1517 (closed; it fixed `never`, not `dry`). A state entry still holding that
# number would make the next dry queue file "came back after #1517", so it is dropped once.
STALE = {"digest:dry": 1517}
TITLES = {
    "digest:approved": "approved PRs wait over an hour to merge",
    "digest:sent_back": "sent-back PRs sit a day with no change",
    "digest:never": "tickets look queued but can never start",
    "digest:dry": "nothing queued can start",
    "digest:idle": "runner slots sit idle while PRs are open",
    "digest:fresh_limit": "sent-back PRs had every fresh fix round",
    "digest:slow": "a Delivery Lead round took over 10 minutes",
    "digest:disk": "the office PC's disk is nearly full",
    "digest:audit": "the security audit has not run in 3 days",
    "claude_app": "the Claude app on DILSHAN was closed or stuck",
}
MAX_NEW = 3
MAX_DAY = 5
QUEUE_COMEBACKS = 2  # from this many comebacks on, a cause's ticket is left to Dilshan, not queued
RECHECK = 3600
MILESTONE = "Office wiring"


def all_labels(call) -> dict[str, int]:
    """Every label's id. Gitea gives 50 a page, so read until a short page (20 pages at most)."""
    out: dict[str, int] = {}
    for page in range(1, 21):
        batch = call("GET", f"/labels?limit=50&page={page}")
        out.update({lb["name"]: lb["id"] for lb in batch})
        if len(batch) < 50:
            break
    return out


def disk_low(path: pathlib.Path | None = None) -> bool:
    """ARVEX's disk guard (#1529) says C: is low. False when its state file isn't there or can't be read."""
    try:
        return bool(json.loads((path or DISK_STATE).read_text(encoding="utf-8")).get("low"))
    except (OSError, ValueError):
        return False


def causes(state: dict, now: float, disk: bool | None = None) -> dict[str, str]:
    """What is red right now: {cause key: one plain line}."""
    out = {f"digest:{k}": text for k, text in ((state.get("digest") or {}).get("found") or {}).items()
           if k not in ("paused", "empty")}  # a pause has its burn-guard ticket, an empty queue its ask (#1763)
    for key in state.get("runner_now") or []:  # what the runner guard saw this round
        why = (state.get("runner_why") or {}).get(key)  # a broken runner's push with what its logs say (#2349)
        out[f"runner:{key}"] = f"Runner guard: {key}." + (f" {why}" if why else "")
    app = state.get("claude_app") or {}
    if app.get("told_gave_up"):  # one line per alarm, so the ticket says which fired (#1539); same key either way
        out["claude_app"] = "The Claude app on DILSHAN won't stay open after 3 starts in an hour."
    elif app.get("told_down"):
        out["claude_app"] = "The Claude app on DILSHAN was closed, so the guard started it again."
    elif app.get("told_quiet"):
        out["claude_app"] = "The Claude app on DILSHAN is open but its Remote Control log went silent for 75 minutes."
    if disk_low() if disk is None else disk:
        out["digest:disk"] = "The office PC's disk is low on space (ARVEX's disk guard)."
    return out


def title_of(key: str) -> str:
    return "Red guard: " + TITLES.get(key, key.replace("runner:", "runner "))


def body_of(key: str, text: str, now: float, before: int | None) -> str:
    when = time.strftime("%a %d %b, %I:%M%p", time.localtime(now))
    lines = [f"The office health page turned red at {when} (Melbourne).", "", f"What it saw: {text}", "",
             f"Cause key: `{key}`", ""]
    if before:
        lines += [f"**This came back after #{before} was closed.** The first fix did not remove the cause. "
                  "Read that ticket first and say what it missed.", ""]
    if key in NO_QUEUE:
        lines += ["No office build can clear this one, so it is not queued: it waits for Dilshan to pick more work "
                  "(#1763).", ""]
    lines += ["Done when both are true:",
              "1. It is green again on the health page.",
              "2. The root cause is changed, or a new check is added, so the same red can't come back. "
              "Say which in the PR."]
    return "\n".join(lines)


def file_one(call, key: str, text: str, entry: dict, now: float) -> int | None:
    """File the ticket for `key`, or adopt an open one with the same title. The new ticket's number, or None."""
    title = title_of(key)
    same = [i for i in call("GET", "/issues?state=open&type=issues&labels=mistake&limit=50")
            if i["title"] == title]
    if same:
        comebacks = entry.get("comebacks", 0)
        entry.clear()
        entry.update(number=same[0]["number"], checked=now, comebacks=comebacks)
        return None
    before = entry.get("number") if "cleared" in entry else None
    comebacks = entry.get("comebacks", 0) + (1 if before else 0)
    # Gitea gives at most 50 labels a page and the repo has more, so read pages until a short one.
    labels = all_labels(call)
    milestones = {m["title"]: m["id"] for m in call("GET", "/milestones?state=open&limit=50")}
    queue = comebacks < QUEUE_COMEBACKS and key not in NO_QUEUE
    wanted = ("mistake", "office-queue") if queue else ("mistake",)
    new = {"title": title, "body": body_of(key, text, now, before),
           "labels": [labels[n] for n in wanted if n in labels]}
    if MILESTONE in milestones:
        new["milestone"] = milestones[MILESTONE]
    issue = call("POST", "/issues", new)
    entry.clear()
    entry.update(number=issue["number"], checked=now, comebacks=comebacks)
    return issue["number"]


def check(call, log, state: dict, now: float | None = None) -> list[int]:
    now = time.time() if now is None else now
    st = state.setdefault("red_tickets", {})
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    day = state.setdefault("red_tickets_day", {})
    if day.get("date") != today:
        day.clear()
        day.update(date=today, made=0)
    try:  # #1763: an empty queue gets one waiting-on-dilshan ask, not a Red guard ticket
        import queue_empty

        queue_empty.ask(call, log, state, now)
    except Exception as err:  # noqa: BLE001 - the reds still get their tickets
        log(f"queue empty ask skipped: {type(err).__name__}")
    for key, old in STALE.items():
        if (st.get(key) or {}).get("number") == old:
            st.pop(key)
    red = causes(state, now)
    for key, entry in st.items():  # green now: remember when, so a later red is a real comeback
        if key not in red and entry.get("number") and "cleared" not in entry:
            entry["cleared"] = now
    made = []
    for key, text in sorted(red.items()):
        entry = st.setdefault(key, {})
        number = entry.get("number") or KNOWN.get(key)
        try:
            if number:
                came_back = "cleared" in entry
                if not came_back and now - entry.get("checked", 0) < RECHECK:
                    continue
                is_open = (call("GET", f"/issues/{number}") or {}).get("state") == "open"
                entry.update(number=number, checked=now)
                if is_open:
                    entry.pop("cleared", None)  # its open ticket still covers it
                    continue
                if not came_back:  # closed, but the red never went away: not a comeback, so no new paid build
                    if not entry.get("told_closed"):
                        entry["told_closed"] = True
                        log(f"red ticket #{number} is closed but {key} never went green; nothing new filed")
                    continue
            if len(made) >= MAX_NEW:
                break
            if day["made"] >= MAX_DAY:
                if not day.get("told"):
                    day["told"] = True
                    log(f"red tickets: {MAX_DAY} filed today, no more until tomorrow")
                break
            new = file_one(call, key, text, entry, now)
        except Exception as err:  # noqa: BLE001 - one bad cause must not stop the others
            log(f"red tickets skipped for {key}: {type(err).__name__}")
            continue
        if new:
            before = number if number != new else None
            made.append(new)
            day["made"] += 1
            log(f"RED TICKET #{new} filed for {key}" + (f" (came back after #{before})" if before else ""))
    return made
