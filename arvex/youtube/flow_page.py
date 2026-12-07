"""What the Flow driver may look at and press (#1109), moved out of `flow_driver.py` (#1768).

The selector table, the payment, human-check and failure words, the Flow URL check, and `FlowPageGuards`: the
guards every page step of `PlaywrightFlowDriver` goes through (reading, pressing, the clips folder and
its one start image).
`flow_driver.py` imports every name back, so `from arvex.youtube.flow_driver import X` keeps working.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .flow import (
    FlowClipFailed,
    FlowHumanCheck,
    FlowPageChanged,
    FlowPaidDialog,
    FlowSignedOut,
)

FLOW_URL = "https://labs.google/fx/tools/flow"
FLOW_HOST = "labs.google"
_FLOW_PATH = re.compile(r"^/fx(?:/[a-z]{2}(?:-[a-zA-Z]{2})?)?/tools/flow(?:/|$)")
ACTION_MS = 5000
NAV_MS = 20000
POLL_SECONDS = 5.0
DOWNLOAD_SECONDS = 30.0

# One table for everything that depends on Flow's page. UNVERIFIED against the live site: fix here when it moves.
SEL = {
    "credits": "text=/\\d[\\d,]*\\s+(?:ai\\s+)?credits?/i",
    "cost": "[role=button][aria-label*=Generate i], button:has-text('Generate')",
    "prompt": "textarea",
    "mode_frames": "text=/frames to video/i",
    "mode_text": "text=/text to video/i",
    "settings": "button[aria-label*=settings i]",
    "model_lite": "text=/veo 3\\.1\\s*-?\\s*lite/i",
    "seconds_8": "text=/^\\s*8\\s*s(ec(onds?)?)?\\s*$/i",
    "ratio_916": "text=/9:16/",
    "outputs_1": "text=/^\\s*1\\s*(output|video)?s?\\s*$/i",
    "file_input": "input[type=file]",
    "generate": "button:has-text('Generate')",
    "video": "video",
    "download": "button[aria-label*=download i], button:has-text('Download')",
    "download_720": "text=/720p/i",
    "signin": "a[href*='accounts.google.com'], text=/^\\s*sign in\\s*$/i",
    "dialog": "[role=dialog], [role=alertdialog], dialog[open]",
    "body": "body",
}
# What a button may be called before ARVEX presses it; anything with these words in it is never pressed.
PAID_WORDS = re.compile(r"\b(buy|upgrade|subscribe|subscription|add credits?|top ?up|purchase|payment|checkout|"
                        r"pay now|get more credits|ai (pro|ultra) plan)\b", re.IGNORECASE)
HUMAN_WORDS = re.compile(r"unusual (traffic|activity)|verify (that )?you(?:'|’)?re (a )?human|captcha|"
                         r"i(?:'|’)?m not a robot", re.IGNORECASE)
FAIL_WORDS = re.compile(r"couldn(?:'|’)?t generate|generation failed|something went wrong|failed to generate|"
                        r"try again|violat|not able to generate", re.IGNORECASE)
NUMBER = re.compile(r"(\d[\d,]*)")
# Buttons the driver may press, by their SEL key. Nothing else is ever clicked.
PRESSABLE = frozenset({"mode_frames", "mode_text", "settings", "model_lite", "seconds_8", "ratio_916",
                       "outputs_1", "generate", "download", "download_720"})


def flow_url_ok(url: str) -> bool:
    """True for https on labs.google under the Flow tool's path. Nothing else is a Flow page."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == FLOW_HOST and bool(_FLOW_PATH.match(parts.path))


class FlowPageGuards:
    """The guards of `PlaywrightFlowDriver`: the page it holds in `_page`, read and pressed only through these."""

    _page: Any

    # --- guards ---

    def _need_page(self) -> Any:
        if self._page is None or self._page.is_closed():
            raise FlowPageChanged("no Flow page open")
        return self._page

    async def _check(self) -> Any:
        """The page, only while it is Flow, signed in, and showing no payment dialog or human check."""
        page = self._need_page()
        url = page.url
        host = (urlsplit(url).hostname or "") if isinstance(url, str) else ""
        if host.endswith("accounts.google.com"):
            raise FlowSignedOut("Google sign-in page")
        if not flow_url_ok(url):
            raise FlowPageChanged("left the Flow pages")
        for text in await self._texts(page, "dialog"):
            if PAID_WORDS.search(text):
                raise FlowPaidDialog("a dialog mentions payment")
        body = await self._text(page, "body")
        if HUMAN_WORDS.search(body):
            raise FlowHumanCheck("human check")
        return page

    @staticmethod
    async def _texts(page: Any, key: str) -> list[str]:
        try:
            return [str(t) for t in await page.locator(SEL[key]).all_inner_texts()]
        except Exception as exc:
            raise FlowPageChanged(f"can't read {key}") from exc

    @staticmethod
    async def _text(page: Any, key: str) -> str:
        try:
            return str(await page.locator(SEL[key]).first.inner_text(timeout=ACTION_MS))
        except Exception as exc:
            raise FlowPageChanged(f"can't read {key}") from exc

    async def _press(self, key: str) -> None:
        """Click the SEL[key] button: only the listed keys, and not one whose own text mentions payment."""
        if key not in PRESSABLE:
            raise FlowPageChanged("not a button ARVEX may press")
        page = await self._check()
        target = page.locator(SEL[key]).first
        try:
            label = str(await target.inner_text(timeout=ACTION_MS)) + " " + str(
                await target.get_attribute("aria-label", timeout=ACTION_MS) or "")
        except Exception as exc:
            raise FlowPageChanged(f"can't find {key}") from exc
        if PAID_WORDS.search(label):
            raise FlowPaidDialog(f"{key} mentions payment")
        try:
            await target.click(timeout=ACTION_MS)
        except Exception as exc:
            raise FlowPageChanged(f"can't press {key}") from exc

    @staticmethod
    def _clips_dir(out: Path) -> Path:
        clips = Path(out).parent
        if clips.name != "clips" or Path(out).suffix != ".mp4":
            raise FlowClipFailed("clips are saved inside the Short's clips folder only")
        return clips

    async def _attach(self, page: Any, clips: Path, image: Path) -> None:
        """Set the one file input, to a PNG that is directly inside `clips` (resolved, so a link can't point out)."""
        try:
            real = Path(image).resolve(strict=True)
        except OSError as exc:
            raise FlowClipFailed("the start frame is missing") from exc
        if real.parent != clips.resolve() or real.suffix.lower() != ".png" or Path(image).is_symlink():
            raise FlowClipFailed("the start frame isn't inside the clips folder")
        await self._check()
        try:
            await page.locator(SEL["file_input"]).first.set_input_files(str(real), timeout=ACTION_MS)
        except Exception as exc:
            raise FlowPageChanged("can't set the start image") from exc

    async def _press_if_shown(self, page: Any, key: str) -> None:
        if await page.locator(SEL[key]).count():
            await self._press(key)
