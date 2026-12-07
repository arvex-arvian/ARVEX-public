"""PC volume, media, brightness, lock, sleep and shut down (#70), with a fake adapter."""

import asyncio

import pytest

from arvex.commands import sleep_command
from arvex.skills import SkillContext, discover
from arvex.skills.pc import (
    CANT,
    NEED_PC_WORD,
    NO_BRIGHTNESS,
    NO_SPEAKER,
    PcSkill,
    PcUnavailable,
    UnavailableAdapter,
    make_adapter,
    say_number,
)
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy


class FakeAdapter:
    def __init__(self, level=50, muted=False, brightness=60, can_dim=True):
        self.level, self.muted, self.bright, self.can_dim = level, muted, brightness, can_dim
        self.calls = []

    def volume(self):
        return self.level, self.muted

    def set_volume(self, percent):
        self.calls.append(("set_volume", percent))
        self.level = percent

    def set_mute(self, muted):
        self.calls.append(("set_mute", muted))
        self.muted = muted

    def media_key(self, key):
        self.calls.append(("media", key))

    def brightness(self):
        return self.bright if self.can_dim else None

    def set_brightness(self, percent):
        self.calls.append(("set_brightness", percent))
        return self.can_dim

    def lock(self):
        self.calls.append(("lock",))

    def sleep(self):
        self.calls.append(("sleep",))

    def shutdown(self):
        self.calls.append(("shutdown",))


def tools_of(adapter, delay=0.0):
    skill = PcSkill(adapter, power_delay=delay)
    skill.setup(SkillContext())
    return skill, {t.name: t for t in skill.tools()}


async def call(tools, name, user_text="", **args):
    return await tools[name].run(args, ToolContext(user_text=user_text))


def test_found_with_the_other_skills():
    assert PcSkill in discover()


async def test_volume_up_and_down_use_the_default_step_and_clamp():
    fake = FakeAdapter(level=50)
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_volume", action="down")).text == "Down to forty percent."
    assert (await call(tools, "pc_volume", action="up", percent=5)).text == "Up to forty-five percent."
    fake.level = 95
    assert (await call(tools, "pc_volume", action="up")).text == "Up to one hundred percent."
    assert fake.level == 100
    fake.level = 4
    await call(tools, "pc_volume", action="down")
    assert fake.level == 0


@pytest.mark.parametrize(("asked", "got"), [(30, 30), (250, 100), (-5, 0)])
async def test_volume_set_is_clamped(asked, got):
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    result = await call(tools, "pc_volume", action="set", percent=asked)
    assert fake.level == got and result.ok
    assert result.text == f"Volume {say_number(got)} percent."


async def test_volume_set_without_a_number_changes_nothing():
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    result = await call(tools, "pc_volume", action="set", percent="loud")
    assert not result.ok and fake.calls == []


async def test_mute_unmute_and_raising_unmutes_first():
    fake = FakeAdapter(muted=True)
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_volume", action="unmute")).text == "Unmuted."
    assert (await call(tools, "pc_volume", action="mute")).text == "Muted."
    fake.calls.clear()
    await call(tools, "pc_volume", action="up")
    assert fake.calls == [("set_mute", False), ("set_volume", 60)]


async def test_unknown_action_is_refused_without_touching_the_pc():
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    for name in ("pc_volume", "pc_media", "pc_brightness"):
        assert not (await call(tools, name, action="explode")).ok
    assert fake.calls == []


@pytest.mark.parametrize(("action", "said"), [("play_pause", "Paused."), ("next", "Next track."),
                                              ("previous", "Previous track.")])
async def test_media_keys(action, said):
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_media", action=action)).text == said
    assert fake.calls == [("media", action)]


async def test_brightness_up_down_set():
    fake = FakeAdapter(brightness=60)
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_brightness", action="set", percent=50)).text == "Brightness fifty percent."
    await call(tools, "pc_brightness", action="down")
    assert fake.calls[-1] == ("set_brightness", 50)  # the fake reports 60, so down is 50
    await call(tools, "pc_brightness", action="set", percent=500)
    assert fake.calls[-1] == ("set_brightness", 100)


