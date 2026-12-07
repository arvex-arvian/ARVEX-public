"""One way to send an office push to Dilshan's phone (#2306): tapping it opens the office thread, and it is logged.

Every office sender (notify.py, heartbeat.py, office_alarm_push.py, usage_watch.py, platform_safety.py) goes through
here, so the thread link is read in one place: `ARVEX_OFFICE_THREAD_URL` (config.d/060-alerts-office.env), from the
environment or else ARVEX's `.env`. Blank or not an https link = no Click header; the push still goes out.

Each push that went out adds one line to `C:\\gitea\\log\\ntfy-sent.log` (local time, sender, title, message), so the
office thread can look up the alert Dilshan asks about: the iPhone app can't paste it into the thread. The log never
holds the topic, the token or the link. If the log can't be written (another PC, no C:\\gitea\\log), only the line is
lost. Sits next to state_file.py and notify.py, and is copied with them to C:\\gitea\\office-tools and PRIVATE.
"""
from __future__ import annotations

import os
import pathlib
import re
import time
import urllib.request

SETTING = "ARVEX_OFFICE_THREAD_URL"
ENV_FILE = pathlib.Path(__file__).resolve().parents[2] / ".env"  # ARVEX's .env, when run from the repo clone
SENT_LOG = pathlib.Path(r"C:\gitea\log") / "ntfy-sent.log"  # on Linux this folder never exists: nothing is written
MAX_LOGGED = 500  # characters of the message kept per line
_URL = re.compile(r"https://[!-~]+")  # one printable line, nothing a header could be split with


def thread_url(env_file: pathlib.Path | str | None = None) -> str:
    """The office thread link, or "" when it isn't set or isn't a plain https link."""
    url = os.environ.get(SETTING, "").strip()
    if not url:
        path = pathlib.Path(env_file) if env_file else ENV_FILE
        try:
            m = re.search(rf"^{SETTING}=(.*)$", path.read_text(encoding="utf-8"), re.M)
        except (OSError, UnicodeError):
            m = None
        url = m[1].strip() if m else ""
    return url if _URL.fullmatch(url) else ""


def headers(title: str, priority: str = "default", click: str = "") -> dict[str, str]:
    """ntfy headers. The title goes as UTF-8 bytes in a latin-1 string, so emoji arrive intact."""
    out = {"Title": title.encode("utf-8").decode("latin-1"), "Priority": priority}
    if click:
        out["Click"] = click
    return out


def log_sent(sender: str, title: str, message: str, secrets: tuple[str, ...] = ()) -> bool:
    """Add one line for a push that went out. Never raises: a lost line must not stop or repeat a push."""
    text = " / ".join(line.strip() for line in message.splitlines() if line.strip())[:MAX_LOGGED]
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {sender} | {' '.join(title.split())} | {text}"
    for secret in secrets:
        if secret:
            line = line.replace(secret, "***")
    try:
        if not SENT_LOG.parent.is_dir():  # never creates the folder: elsewhere (Linux CI, PRIVATE) no file appears
            return False
        with SENT_LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        return False
    return True


def send(topic: str, title: str, message: str, sender: str, priority: str = "default", timeout: float = 20,
         env_file: pathlib.Path | str | None = None) -> None:
    """POST one push to ntfy.sh. Raises what urlopen raises (OSError, HTTPException), so callers keep their handling."""
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=message.encode("utf-8"), method="POST",
                                 headers=headers(title, priority, thread_url(env_file)))
    urllib.request.urlopen(req, timeout=timeout).close()
    log_sent(sender, title, message, (topic,))
