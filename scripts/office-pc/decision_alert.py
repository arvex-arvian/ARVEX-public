"""Decision alert (#2335): a push that asks Dilshan to decide something, question first, then numbered options.

Usage: decision_alert.py --question "Merge #123 now?" --option "Yes" --option "Wait" [--urgent]
       decision_alert.py --flush   (sends alerts held for quiet hours once they end; run it every 15 min)

Goes out through office_push.send, so tapping it opens the office thread and it is in ntfy-sent.log (#2306).
--urgent is ntfy priority 5, the free "rings like a call" route; without it priority 4. In the 15-minute reminder
rule's quiet hours (11pm to 7am on the PC's clock, as ask_reminder.py and test_checklist.py) a normal alert is held
until 7am and an urgent one goes out at priority 3, so the phone never rings at night.
The same question is pushed at most once per 15 minutes and reminded once ("Reminder: ..."), so 2 pushes at most;
on top of that at most PER_HOUR / PER_DAY decision alerts go out. A held alert older than a day is dropped, and at
most PER_DAY wait. One run at a time (a lock file), so a --flush and a caller never send the same alert twice.
Free only: no ntfy phone calls, no paid numbers.
The topic and the thread link are never printed or logged. Runbook: docs/office-runbook.d/086-decision-alert.md.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import pathlib
import re
import sys
import time
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import office_push  # noqa: E402 - sits next to this file, in C:\gitea\office-tools too
import state_file  # noqa: E402

ENV_FILE = pathlib.Path(r"C:\Users\dilsh\ARVEX\.env")  # as in notify.py
STATE = office_push.SENT_LOG.parent / "decision-alert-state.json"  # next to the push log
LOG = office_push.SENT_LOG.parent / "decision-alert.log"
LOCK = office_push.SENT_LOG.parent / "decision-alert.lock"
WAKE, SLEEP = 7, 23  # the 15-minute reminder rule's quiet hours: 11pm to 7am local time
LOCK_WAIT, LOCK_STALE = 150, 600  # seconds: a run waits for another (7 pushes of 20s), a left-over lock is broken
GAP = 15 * 60  # the 15-minute reminder rule
MAX_PER_QUESTION = 2  # the push and one reminder
PER_HOUR, PER_DAY = 6, 20  # all decision alerts together, so a loop can't flood the phone
KEEP = 24 * 3600  # a question's record is dropped a day after its last push
MAX_QUESTION, MAX_OPTION, MAX_OPTIONS = 120, 60, 6
URGENT, HIGH, QUIET_URGENT = "5", "4", "3"  # ntfy priorities: max, high, default


def log(msg: str) -> None:
    try:
        print(msg)
    except (ValueError, OSError):  # a cp1252 or closed stdout must not stop the run before the state is saved
        pass
    try:
        if LOG.parent.is_dir():  # never creates the folder: elsewhere only the printed line remains
            with LOG.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def one_line(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def body(question: str, options: list[str], reminder: bool = False) -> str:
    first = ("Reminder: " if reminder else "") + one_line(question, MAX_QUESTION)
    return "\n".join([first, *(f"{n}. {one_line(o, MAX_OPTION)}" for n, o in enumerate(options, 1))])


def night(now: float) -> bool:
    """True from 11pm to 7am on the PC's clock, the quiet hours of the 15-minute reminder rule."""
    return not WAKE <= datetime.fromtimestamp(now).hour < SLEEP


