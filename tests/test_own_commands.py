"""`_own_command` (#1870): None means "not one of ARVEX's own commands"; any line, even "", ends the turn."""

from arvex.assistant import Assistant

from .fakes import FakeBrain, FakeSynth, RecordingHub


def make() -> tuple[Assistant, FakeBrain]:
    brain = FakeBrain("Half past nine.")
    return Assistant(RecordingHub(), brain, FakeSynth()), brain


async def test_an_ordinary_question_is_not_an_own_command():
    assistant, brain = make()
    assert await assistant._own_command("What time is it?", None) is None
    said = "".join([part async for part in assistant._reply("What time is it?")])
    assert said == "Half past nine. " and brain.prompts == ["What time is it?"]


async def test_an_own_command_with_an_empty_line_still_ends_the_turn():
    assistant, brain = make()
    asked: list[bool] = []

    async def quiet_control(on: bool) -> str:
        asked.append(on)
        return ""

    assistant.control_interruptions = quiet_control
    said = [part async for part in assistant._reply("Turn interruptions off.")]
    assert asked == [False]
    assert said == [""] and brain.prompts == []  # never reached skills, routing or Claude
