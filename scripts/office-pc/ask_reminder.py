"""Ask reminder (#1485): one push an hour while anything waits on Dilshan.

Plain script, no Claude. Run hourly by the scheduled task "ARVEX ask reminder". Reads open tickets labelled
waiting-on-dilshan; if any has waited over an hour, sends ONE push listing the oldest three (ticket number and title
only), so he never has to remember an ask and a forgotten one can't sit for a day. Nothing is sent between 11pm and
7am unless the ticket also has priority: high. State (last push time) is kept in ask_reminder_state.json.
"""
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, r"C:\gitea\office-tools")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import state_file  # noqa: E402
from import_bundles import call  # noqa: E402

HERE = pathlib.Path(r"C:\gitea\office-tools")
STATE = HERE / "ask_reminder_state.json"
LOG = pathlib.Path(r"C:\gitea\log\ask-reminder.log")
GAP = 55 * 60


def log(msg):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%d %b %H:%M')} {msg}\n")


def push(title, msg):
    subprocess.run(["python", str(HERE / "notify.py"), "--title", title, msg], cwd=HERE, capture_output=True)


def waiting():
    out, page = [], 1
    while True:
        batch = call("GET", f"/issues?state=open&type=issues&labels=waiting-on-dilshan&limit=50&page={page}")
        out += batch
        if len(batch) < 50:
            return out
        page += 1


def main():
    state = state_file.load(STATE, log, push)  # #1647: a broken file must not stop the reminders
    if time.time() - state.get("last", 0) < GAP:
        return
    now = datetime.now(timezone.utc)
    night = not (7 <= datetime.now().hour < 23)
    asks = []
    for i in waiting():
        age_h = (now - datetime.fromisoformat(i["updated_at"].replace("Z", "+00:00"))).total_seconds() / 3600
        created_h = (now - datetime.fromisoformat(i["created_at"].replace("Z", "+00:00"))).total_seconds() / 3600
        high = any(lb["name"] == "priority: high" for lb in i["labels"])
        if created_h >= 1 and (high or not night):
            asks.append((created_h, i["number"], i["title"], age_h))
    if not asks:
        log("nothing waiting over an hour")
        return
    asks.sort(reverse=True)
    lines = [f"#{n} {t[:70]}" for _, n, t, _ in asks[:3]]
    more = f" (+{len(asks) - 3} more)" if len(asks) > 3 else ""
    msg = f"{len(asks)} thing(s) wait on you{more}: " + " | ".join(lines)
    push("Waiting on you", msg)
    state["last"] = time.time()
    state_file.save(STATE, state, log)
    log(msg)


if __name__ == "__main__":
    main()
