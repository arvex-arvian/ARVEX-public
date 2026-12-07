"""Playing a scene (#1702): the first frame while ARVEX answers, the rest as a background job.

One scene at a time: a new scene, "lights off" or the kill switch ("ARVEX, stop" -> `jobs.cancel_all`) ends the
one playing. Cancelling a job stops it at once (it is only ever waiting on a hold or a frame), so nothing more is
sent and the lights stay where they are. A frame goes to every controller at once (a controller's own zones one
after another) and is capped at `frame_timeout`, so a controller that is off can't hold up the reply or the stop.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ..scenes import ALL_ZONES, Scene, Step
from ._lights_base import RETRY_AFTER, LightsUnavailable, Zone
from ._lights_find import ControllerFinder
from ._lights_wled import LightsAdapter

log = logging.getLogger(__name__)

Call = Callable[[], Awaitable[None]]


class ScenePlayer:
    def __init__(self, adapter: LightsAdapter, zones: dict[str, Zone], frame_timeout: float,
                 finder: ControllerFinder | None = None) -> None:
        self.adapter = adapter
        self.zones = zones
        self.frame_timeout = frame_timeout
        self.finder = finder  # checks each controller's MAC before writing (#2059); None: the fixed hosts as-is
        self._job: str | None = None  # the scene's job, when ARVEX's job manager runs it
        self._task: asyncio.Task | None = None  # the scene's task, when there is no job manager (tests, tools)

    def targets(self, step: Step) -> list[tuple[Zone, dict]]:
        """What a step sends: `all` for every zone, then a named zone's own state in its place. Unknown names: none."""
        every = step.zones.get(ALL_ZONES)
        out = {name: (zone, every) for name, zone in self.zones.items() if every is not None}
        out.update({name: (self.zones[name], state) for name, state in step.zones.items() if name in self.zones})
        return list(out.values())

    async def _send(self, call: Call, names: list[str]) -> bool:
        try:
            await asyncio.wait_for(call(), self.frame_timeout)
            return True
        except (asyncio.TimeoutError, LightsUnavailable, OSError) as exc:
            log.info("Lights: %s didn't answer (%s)", ", ".join(names), type(exc).__name__)  # #1978
            return False

    async def _one_host(self, items: list[tuple[Zone, dict | None]], answered: set[str]) -> None:
        """A controller's zones: one combined call when the adapter can (#1978: seven separate WLED writes ran past
        the cap), else one after another. All within the cap."""
        zones = [zone for zone, _ in items]
        batch = hasattr(self.adapter, "apply_host") and all(zone.segment is not None for zone in zones)

        async def chain() -> None:
            if batch:
                on = items[0][1] is not None
                call = (lambda: self.adapter.apply_host(items)) if on else (lambda: self.adapter.off_host(zones))
                for attempt in range(2):  # one retry (#1978): at start-up the PC can be too busy for the first
                    if await self._send(call, [z.name for z in zones]):
                        answered.update(z.name for z in zones)
                        return
                    if attempt == 0:
                        await asyncio.sleep(RETRY_AFTER)
                return
            for zone, state in items:
                call = (lambda z=zone, s=state: self.adapter.apply(z, s)) if state is not None else (
                    lambda z=zone: self.adapter.off(z))
                if await self._send(call, [zone.name]):
                    answered.add(zone.name)

        try:
            await asyncio.wait_for(chain(), self.frame_timeout * 2 + RETRY_AFTER if batch else self.frame_timeout)
        except asyncio.TimeoutError:
            pass  # the zones not reached count as not answering

    async def _all(self, items: list[tuple[Zone, dict | None]]) -> tuple[list[Zone], list[Zone]]:
        """Every controller at once; returns (answered, didn't answer) within `frame_timeout`. A None state: off.
        With a finder, each controller's address is checked first (outside the cap), and a zone whose controller
        isn't found, or whose address is another device, is sent nothing and counts as not answering."""
        skipped: list[Zone] = []
        if self.finder is not None and items:
            placed, skipped = await self.finder.current({zone.name: zone for zone, _ in items})
            items = [(placed[zone.name], state) for zone, state in items if zone.name in placed]
        by_host: dict[object, list[tuple[Zone, dict | None]]] = {}
        for zone, state in items:
            by_host.setdefault(zone.host, []).append((zone, state))
        answered: set[str] = set()
        await asyncio.gather(*(self._one_host(host_items, answered) for host_items in by_host.values()))
        sent = [zone for zone, _ in items if zone.name in answered]
        failed = [zone for zone, _ in items if zone.name not in answered]
        if self.finder is not None and failed:
            self.finder.failed(failed)
        failed += skipped
        if failed:
            log.info("Lights: no answer from %s", ", ".join(z.name for z in failed))
        return sent, failed

    async def frame(self, step: Step) -> tuple[list[Zone], list[Zone]]:
        """Sends one step to its zones. Returns (answered, didn't answer); both empty: nothing to send."""
        return await self._all(self.targets(step))

    async def all_off(self) -> tuple[list[Zone], list[Zone]]:
        return await self._all([(zone, None) for zone in self.zones.values()])

    async def play_rest(self, scene: Scene, *, clock: Callable[[], float] | None = None) -> None:
        """Everything after the first frame: hold it, then the next steps, looping until `max_seconds`."""
        now = clock or asyncio.get_running_loop().time
        deadline = now() + scene.max_seconds
        index = 0
        while True:
            left = deadline - now()
            if left <= 0:
                log.info("Scene %s reached its %.0f s limit", scene.name, scene.max_seconds)
                return
            await asyncio.sleep(min(scene.steps[index].hold, left))
            index += 1
            if index == len(scene.steps):
                if not scene.loop or deadline - now() <= 0:
                    return
                index = 0
            sent, failed = await self.frame(scene.steps[index])
            if failed and not sent:
                log.warning("Scene %s stopped: the lights stopped answering", scene.name)
                return

    def start(self, jobs: object, scene: Scene) -> None:
        """Runs the rest of the scene as a job (or a task with no job manager). May raise ToolsPaused, TooManyJobs."""
        if jobs is not None:
            self._job = jobs.start_task("lights: " + scene.name, lambda: self.play_rest(scene))
            return
        self._task = asyncio.create_task(self.play_rest(scene), name="arvex-lights-" + scene.name)
        self._task.add_done_callback(_log_failure)

    async def stop(self, jobs: object) -> bool:
        """Ends the scene that is playing. True if one was."""
        job, task = self._job, self._task
        self._job = self._task = None
        if job is not None and jobs is not None:
            return bool(await jobs.cancel(job))
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})  # not `await task`: that would swallow a cancel of our own caller
            return True
        return False


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("A light scene failed (%s)", type(task.exception()).__name__)
