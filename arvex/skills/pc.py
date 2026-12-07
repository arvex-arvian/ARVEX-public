"""PC volume, media keys, screen brightness, lock, and (after a spoken yes) sleep and shut down (#70).

Everything that touches Windows sits behind `PcAdapter`, so tests use a fake. Off Windows, or
without pycaw, `make_adapter()` gives an adapter that raises `PcUnavailable` and the tools say so.
No subprocess, no shell and no network: only COM, WMI and user32 calls on this PC.

Split into small modules (#1748): the steps, delays, spoken lines and phrases in `_pc_text`, the words and numbers
in `_pc_numbers`, the adapter protocol and the off-Windows adapter in `_pc_adapter`, `make_adapter` and the Windows
adapter in `_pc_windows`, the volume, media, brightness and lock tools in `_pc_tools`, the delayed sleep and
shutdown (the PC-word guard and the CONFIRM tier) in `_pc_power`, and the skill's setup, tools and cancel in
`_pc_skill`. `PcSkill` stays here, because `discover()` registers only classes defined in this module.
To swap `make_adapter` in a test, patch `arvex.skills._pc_skill.make_adapter`: patching it here changes nothing.
"""

from __future__ import annotations

import asyncio  # noqa: F401
import contextlib  # noqa: F401
import logging
import re  # noqa: F401
import sys  # noqa: F401
from typing import Literal, Protocol  # noqa: F401

from ..intent import Target
from ..tools import Tier, Tool, ToolContext, ToolResult  # noqa: F401
from . import Skill, SkillContext  # noqa: F401
from ._pc_adapter import PcAdapter, PcUnavailable, UnavailableAdapter  # noqa: F401
from ._pc_numbers import _ONES, _TENS, _clamp, _new_level, _percent, say_number  # noqa: F401
from ._pc_power import PowerScheduler, PowerTool  # noqa: F401
from ._pc_skill import _SkillMixin
from ._pc_text import (  # noqa: F401
    _CANCEL,
    _PC_WORD,
    CANT,
    NEED_PC_WORD,
    NO_BRIGHTNESS,
    NO_SPEAKER,
    POWER_DELAY,
    STEP,
    MediaKey,
)
from ._pc_tools import BrightnessTool, LockTool, MediaTool, VolumeTool, _PcTool  # noqa: F401
from ._pc_windows import WindowsPcAdapter, make_adapter  # noqa: F401

log = logging.getLogger(__name__)


class PcSkill(_SkillMixin, Skill):
    name = "pc"
    targets = (
        Target("volume_up", "Turn the PC's speaker volume up a step.",
               ("volume up", "turn the volume up", "turn it up", "louder", "make it louder", "increase the volume",
                "raise the volume", "volume higher", "pump up the volume"),
               tool="pc_volume", tool_args={"action": "up"}),
        Target("volume_down", "Turn the PC's speaker volume down a step.",
               ("volume down", "turn the volume down", "turn it down", "quieter", "make it quieter",
                "lower the volume", "decrease the volume", "volume lower", "reduce the volume", "too loud"),
               tool="pc_volume", tool_args={"action": "down"}),
        Target("volume_set", "Set the PC's speaker volume to a percent from 0 to 100.",
               ("set the volume to {percent}", "volume {percent}", "volume to {percent}", "volume at {percent}",
                "put the volume on {percent}", "change the volume to {percent}"),
               args={"type": "object", "properties": {"percent": {"type": "integer", "minimum": 0, "maximum": 100}},
                     "required": ["percent"]},
               tool="pc_volume", tool_args={"action": "set"}),
        Target("volume_mute", "Mute the PC's sound.",
               ("mute", "mute the sound", "mute the volume", "mute the speakers", "sound off", "mute audio",
                "silence the speakers"),
               tool="pc_volume", tool_args={"action": "mute"}),
        Target("volume_unmute", "Unmute the PC's sound.",
               ("unmute", "unmute the sound", "unmute the volume", "unmute the speakers", "sound back on",
                "unmute audio"),
               tool="pc_volume", tool_args={"action": "unmute"}),
    )

    def __init__(self, adapter: PcAdapter | None = None, power_delay: float = POWER_DELAY) -> None:
        self.adapter = adapter
        self.scheduler = PowerScheduler(power_delay)