@contextlib.contextmanager
def locked():
    """Yield True while this run holds LOCK, False when another run kept it past LOCK_WAIT."""
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            os.close(os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - LOCK.stat().st_mtime > LOCK_STALE:  # a run that died holding it
                    LOCK.unlink()
                    continue
            if time.monotonic() >= end:
                yield False
                return
            time.sleep(0.5)
        except OSError:  # no C:\gitea\log (another PC): no scheduled --flush shares the state there
            yield True
            return
    try:
        yield True
    finally:
        with contextlib.suppress(OSError):
            LOCK.unlink()


def topic() -> str:
    """ARVEX_NTFY_TOPIC from the environment or ARVEX's .env, as notify.py reads it; "" when there is none."""
    value = os.environ.get("ARVEX_NTFY_TOPIC", "").strip()
    if not value:
        try:
            m = re.search(r"^ARVEX_NTFY_TOPIC=(.*)$", ENV_FILE.read_text(encoding="utf-8"), re.M)
        except (OSError, UnicodeError):
            m = None
        value = m[1].strip() if m else ""
    return value if re.fullmatch(r"[A-Za-z0-9_-]{6,}", value) else ""


def _push(state: dict, question: str, entry: dict, priority: str, now: float, send) -> bool:
    """Send one alert for `question` if the caps allow it; record it in `state`. True when it went out."""
    every = [t for e in state.get("questions", {}).values() for t in e.get("sent", [])]
    if sum(now - t < 3600 for t in every) >= PER_HOUR or sum(now - t < 86400 for t in every) >= PER_DAY:
        log(f"decision alert not sent: over {PER_HOUR} an hour or {PER_DAY} a day")
        return False
    reminder = bool(entry.get("sent"))
    try:
        send(f"Decision needed{' (urgent)' if priority == URGENT else ''}",
             body(question, entry["options"], reminder), priority)
    except Exception as err:  # noqa: BLE001 - only the type: a URL error could carry the topic
        log(f"decision alert not sent: ntfy failed ({type(err).__name__})")
        return False
    entry.setdefault("sent", []).append(now)
    entry.pop("held", None)
    log(f"decision alert {'reminder ' if reminder else ''}sent (priority {priority}): {one_line(question, 80)}")
    return True


def run(question: str | None, options: list[str], urgent: bool, send, now: float | None = None) -> None:
    """One call, one run at a time: see `_run`."""
    with locked() as ok:
        if ok:
            _run(question, options, urgent, send, time.time() if now is None else now)
        else:
            log(f"decision alert not sent: another run kept the lock over {LOCK_WAIT}s")


def _run(question: str | None, options: list[str], urgent: bool, send, now: float) -> None:
    """Flush held alerts if quiet hours are over, then handle `question` (None with --flush)."""
    is_quiet = night(now)
    state = state_file.load(STATE, log)
    questions = state.setdefault("questions", {})
    for key, e in list(questions.items()):
        if now - max([*e.get("sent", []), e.get("held") or 0]) > KEEP:  # also one held a day and never sent
            if e.get("held"):
                log(f"decision alert dropped: held over a day: {one_line(key, 80)}")
            del questions[key]
    if not is_quiet:
        for key, entry in list(questions.items()):
            if entry.get("held") and key != question:
                _push(state, key, entry, URGENT if entry.get("urgent") else HIGH, now, send)
    if question is not None:
        entry = questions.setdefault(question, {})
        entry["options"], entry["urgent"] = options, urgent
        sent = entry.get("sent", [])
        if len(sent) >= MAX_PER_QUESTION:
            log("decision alert skipped: already sent and reminded once")
        elif sent and now - sent[-1] < GAP:
            log(f"decision alert skipped: sent {int((now - sent[-1]) // 60)} min ago, reminders wait 15 min")
        elif is_quiet and not urgent:
            if not entry.get("held") and sum(bool(e.get("held")) for e in questions.values()) >= PER_DAY:
                log(f"decision alert not held: {PER_DAY} already wait for 7am")
            else:
                entry["held"] = entry.get("held") or now
                log("decision alert held: quiet hours")
        else:
            _push(state, question, entry, QUIET_URGENT if is_quiet else URGENT if urgent else HIGH, now, send)
    state_file.save(STATE, state, log)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Push a decision to Dilshan's phone (ntfy, free).")
    p.add_argument("--question")
    p.add_argument("--option", action="append", default=[])
    p.add_argument("--urgent", action="store_true", help="ntfy max priority: rings like a call (outside quiet hours)")
    p.add_argument("--flush", action="store_true", help="only send alerts held for quiet hours")
    args = p.parse_args(argv)
    if not args.flush and (not (args.question or "").strip() or not args.option):
        p.error("--question and at least one --option are needed (or --flush)")
    if len(args.option) > MAX_OPTIONS:
        p.error(f"at most {MAX_OPTIONS} options")
    name = topic()
    if not name:
        log("decision alert not sent: no ntfy topic found")
        return 1

    def send(title: str, message: str, priority: str) -> None:
        office_push.send(name, title, message, "decision_alert", priority, env_file=ENV_FILE)

    question = None if args.flush else one_line(args.question, MAX_QUESTION)
    run(question, args.option, args.urgent, send)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
