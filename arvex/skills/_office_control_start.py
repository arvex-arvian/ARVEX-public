"""`office_control`'s "start working" (#1012): queue the open earning tickets, then resume the office."""

from __future__ import annotations

import asyncio
import logging

from ..watch.gitea import GiteaError
from ._office_control_labels import (
    ALARM_LINE,
    BUSY,
    EARNING,
    EARNING_MILESTONE,
    EARNING_PAGES,
    HELD,
    MAX_QUEUE,
    PAGE,
    PRIORITY,
    QUEUE,
    _names,
    _tickets,
)

log = logging.getLogger("arvex.skills.office_control")  # the skill's own logger, as before the split


class OfficeStart:
    """`OfficeControlSkill`'s "start working". Uses its `_label_id`, `_unpause` and `_remember`."""

    async def _earning(self) -> list[dict]:
        """Open earning tickets, not PRs: milestone `Earning` or label `earning`, each once."""
        found: dict[int, dict] = {}
        for query in ({"milestones": EARNING_MILESTONE}, {"labels": EARNING}):
            for page in range(1, EARNING_PAGES + 1):
                batch = await self.client.call("GET", "/issues", {"state": "open", "type": "issues", "limit": PAGE,
                                                                  "page": page, **query}) or []
                for issue in batch:
                    if not isinstance(issue, dict) or not isinstance(issue.get("number"), int):
                        continue
                    milestone = str((issue.get("milestone") or {}).get("title") or "")
                    earning = EARNING in _names(issue) or milestone.casefold() == EARNING_MILESTONE.casefold()
                    if earning and issue.get("state", "open") == "open" and not issue.get("pull_request"):
                        found[issue["number"]] = issue
                if len(batch) < PAGE:
                    break
        return list(found.values())

    async def start(self) -> str:
        """ "Start working": `office-queue` on the open earning tickets, then resume the office if it is paused."""
        earning = await self._earning()
        if not earning:
            return "There are no open earning tickets."
        todo = sorted((i for i in earning if not _names(i) & HELD),
                      key=lambda i: (PRIORITY not in _names(i), i["number"]))  # priority: high first
        busy = sum(1 for i in earning if _names(i) & BUSY)
        batch, left = todo[:MAX_QUEUE], len(todo) - MAX_QUEUE
        queued = 0
        if batch:
            label = await self._label_id(QUEUE)
            results = await asyncio.gather(
                *(self.client.call("POST", f"/issues/{i['number']}/labels", body={"labels": [label]}) for i in batch),
                return_exceptions=True)
            errors = [r for r in results if isinstance(r, BaseException)]
            for error in errors:
                if not isinstance(error, GiteaError):
                    raise error
            queued = len(batch) - len(errors)
            log.info("Office: %d earning tickets queued by voice.", queued)
            await self._remember(i["number"] for i, r in zip(batch, results, strict=True)
                                 if not isinstance(r, BaseException))
            missing = sorted(i["number"] for i, r in zip(batch, results, strict=True)
                             if isinstance(r, GiteaError) and r.status == 404)  # gone since the search
            others = [e for e in errors if e.status != 404]
            if errors:
                if not queued:
                    if others:
                        raise others[0]  # nothing changed: the usual token or server line
                    return f"I can't find {_tickets(missing)}."
                line = f"I queued {queued} of {len(batch)} earning tickets"
                if others:
                    line += " before the office's server stopped answering"
                return line + (f"; I can't find {_tickets(missing)}." if missing else ".")
        head = f"Queued {queued} earning ticket{'s' if queued != 1 else ''}"
        if left > 0:
            head += f", the most I add at once; {left} more {'is' if left == 1 else 'are'} waiting"
        try:
            was_paused, alarm = await self._unpause()
        except GiteaError:
            if not queued:
                raise  # nothing changed: the usual token or server line
            return f"{head}, but I couldn't resume the office."
        alarm_line = f" {ALARM_LINE}" if alarm else ""
        if not queued:
            if was_paused:
                return "Nothing new to queue, but I've resumed the office." + alarm_line
            if busy:
                are = "s are" if busy != 1 else " is"
                return f"Nothing new to queue: {busy} earning ticket{are} already queued or being built."
            return "Nothing new to queue: the open earning tickets are blocked or waiting on you."
        if not was_paused:
            return f"{head}. The office is running."
        return (f"{head}. I've resumed the office." if left > 0 else f"{head} and resumed the office.") + alarm_line
