"""`office_control`'s actions on Gitea: pause, resume, status, the queue top-up, steer and queue one ticket."""

from __future__ import annotations

import asyncio
import logging

from ..watch.gitea import GiteaError
from ._office_control_labels import (
    ALARM,
    ALARM_LINE,
    AUTO_QUEUE,
    IN_PROGRESS,
    IN_REVIEW,
    LABEL_COLORS,
    MAX_READY_TARGET,
    OPS,
    PAGE,
    PAUSED,
    PRIORITY,
    QUEUE,
    READY_TARGET,
    SWEEP,
    _names,
)
from .office_status import building_names

log = logging.getLogger("arvex.skills.office_control")  # the skill's own logger, as before the split


class OfficeActions:
    """`OfficeControlSkill`'s actions. Each needs `self.client`; a ticket asked for is noted with `_remember`."""

    # -- the actions

    async def _issues(self, label: str) -> list[dict]:
        found = await self.client.call("GET", "/issues", {"state": "open", "type": "issues", "labels": label,
                                                          "limit": 50})
        return [i for i in found or [] if label in {lb.get("name") for lb in i.get("labels") or []}]

    async def _label_id(self, name: str) -> int:
        for label in await self.client.call("GET", "/labels", {"limit": 100}) or []:
            if label.get("name") == name:
                return int(label["id"])
        color = LABEL_COLORS.get(name, "#cccccc")
        made = await self.client.call("POST", "/labels", body={"name": name, "color": color})
        return int(made["id"])

    async def pause(self) -> str:
        if await self._issues(PAUSED):
            return "The office is already paused."
        ops = await self._issues(OPS)
        if not ops:
            return "I can't find the Office ops issue to pause the office on."
        label = await self._label_id(PAUSED)
        await self.client.call("POST", f"/issues/{ops[0]['number']}/labels", body={"labels": [label]})
        log.info("Office paused by voice.")
        return "Office paused. Work already running finishes; nothing new starts."

    async def auto_queue(self, on: bool) -> str:
        """ "Stop topping up the queue" / "start topping up the queue": the repo variable OFFICE_AUTO_QUEUE (#1586).
        The office's top-up reads it each hour: only the text `false` turns it off."""
        await self._set_variable(AUTO_QUEUE, "true" if on else "false")
        log.info("Office queue top-up switched %s by voice.", "on" if on else "off")
        return ("The office will top up its queue again, a few tickets an hour." if on
                else "Done. The office won't top up its own queue until you say start.")

    async def needs_info_sweep(self, on: bool) -> str:
        """ "Stop clearing needs-info" / "start clearing needs-info": the repo variable OFFICE_NEEDS_INFO_SWEEP (#2373),
        which the hourly top-up's needs-info sweep reads: only the text `false` turns it off."""
        await self._set_variable(SWEEP, "true" if on else "false")
        log.info("Office needs-info sweep switched %s by voice.", "on" if on else "off")
        return ("The office will send needs-info tickets back for a re-spec again, a few an hour." if on
                else "Done. The office won't clear needs-info tickets until you say start.")

    async def ready_target(self, target: int) -> str:
        """ "Set the ready target to 30": the repo variable OFFICE_NEEDS_INFO_READY_TARGET (#2373). The needs-info
        sweep sends parked tickets back to the PM while fewer than this many are ready."""
        if not 1 <= target <= MAX_READY_TARGET:
            return f"The ready target has to be between 1 and {MAX_READY_TARGET}; I left it as it was."
        await self._set_variable(READY_TARGET, str(target))
        log.info("Office ready target set to %d by voice.", target)
        return f"Done. The ready target is {target}: the office clears needs-info tickets until {target} are ready."

    async def _set_variable(self, name: str, value: str) -> None:
        path = f"/actions/variables/{name}"
        try:
            await self.client.call("PUT", path, body={"value": value})
        except GiteaError as exc:
            if exc.status != 404:
                raise
            await self.client.call("POST", path, body={"value": value})  # never set yet: create it

    async def _unpause(self) -> tuple[bool, bool]:
        """Takes `office-paused` off every open issue that has it: (it was paused, a speed alarm is still on)."""
        paused = await self._issues(PAUSED)
        if not paused:
            return False, False
        label = await self._label_id(PAUSED)
        await asyncio.gather(*(self.client.call("DELETE", f"/issues/{i['number']}/labels/{label}") for i in paused))
        log.info("Office resumed by voice.")
        return True, bool(await self._issues(ALARM))

    async def resume(self) -> str:
        was_paused, alarm = await self._unpause()
        if not was_paused:
            return "The office isn't paused."
        return f"Office resumed. {ALARM_LINE}" if alarm else "Office resumed."

    async def status(self) -> str:
        paused, building, review, prs = await asyncio.gather(
            self._issues(PAUSED), self._issues(IN_PROGRESS), self._issues(IN_REVIEW),
            self.client.call("GET", "/pulls", {"state": "open", "limit": PAGE}))
        n_prs, n_building = len(prs or []), len(building)
        state = "paused" if paused else "running"
        more = "+" if n_prs >= PAGE else ""
        prs_open = f"{n_prs}{more} PR{'s' if n_prs != 1 else ''} open"
        in_review = f"{len(review)} in review" if review else ""
        counts = ", ".join(part for part in (in_review, prs_open) if part)
        names = building_names(building)
        if not building:
            if paused:
                return "The office is paused and nothing is being built."
            return f"The office is running and nothing is being built; {counts}."
        if not names:  # no title fit to speak: the counts only
            return (f"The office is {state}: {n_building} ticket{'s' if n_building != 1 else ''} being built and "
                    f"{prs_open}.")
        if paused:  # running work still finishes
            return f"The office is paused, still finishing {names}" + (f"; {in_review}." if in_review else ".")
        return f"The office is running. Building {names}; {counts}."

    async def _open_ticket(self, number: int) -> dict | str:
        """The open issue `number`, or the line saying why it isn't one."""
        try:
            issue = await self.client.call("GET", f"/issues/{number}")
        except GiteaError as exc:
            if exc.status == 404:
                return f"There's no ticket {number}."
            raise
        if not isinstance(issue, dict) or issue.get("pull_request") or issue.get("state") != "open":
            return f"Ticket {number} isn't an open ticket."
        return issue

    async def steer(self, number: int) -> str:
        issue = await self._open_ticket(number)
        if isinstance(issue, str):
            return issue
        label = await self._label_id(PRIORITY)
        await self.client.call("POST", f"/issues/{number}/labels", body={"labels": [label]})
        await self._remember([number])
        return f"Ticket {number} goes first."

    async def queue(self, number: int) -> str:
        """ "Queue ticket 932": `office-queue` on one open ticket."""
        issue = await self._open_ticket(number)
        if isinstance(issue, str):
            return issue
        if QUEUE in _names(issue):
            await self._remember([number])  # still his request: he hears when it merges
            return f"Ticket {number} is already queued."
        if IN_PROGRESS in _names(issue):
            await self._remember([number])
            return f"Ticket {number} is already being built."
        if IN_REVIEW in _names(issue):
            await self._remember([number])
            return f"Ticket {number} is already in review."
        label = await self._label_id(QUEUE)
        await self.client.call("POST", f"/issues/{number}/labels", body={"labels": [label]})
        log.info("Office: ticket %d queued by voice.", number)
        await self._remember([number])
        return f"Ticket {number} is queued."
