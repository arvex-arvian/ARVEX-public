"""Wiring: builds the Assistant and starts echo cancelling.

The memory, lists, transcriber and notes runner builders live in `builders.py` (#1757) and are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from .. import workbrain
from ..actionlog import ActionLog
from ..assistant import Assistant
from ..audio import Microphone, SegmenterConfig
from ..brain import Brain, create_client
from ..config import Settings
from ..console import ConsoleControl
from ..echo import EchoCanceller, PcSoundReference, ReferenceBuffer
from ..hub import UIHub
from ..jobs import JobManager
from ..monitors import list_monitors, renumber
from ..opening import SAVED_FILE as OPENING_SAVED_FILE
from ..opening import OpeningSound
from ..pause import ToolPause
from ..providers import backup_from_env
from ..router import enabled as local_first_enabled
from ..screens import parse_order
from ..selfstate import SelfState
from ..server import WEB_DIR
from ..skills import SkillContext, load_skills
from ..sources import switches
from ..spendcap import SpendCap
from ..summaries import Summariser, SummaryStore
from ..tools import ToolRegistry, WeatherTool
from ..tools.about import AboutArvexTool
from ..tools.controls import ControlLink, control_tools
from ..tools.memory import memory_tools
from ..tools.policy import ToolPolicy, load_overrides, parse_enabled
from ..tools.screenshot import MssCapture, ScreenshotPrefs, ScreenshotTool, foreground_rect
from ..usage import ledger as usage_ledger
from ..vault.redact import RedactingTranscriber
from ..voiceid import EcapaVerifier, VoiceLockVerifier
from ..wake import WakeWordMatcher
from .builders import (
    NOTES_CPU_THREADS,
    build_lists_tool,
    build_memory,
    build_notes_runner_factory,
    build_transcriber,
    feed_redactor,
)
from .faces import build_screens
from .speaker import VOICE_LOCK_THREADS, build_own_voice, build_speaker_gate, build_verifier
from .voice import build_synthesizer

log = logging.getLogger("arvex")

# The names `arvex/main.py` imports from here, so the ones that moved to `builders.py` stay importable.
__all__ = ["NOTES_CPU_THREADS", "build_assistant", "build_lists_tool", "build_memory", "build_notes_runner_factory",
           "build_transcriber", "feed_redactor", "start_echo_cancelling"]


def build_assistant(settings: Settings, hub: UIHub, use_mic: bool, use_wake: bool) -> Assistant:
    feed_redactor(settings)
    prefs = ScreenshotPrefs(save=settings.save_screenshots, directory=settings.screenshot_dir)
    if prefs.save:
        log.warning("Screenshots will be saved to %s (ARVEX_SAVE_SCREENSHOTS is on).", prefs.directory)
    memory = build_memory(settings)
    pause = ToolPause()  # one switch, shared by the brain's tools and the job manager
    self_state = SelfState(
        model=settings.model, effort=settings.effort, face=settings.face, default_face=settings.face,
        voice=settings.voice, wake_word=settings.wake_word, wake_enabled=use_wake, hotkey=settings.hotkey,
        mic_device=settings.mic_device if use_mic else None, barge_in=settings.barge_in,
        features={"memory": memory is not None, "chat notes": memory is not None and settings.summaries_enabled,
                  "web search": settings.web_search, "weather": True, "microphone": use_mic})
    tools = ToolRegistry()
    order = parse_order(settings.screen_numbers)
    tools.register(ScreenshotTool(MssCapture(), prefs, screens=lambda: renumber(list_monitors(), order),
                                  front=foreground_rect,
                                  face_screen=int(settings.face_screen) if settings.face_screen.isdecimal() else None))
    tools.register(WeatherTool(settings.city))
    tools.register(AboutArvexTool(self_state))
    controls = ControlLink()  # the Assistant, built last, connects itself to it
    for tool in control_tools(controls):
        tools.register(tool)
    if memory is not None:
        for tool in memory_tools(memory):
            tools.register(tool)
    lists_tool = build_lists_tool(settings, hub)
    if lists_tool is not None:
        tools.register(lists_tool)
    # Every skill in arvex/skills/ is found here: a new feature needs no line in this file.
    skill_context = SkillContext(settings=settings, hub=hub, memory=memory)
    skills = load_skills(skill_context)
    for skill in skills:
        for tool in skill.tools():
            try:
                tools.register(tool)
            except ValueError:  # a name already taken: one broken skill never stops ARVEX
                log.warning("Skill %s: tool %s left out, the name is already used", skill.name, tool.name)
    # No key (#218): ARVEX still starts when a backup brain is set; Claude-only extras (chat notes) stay off.
    client = create_client(settings.anthropic_api_key) if settings.anthropic_api_key else None
    summaries = None
    if memory is not None and settings.summaries_enabled and client is not None:
        summaries = Summariser(client, SummaryStore(memory.store, memory.run), settings.summary_model,
                               user_name=settings.user_name)
    # after every tool is registered, so permissions.toml names are checked against the full set
    actions = ActionLog(settings.db_path.parent / "actions.jsonl")
    policy = ToolPolicy(parse_enabled(settings.tools_enabled),
                        load_overrides(settings.permissions_file, tools.names()), actions,
                        voice_lock=settings.voice_lock, guest_mode=settings.guest_mode)
    self_state.guest_policy = policy
    # Cheap until a voice is scored: torch and speechbrain load only then, and only from the local model folder.
    voice_lock = VoiceLockVerifier(settings.voice_dir, EcapaVerifier(settings.voice_dir / "model", offline=True,
                                                                    threads=VOICE_LOCK_THREADS),
                                   settings.voice_lock_threshold)
    brain = Brain(
        client,
        model=settings.model,
        effort=settings.effort,
        user_name=settings.user_name,
        max_history_turns=settings.max_history_turns,
        tools=tools,
        policy=policy,
        max_tool_calls=settings.max_tool_calls,
        tool_filler_delay=settings.tool_filler_delay,
        notify=hub.broadcast,
        memory=memory,
        memory_budget_chars=settings.memory_budget_chars,
        pause=pause,
        web_search=settings.web_search,
        web_search_max_uses=settings.web_search_max_uses,
        summaries=summaries,
        summary_budget_chars=settings.summary_budget_chars,
        summary_idle_seconds=settings.summary_idle_minutes * 60,
        self_state=self_state,
        spend_cap=SpendCap.from_env(),
        backup=backup_from_env(),
        local_first=local_first_enabled(),
    )
    workbrain.set_work_brain(workbrain.build(settings, client, settings.model, usage_ledger, switches()))
    synthesizer = build_synthesizer(settings)
    self_state.engine = getattr(synthesizer, "engine", "edge")
    transcriber = mic = None
    if use_mic:
        transcriber = RedactingTranscriber(build_transcriber(settings))
        mic = Microphone(settings.mic_device)
    wake = WakeWordMatcher(settings.wake_word) if (use_mic and use_wake) else None
    verifier = build_verifier(settings, use_mic)
    own_voice = build_own_voice(settings, verifier)
    segmenter = SegmenterConfig(
        threshold=settings.vad_threshold,
        silence_seconds=settings.silence_seconds,
        max_seconds=settings.max_utterance_seconds,
    )
    opening = OpeningSound(WEB_DIR / "sounds", settings.opening_sound, settings.db_path.parent / OPENING_SAVED_FILE)
    screens = build_screens(settings)
    console = ConsoleControl(list(screens.plan.monitors), settings.console_screen, screens)
    self_state.screens = screens.mode
    assistant = Assistant(hub, brain, synthesizer, transcriber, mic, wake, segmenter,
                          follow_up_seconds=settings.follow_up_seconds, jobs=JobManager(pause=pause), pause=pause,
                          notes_source=settings.notes_source, screenshot_prefs=prefs, memory=memory,
                          notes_enabled=settings.notes_enabled, notes_local_only=settings.notes_local_only,
                          summary_model=settings.summary_model, notes_max_seconds=settings.notes_max_minutes * 60,
                          opening=opening, barge_in=settings.barge_in, screens=screens, console=console,
                          self_state=self_state, controls=controls, actions=actions, skills=skills,
                          skill_context=skill_context, desktop_toasts=settings.desktop_toasts,
                          notes_runner_factory=build_notes_runner_factory(settings, transcriber),
                          voice_lock=voice_lock, own_voice=own_voice,
                          speaker_gate=build_speaker_gate(settings, verifier, own_voice))
    brain.confirm = assistant.confirm_tool  # risky tools are now asked about out loud (#48)
    return assistant


async def start_echo_cancelling(settings: Settings, assistant: Assistant) -> PcSoundReference | None:
    """Record what the PC plays, so the mic can be cleaned of ARVEX's own voice. Off if it can't be recorded."""
    if assistant.mic is None or not settings.echo_cancel or sys.platform != "win32":
        return None
    buffer = ReferenceBuffer()
    loop = asyncio.get_running_loop()
    def back(new_buffer: ReferenceBuffer) -> None:  # #2130: the recorder was started again after a loss
        assistant.echo = EchoCanceller(new_buffer)
        assistant.use_echo_barge_config()

    reference = PcSoundReference(buffer, settings.notes_loopback_device,
                                 on_lost=lambda: loop.call_soon_threadsafe(assistant.stop_echo_cancelling),
                                 on_back=lambda new: loop.call_soon_threadsafe(back, new))
    try:
        await asyncio.to_thread(reference.start)  # starting the recorder process takes a moment
    except Exception as exc:
        log.warning("Couldn't record the PC's sound (%s), so echo cancelling is off.", exc)
        return None
    assistant.echo = EchoCanceller(buffer)
    assistant.use_echo_barge_config()
    return reference
