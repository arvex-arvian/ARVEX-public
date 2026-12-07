"""The PC health skill's readings and its spoken answer to "how's the PC doing?".

Moved out of `pc_health.py` (#1750), which re-exports every name. `HealthSummary` is the readings half of
`PcHealthSkill`, which sets `self.reader`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from .pc_health_readers import BATTERY_LOW, DISK_LOW, LOAD_HIGH, READ_TIMEOUT, _system_letter

log = logging.getLogger("arvex.skills.pc_health")  # the same logger as before the split (#1750)


class HealthSummary:
    """Reads the numbers through `self.reader` and says them."""

    # -- readings: each is read on its own, so one failure skips only that item

    async def _read(self, fn: Callable[[], Any]) -> tuple[Any, bool]:
        """(value, ok). A reader that raises, or hangs, gives (None, False)."""
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), READ_TIMEOUT), True
        except Exception as exc:  # noqa: BLE001 - psutil missing, no sensor, a drive gone
            log.debug("PC health reading failed (%s)", type(exc).__name__)
            return None, False

    async def _readings(self) -> dict[str, Any]:
        reader = self.reader
        battery, battery_ok = await self._read(reader.battery)
        disks, _ = await self._read(reader.disks)
        cpu, _ = await self._read(reader.cpu)
        memory, _ = await self._read(reader.memory)
        return {"battery": battery, "battery_ok": battery_ok, "disks": disks, "cpu": cpu, "memory": memory}

    # -- the summary

    async def summary(self) -> str:
        r = await self._readings()
        problems: list[str] = []
        facts: list[str] = []
        cant: list[str] = []

        cpu, memory = r["cpu"], r["memory"]
        if cpu is None:
            cant.append("the CPU")
        else:
            facts.append(f"CPU at {round(cpu)} percent")
            if cpu > LOAD_HIGH:
                problems.append(f"the CPU is at {round(cpu)} percent")
        if memory is None:
            cant.append("the memory")
        else:
            facts.append(f"memory at {round(memory)} percent")
            if memory > LOAD_HIGH:
                problems.append(f"memory is at {round(memory)} percent")

        disks = r["disks"]
        main = None
        if disks is not None:
            problems += [f"the {d.letter} drive is nearly full" for d in disks if d.free_percent < DISK_LOW]
            main = next((d for d in disks if d.letter == _system_letter()), None)
        if main is None:
            cant.append("the disk")
        else:
            facts.append(f"{main.letter} drive has {round(main.free_bytes / 1e9)} gigabytes free")

        if not r["battery_ok"]:
            cant.append("the battery")
        elif (b := r["battery"]) is not None:  # no battery on a desktop: skipped
            facts.append(f"battery at {round(b.percent)} and {'charging' if b.charging else 'not charging'}")
            if b.percent < BATTERY_LOW and not b.charging:
                problems.append(f"the battery is at {round(b.percent)} percent and not charging")

        parts = []
        if problems:
            parts.append("Heads up: " + " and ".join(problems) + ".")
        elif facts:
            parts.append("All good.")
        if facts:
            parts.append(", ".join(facts) + ".")
        if cant:
            parts.append("I can't read " + " or ".join(cant) + ".")
        return " ".join(parts)
