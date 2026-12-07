"""The upload step's names, errors and the `Upload` body (#845), moved out of `upload.py` (#1766).

`privacyStatus` is always `private`, with `publishAt` set, and `containsSyntheticMedia` is always True. The upload
endpoint itself stays in `upload.py`, the only module that talks to it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from .plan import ShortFolder

VIDEO = "short.mp4"
OK_REF = "short:"  # + the Short's folder name: the autopilot's "upload the new Short" OK item (#976)
NOT_APPROVED = "it isn't approved, or it changed after you approved it, so review it again"
NOT_THAT_VIDEO = "the video isn't the exact one you approved, so review it again"
TOO_SOON = "its time to go public is too close now, so try again and I'll pick a new time"
UPLOADED = "uploaded.json"
UPLOADED_LOG = "uploaded.jsonl"
UPLOADING = "uploading.json"  # the resumable session of an upload that has started
SCOPE = "https://www.googleapis.com/auth/youtube.upload"
CATEGORY_EDUCATION = "27"
MAX_BYTES = 256 * 1024 * 1024  # a 60 s 1080x1920 Short is far below this
TITLE_MAX = 100  # YouTube's limit
DESCRIPTION_MAX = 4900  # under YouTube's 5000
DEFAULT_PUBLISH_TIME = time(18, 0)
LEAD_TIME = timedelta(hours=1)  # the earliest a Short goes public after upload
AI_NOTE = "Made with AI help: the script, the voice and the edit. Checked and approved by a person before upload."

# (method, url, headers, body) -> (status, headers, json body). Body is bytes or a dict sent as JSON.
Http = Callable[[str, str, dict, bytes | dict], Awaitable[tuple[int, dict, dict]]]


class UploadError(Exception):
    """Nothing was uploaded, or YouTube didn't confirm it. The message is short and safe to say aloud."""


class NoTimeZone(UploadError):
    """A channel Short's Melbourne slot can't be worked out on this PC, so nothing is uploaded."""


@dataclass(frozen=True)
class Upload:
    folder: ShortFolder
    title: str
    description: str
    publish_at: datetime  # aware
    channel: str | None = None  # a channel id from script.json (#1054); None for a plain Short
    slot: str | None = None  # Revo's A/B slot, else None

    def body(self) -> dict:
        return {
            "snippet": {"title": self.title, "description": self.description, "categoryId": CATEGORY_EDUCATION,
                        "tags": ["Shorts", "AI tips"]},
            "status": {"privacyStatus": "private",
                       "publishAt": self.publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True,
                       "embeddable": True, "license": "youtube"},
        }


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _clean(text: object, limit: int) -> str:
    text = " ".join(str(text or "").replace("<", "").replace(">", "").split())  # YouTube refuses < and >
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
