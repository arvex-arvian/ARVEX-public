"""The visible label on each of ARVEX's browser windows (#1035): "ARVEX: <task> · " at the front of the title.

A script that runs at the start of every page load (and a MutationObserver for single-page apps) keeps the
prefix on `document.title`, so the label survives navigation. It changes the window title only: no banner
in the page, so `READ_JS` never reads it and it can't cover the site. The label text is cut and cleaned here
and handed to the page as a JSON string, never pasted into the script as code.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

MAX_TASK = 40  # characters of the task shown in the title

_SCRIPT = r"""(() => {
  if (window !== window.top) return;
  window.__arvexLabel = PREFIX;
  const apply = () => {
    const bare = (document.title || '').replace(/^ARVEX: [^·]*· /, '');
    if (document.title !== window.__arvexLabel + bare) document.title = window.__arvexLabel + bare;
  };
  if (!window.__arvexWatch) {
    window.__arvexWatch = new MutationObserver(apply);
    window.__arvexWatch.observe(document, {childList: true, subtree: true, characterData: true});
  }
  apply();
})()"""


def label_text(task: str | None, site: str) -> str:
    """"ARVEX: <task> · ": the task cut to 40 characters, or the site's name when there is no task."""
    words = re.sub(r"[^\w\s.,'&+-]", " ", task or "")
    shown = " ".join(words.split())[:MAX_TASK].strip() or site
    return f"ARVEX: {shown} · "


def label_script(prefix: str) -> str:
    return _SCRIPT.replace("PREFIX", json.dumps(prefix))


async def set_label(page: Any, prefix: str) -> bool:
    """Put the label on `page` now and on every page it loads next. False (logged) if the page refused."""
    script = label_script(prefix)
    try:
        await page.add_init_script(script)
        await page.evaluate("() => " + script)
    except Exception as exc:  # a missing label is not worth stopping the window for
        log.warning("Couldn't label an ARVEX browser window (%s)", type(exc).__name__)
        return False
    return True
