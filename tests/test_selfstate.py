"""ARVEX knows its own live settings and can look itself up (#506)."""

import os

from arvex.assistant import Assistant
from arvex.brain import Brain
from arvex.selfstate import SelfState
from arvex.tools import ToolContext
from arvex.tools.about import NOTHING, AboutArvexTool

from .fakes import FakeClient, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


def collect(agen):
    async def run():
        return [x async for x in agen]
    return run()


def test_block_says_which_face_is_showing_and_which_is_default():
    state = SelfState(model="claude-sonnet-5-5", effort="low")
    assert "which is the default face" in state.block()
    state.face = "hologram"
    block = state.block()
    assert "Face showing: the hologram face. The default face is my normal face." in block
    assert "claude-sonnet-5-5" in block and "Interruptions (barge-in): on" in block


async def test_block_goes_in_the_turn_request_not_the_system_prompt():
    client = FakeClient(replies=[["Yes, sir."]])
    state = SelfState(model="m", effort="low", face="jarvis")
    brain = Brain(client, model="m", self_state=state)
    await collect(brain.reply("Is this the default face?"))
    request = client.requests[0]
    assert "Face showing" not in request["system"][0]["text"]
    assert "Face showing: the wireframe face" in request["messages"][-1]["content"]
    assert "own live settings" not in brain.history[0]["content"]  # history holds just what was said


def test_block_never_holds_secret_values(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-123")
    monkeypatch.setenv("ARVEX_GMAIL_APP_PASSWORD", "hunter2pass")
    state = SelfState(model="m", effort="low", mic_device="2", features={"memory": True})
    block = state.block()
    for name, value in os.environ.items():
        if name.endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")) and len(value) > 3:
            assert value not in block


async def test_a_spoken_face_switch_and_the_face_page_update_the_state(running):  # noqa: F811
    hub = RecordingHub()
    state = SelfState()
    assistant = running(Assistant(hub, object(), FakeSynth(), follow_up_seconds=0, self_state=state))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask("switch to the hologram face")
    await wait_for(lambda: state.face == "hologram")
    await hub.handle_message({"type": "face_shown", "face": "jarvis"})
    assert state.face == "jarvis"
    await hub.handle_message({"type": "face_shown", "face": "nope"})  # not a face: ignored
    await hub.handle_message({"type": "face_shown", "face": [1]})  # not even text: ignored, no error
    assert state.face == "jarvis"
    assistant.ask("turn interruptions off")
    await wait_for(lambda: state.barge_in is False)


async def test_about_arvex_settings_docs_code_and_nothing_found():
    tool = AboutArvexTool(SelfState(face="lifelike"))
    ctx = ToolContext()
    assert "lifelike" in (await tool.run({"topic": "settings"}, ctx)).text
    assert "wake" in (await tool.run({"topic": "docs", "query": "wake word"}, ctx)).text.lower()
    code = (await tool.run({"topic": "code"}, ctx)).text
    assert "assistant:" in code and "def " not in code
    assert (await tool.run({"topic": "docs", "query": "zzqx unicorns"}, ctx)).text == NOTHING
    assert (await tool.run({"topic": "nonsense"}, ctx)).text == NOTHING
    assert "##" in (await tool.run({"topic": "changelog"}, ctx)).text
    assert "[0.0.5]" in (await tool.run({"topic": "changelog", "query": "v0.0.5"}, ctx)).text


def test_docs_search_ranks_all_words_first_and_shows_the_matching_part(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    table = "\n".join(f'| "say the word {i}" | repeats the words back |' for i in range(40))
    (docs / "A_TABLE.md").write_text(table + "\n\nWake up the lights.\n", encoding="utf-8")
    long_row = "| " + "filler text " * 60 + "| the wake word is Hey ARVEX |"
    (docs / "B_WAKE.md").write_text(long_row + "\n", encoding="utf-8")
    text = AboutArvexTool(root=tmp_path)._search_docs("wake word")
    first = text.splitlines()[0]
    assert first.startswith("B_WAKE.md:") and "the wake word is Hey ARVEX" in first
    assert text.splitlines()[1].startswith("A_TABLE.md:")  # one word only, so after it


async def test_docs_snippet_shows_the_match_in_a_long_paragraph(tmp_path):
    (tmp_path / "docs").mkdir()
    table = "| say | what happens |\n" + "| a plain word row | nothing |\n" * 40 + "| the wake word | wakes ARVEX |\n"
    (tmp_path / "docs" / "VOICE_COMMANDS.md").write_text(table, encoding="utf-8")
    text = (await AboutArvexTool(root=tmp_path).run({"topic": "docs", "query": "wake word"}, ToolContext())).text
    assert text.startswith("VOICE_COMMANDS.md: ") and "wake" in text.lower()


async def test_docs_search_ranks_paragraphs_with_more_of_the_words_first(tmp_path):
    (tmp_path / "docs").mkdir()
    noise = "\n\n".join(f"Table {i}: password, passwords, your words, a password." for i in range(3))
    (tmp_path / "docs" / "A.md").write_text(noise + "\n\nSay ARVEX: the wake word.\n", encoding="utf-8")
    text = (await AboutArvexTool(root=tmp_path).run({"topic": "docs", "query": "wake word"}, ToolContext())).text
    assert text.splitlines()[0] == "A.md: Say ARVEX: the wake word."
    assert len(text.splitlines()) == 3  # still the top three