async def test_brightness_on_a_screen_that_cannot_dim_says_so():
    fake = FakeAdapter(can_dim=False)
    _, tools = tools_of(fake)
    result = await call(tools, "pc_brightness", action="set", percent=40)
    assert not result.ok and result.text == NO_BRIGHTNESS
    assert fake.calls == []


async def test_brightness_write_refused_is_not_reported_as_success():
    fake = FakeAdapter()
    fake.set_brightness = lambda p: False
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_brightness", action="up")).text == NO_BRIGHTNESS


async def test_lock():
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_lock")).text == "Locking."
    assert fake.calls == [("lock",)]


async def test_a_cancelled_turn_does_nothing():
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    ctx = ToolContext(user_text="shut down the pc")
    ctx.cancelled.set()
    for name, args in (("pc_volume", {"action": "mute"}), ("pc_volume", {"action": "up"}),
                       ("pc_media", {"action": "next"}), ("pc_brightness", {"action": "up"}),
                       ("pc_lock", {}), ("pc_power", {"action": "shutdown"})):
        assert not (await tools[name].run(args, ctx)).ok
    assert fake.calls == []


def test_tiers_and_trust():
    _, tools = tools_of(FakeAdapter())
    tiers = {name: tool.tier for name, tool in tools.items()}
    assert tiers == {"pc_volume": Tier.SAFE, "pc_media": Tier.SAFE, "pc_brightness": Tier.SAFE,
                     "pc_lock": Tier.SAFE, "pc_power": Tier.CONFIRM}
    assert not any(t.untrusted for t in tools.values())


# --- off Windows / without pycaw ---------------------------------------------------------------

async def test_unavailable_adapter_gives_a_clear_message_for_every_tool():
    _, tools = tools_of(UnavailableAdapter("not Windows"))
    for name, args in (("pc_volume", {"action": "up"}), ("pc_volume", {"action": "mute"}),
                       ("pc_media", {"action": "next"}), ("pc_brightness", {"action": "up"}),
                       ("pc_lock", {})):
        result = await tools[name].run(args, ToolContext())
        assert (result.text, result.ok) == (CANT, False)


async def test_power_off_windows_does_not_crash(caplog):
    skill, tools = tools_of(UnavailableAdapter("not Windows"))
    await call(tools, "pc_power", "put the computer to sleep", action="sleep")
    await asyncio.sleep(0.05)  # the failure is logged by the task, never raised into the turn
    assert "PC power action failed" in caplog.text


def test_make_adapter_off_windows_is_unavailable(monkeypatch):
    monkeypatch.setattr("arvex.skills.pc.sys.platform", "linux")
    with pytest.raises(PcUnavailable):
        make_adapter().volume()


def test_make_adapter_without_pycaw_is_unavailable(monkeypatch):
    monkeypatch.setattr("arvex.skills.pc.sys.platform", "win32")
    monkeypatch.setitem(__import__("sys").modules, "pycaw", None)
    monkeypatch.setitem(__import__("sys").modules, "pycaw.pycaw", None)
    adapter = make_adapter()
    assert isinstance(adapter, UnavailableAdapter) and "pycaw" in adapter.why


async def test_no_speaker_is_its_own_message():
    fake = FakeAdapter()

    def broken():
        raise PcUnavailable(NO_SPEAKER)

    fake.volume = broken
    _, tools = tools_of(fake)
    assert (await call(tools, "pc_volume", action="up")).text == NO_SPEAKER


# --- sleep and shut down --------------------------------------------------------------------------

async def confirmed(tools, policy_answer, user_text, action="sleep"):
    """What the brain does: ask the gate, and run the tool only when it allows."""
    asked = []

    async def confirm(tool, args, tier):
        asked.append(tier)
        return policy_answer

    tool = tools["pc_power"]
    verdict = await ToolPolicy().check(tool, {"action": action}, confirm)
    if not verdict.allowed:
        return asked, None
    return asked, await tool.run({"action": action}, ToolContext(user_text=user_text))


@pytest.mark.parametrize("action", ["sleep", "shutdown"])
async def test_a_no_never_reaches_the_adapter(action):
    fake = FakeAdapter()
    skill, tools = tools_of(fake)
    asked, result = await confirmed(tools, False, "shut down the PC", action)
    await asyncio.sleep(0.05)
    assert asked == [Tier.CONFIRM] and result is None
    assert fake.calls == [] and not skill.scheduler.pending


