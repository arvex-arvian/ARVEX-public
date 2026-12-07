"""The ntfy channel: urgent alerts with a Got it button, and the ack topic poll."""

from __future__ import annotations

import json
import logging
import re
from urllib.parse import quote, urlparse

from .channels_http import _HttpChannel
from .policy import Urgency

log = logging.getLogger("arvex.notify.channels")  # one logger name for the channels, as before the split

_TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_ACK_BASE = 60  # "<topic>-ack" must fit ntfy's 64 characters
URGENT_BODY = 200  # characters of an urgent alert; the text stays on the ntfy server for hours
SHORT_TOPIC = 20  # shorter ntfy.sh topics are easy to guess


class NtfyChannel(_HttpChannel):
    name = "ntfy"

    def __init__(self, topic: str, base_url: str = "https://ntfy.sh", token: str = "", session_factory=None,
                 dry_run: bool = False, click: str = "") -> None:
        super().__init__(session_factory, dry_run)
        self._topic = topic
        self._click = click  # a link the alert opens when tapped (the office thread, #2306); "" = none
        self._base_url = (base_url or "https://ntfy.sh").rstrip("/")
        self._token = token
        self._valid = self._check()
        # "<topic>-ack" must fit ntfy's 64 characters, or there is no Got it button (repeats still run)
        self.ack_ready = self._valid and len(self._topic) <= MAX_ACK_BASE

    def _check(self) -> bool:
        """Only a plain topic name and an https URL (http only for this PC) are used; otherwise off."""
        if not self._topic:
            return False
        if not _TOPIC.match(self._topic):
            log.warning("ARVEX_NTFY_TOPIC may only use letters, digits, - and _ (up to 64); ntfy is off.")
            return False
        if "\r" in self._token or "\n" in self._token:
            log.warning("ARVEX_NTFY_TOKEN must be one line; ntfy is off.")
            return False
        url = urlparse(self._base_url)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if url.scheme != "https" and not (url.scheme == "http" and local):
            log.warning("ARVEX_NTFY_URL must start with https:// (http:// only for localhost); ntfy is off.")
            return False
        if len(self._topic) < SHORT_TOPIC and url.hostname == "ntfy.sh":
            log.warning("The ntfy topic is short, so others on ntfy.sh could guess it and read your alerts. "
                        "Use a long random topic.")
        return True

    @property
    def configured(self) -> bool:
        return self._valid

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    async def send(self, text: str, urgency: Urgency, alert_id: str = "", attempt: int = 0, total: int = 0) -> bool:
        """One alert. `alert_id` (urgent only) adds a Got it button that posts the id to the ack topic."""
        urgent = urgency is Urgency.URGENT
        if urgent:
            text = text[:URGENT_BODY]
        if self.dry_run:
            where = f" ({attempt}/{total})" if attempt else ""
            log.info("dry run: would send %d characters via %s%s", len(text), self.name, where)
            return True
        topic = quote(self._topic, safe="")
        headers = {"Title": "ARVEX alert" if urgent else "ARVEX", "Priority": "urgent" if urgent else "default",
                   **self._auth()}
        if self._click:
            headers["Click"] = self._click
        if urgent and alert_id and self.ack_ready:
            headers["Actions"] = (f"http, Got it, {self._base_url}/{topic}-ack, method=POST, "
                                  f"body={alert_id}, clear=true")
        try:
            async with self._get_session().post(f"{self._base_url}/{topic}",
                                                data=text.encode("utf-8"), headers=headers) as resp:
                if 200 <= resp.status < 300:
                    return True
                log.warning("ntfy failed: HTTP %s", resp.status)
        except Exception as exc:
            log.warning("ntfy failed: %s", type(exc).__name__)
        return False

    async def acknowledged(self, alert_id: str, since: int) -> bool:
        """One poll of the ack topic: True if a message whose text is `alert_id` arrived. False on any error."""
        if self.dry_run or not self.ack_ready or not alert_id:
            return False
        url = f"{self._base_url}/{quote(self._topic, safe='')}-ack/json?poll=1&since={int(since)}"
        try:
            async with self._get_session().get(url, headers=self._auth()) as resp:
                if not 200 <= resp.status < 300:
                    log.warning("ntfy poll failed: HTTP %s", resp.status)
                    return False
                body = await resp.text()
        except Exception as exc:
            log.warning("ntfy poll failed: %s", type(exc).__name__)
            return False
        for line in body.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("event") == "message" and event.get("message") == alert_id:
                return True
        return False