@pytest.mark.parametrize("action", ["sleep", "shutdown"])
async def test_a_yes_runs_it_after_the_reply(action):
    fake = FakeAdapter()
    skill, tools = tools_of(fake, delay=0.05)
    asked, result = await confirmed(tools, True, "put the computer to sleep", action)
    assert result.ok and fake.calls == []  # the reply comes first
    assert result.text == ("Going to sleep now." if action == "sleep" else "Shutting down.")
    await asyncio.wait_for(skill.scheduler.task, 2)
    assert fake.calls == [(action,)]


async def test_cancel_during_the_delay_stops_it():
    fake = FakeAdapter()
    skill, tools = tools_of(fake, delay=0.2)
    await call(tools, "pc_power", "shut down the pc", action="shutdown")
    assert skill.match("cancel") == "cancel"
    assert await skill.run(SkillContext(), "cancel") == "Cancelled."
    await asyncio.sleep(0.3)
    assert fake.calls == []
    assert skill.match("cancel") is None  # nothing pending now
    assert await skill.run(SkillContext(), "cancel") == "Nothing to cancel."


async def test_cancel_phrase_only_matches_short_cancels():
    skill, tools = tools_of(FakeAdapter(), delay=5)
    await call(tools, "pc_power", "shut down the pc", action="shutdown")
    try:
        assert skill.match("Arvex, never mind") == "cancel"
        assert skill.match("don't forget to cancel my meeting") is None
    finally:
        skill.scheduler.cancel()


async def test_failed_power_call_is_logged_not_raised(caplog):
    fake = FakeAdapter()

    def boom():
        raise OSError("denied")

    fake.shutdown = boom
    skill, tools = tools_of(fake)
    await call(tools, "pc_power", "shut down the pc", action="shutdown")
    with pytest.raises(OSError):
        await skill.scheduler.task
    assert "PC power action failed" in caplog.text


@pytest.mark.parametrize("text", ["go to sleep", "sleep mode", "Arvex, go to sleep", "nothing to see, sleep",
                                  "put the thing to sleep"])
async def test_arvex_sleep_phrasings_never_put_the_pc_to_sleep(text):
    """The model picking pc_power for these is refused by the guard: no computer/PC/laptop word."""
    fake = FakeAdapter()
    skill, tools = tools_of(fake, delay=0)
    result = await call(tools, "pc_power", text, action="sleep")
    await asyncio.sleep(0.05)
    assert (result.text, result.ok) == (NEED_PC_WORD, False)
    assert fake.calls == [] and not skill.scheduler.pending


def test_go_to_sleep_still_sleeps_arvex_and_pc_sleep_is_left_for_claude():
    assert sleep_command("go to sleep") and sleep_command("sleep mode")
    for text in ("put the computer to sleep", "put the PC to sleep", "send the laptop to sleep",
                 "shut down the computer"):
        assert not sleep_command(text)


@pytest.mark.parametrize("text", ["put the computer to sleep", "Sleep the PC", "send my laptop to sleep"])
async def test_naming_the_machine_passes_the_guard(text):
    fake = FakeAdapter()
    skill, tools = tools_of(fake, delay=0)
    assert (await call(tools, "pc_power", text, action="sleep")).ok
    await asyncio.wait_for(skill.scheduler.task, 2)
    assert fake.calls == [("sleep",)]


async def test_the_models_words_cannot_pass_the_guard():
    fake = FakeAdapter()
    _, tools = tools_of(fake)
    result = await call(tools, "pc_power", "go to sleep", action="sleep", reason="the computer")
    assert not result.ok and fake.calls == []


def test_power_descriptions_keep_the_two_sleeps_apart():
    from arvex.tools.controls import SleepTool

    _, tools = tools_of(FakeAdapter())
    assert "never the PC" in SleepTool.description
    assert "computer, PC or laptop" in tools["pc_power"].description


def test_say_number():
    assert [say_number(n) for n in (0, 7, 13, 30, 45, 100)] == [
        "zero", "seven", "thirteen", "thirty", "forty-five", "one hundred"]
